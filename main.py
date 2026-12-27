from concurrent.futures import Future
from datetime import date, timedelta
import os
from pathlib import Path
import re
import sys
from threading import Thread

if sys.platform == 'win32':
    os.environ.setdefault('SDL_IME_SHOW_UI', '1')

from kivy.app import App
from kivy.clock import Clock
from kivy.core.text import Label as CoreLabel
from kivy.core.window import Window
from kivy.effects.scroll import ScrollEffect
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner, SpinnerOption
from kivy.uix.textinput import TextInput
from kivy.utils import platform

from ai_coach import CoachConfig, converse
from coach_actions import act
from coach_ui.appearance import state as coach_appearance
from coach_ui.chat import ChatView, register_fonts
from coach_ui.floating import PageCoach
from coach_ui.topbar import CoachKey
from page_coach import PageGuide, active_exercise, chord_page, drill_page, player_page
from coach_ui.output_modes import output_instruction
from coach_ui.storage import History as CoachHistory
from curriculum import EXERCISES, PRACTICE_TARGETS, STAGES, STAGE_PRACTICE, progress_hint
from daily_plan import minutes_for
from guitar_guides import CHORDS, DRILLS, GUIDES, chord_name
from instrument_ui import theme
from instrument_ui.controls import InstrumentPanel, MechanicalButton, SmokedDisplay
from instrument_ui.rotary import RotaryEncoder
from instrument_ui.skin import load_skin
from instrument_ui.main_layout import MainLayout, get_app_version
from instrument_ui.plan_popup import PlanPopup
from instrument_ui.battle_report import show_battle_report
from instrument_ui.dashboard import SegmentMeter
from instrument_ui.guitar_diagram import GuitarDiagram
from instrument_ui.guide_player import DEMO_DIR, GuidePlayer
from instrument_ui.focus import FocusView
from instrument_ui.listening import ListeningBar
from guitar_audio import SAMPLES
from lesson_tabs import lesson_tab
from metronome import ACCENTS, DIVISIONS, SIGNATURES, Metronome
from practice_store import PracticeStore
from practice_recordings import RecordingLibrary
from training_store import Journal
from skill_progress import METHODS, Skill, attempt_title, recent_practices, tempo_offer
from tuner import MicrophoneTuner, TUNINGS, cents, note_name


BG = theme.CHASSIS
TEXT = theme.TEXT_PRIMARY
MUTED = theme.TEXT_SECONDARY
AMBER = theme.VFD_ORANGE
CYAN = theme.VFD_CYAN
BLUE = theme.VFD_BLUE
FONT = 'Roboto'


class ChineseSpinnerOption(SpinnerOption):
    def __init__(self, **kwargs):
        super().__init__(font_name=FONT, **kwargs)


class PracticeOption(ChineseSpinnerOption):
    def __init__(self, **kwargs):
        super().__init__(height=dp(50), font_size=dp(13), halign='center',
                         background_normal='', background_color=theme.PANEL_RAISED, color=TEXT, **kwargs)


class PracticeScrollView(ScrollView):
    """Restore the requested position after a new viewport finishes layout."""

    def __init__(self, **kwargs):
        kwargs.setdefault('do_scroll_x', False)
        kwargs.setdefault('effect_cls', ScrollEffect)
        self._restore_event = None
        self._requested_position = None
        super().__init__(**kwargs)
        self.bind(size=self._layout_changed, viewport_size=self._layout_changed)

    def add_widget(self, widget, *args, **kwargs):
        super().add_widget(widget, *args, **kwargs)
        self.restore_position()

    def restore_position(self, position=1):
        self._requested_position = position
        self._layout_changed()

    def _layout_changed(self, *_):
        if self._requested_position is None:
            return
        if self._restore_event is not None:
            self._restore_event.cancel()
        self._restore_event = Clock.schedule_once(self._restore, .05)

    def _restore(self, _dt):
        self._restore_event = None
        self.scroll_y = self._requested_position
        self.update_from_scroll()

    def _cancel_restore(self):
        self._requested_position = None
        if self._restore_event is not None:
            self._restore_event.cancel()
            self._restore_event = None

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos):
            self._cancel_restore()
        return super().on_touch_down(touch)

    def scroll_to(self, widget, *args, **kwargs):
        self._cancel_restore()
        return super().scroll_to(widget, *args, **kwargs)


def auto_height(layout):
    layout.size_hint_y = None
    layout.bind(minimum_height=layout.setter('height'))
    return layout


def label(text, *, size=theme.FONT_BODY, color=TEXT, bold=False):
    widget = Label(text=text, font_name=FONT, font_size=dp(size), color=color, bold=bold,
                   halign='left', valign='middle', size_hint_y=None)
    widget.bind(width=lambda item, width: setattr(item, 'text_size', (max(1, width), None)),
                texture_size=lambda item, value: setattr(item, 'height', max(dp(24), value[1] + dp(4))))
    return widget


def guide_text(text, color=TEXT):
    """Wrap short, static instructions at Chinese characters, keeping notation together."""
    widget = label(text, color=color)
    widget.line_height = 1.15
    font = CoreLabel(font_name=widget.font_name, font_size=widget.font_size)
    # Kivy otherwise breaks at the last space, often leaving just the step number.
    tokens = re.findall(r'[「（“]*(?:\d+ BPM|[A-Za-z0-9]+(?:[–/→-][A-Za-z0-9]+)*|.)[，。；：、！？）」”]*', text)

    def wrap(_, width):
        lines = []
        line = ''
        for token in tokens:
            if line and font.get_extents(line + token)[0] > int(width):
                lines.append(line.rstrip())
                line = ''
            line += token if line else token.lstrip()
        widget.text = '\n'.join([*lines, line])

    widget.bind(width=wrap)
    return widget


def guide_layout(panel):
    scroll = PracticeScrollView()
    details = auto_height(GridLayout(cols=1, spacing=dp(6), padding=(0, 0, scroll.bar_width + dp(4), 0)))
    scroll.add_widget(details)
    panel.add_widget(scroll)
    return details


def button(text, action, accent=TEXT, *, height=36, size=theme.FONT_BODY, latched=False):
    kind = 'command' if accent == AMBER else 'system' if accent == BLUE else 'inset'
    widget = MechanicalButton(text=text, font_name=FONT, font_size=dp(size), bold=True, color=accent,
                              kind=kind, glow_color=accent, latched=latched,
                              size_hint_y=None, height=dp(height))
    widget.bind(on_release=lambda *_: action())
    return widget


def card():
    return auto_height(InstrumentPanel(spacing=dp(8), padding=dp(theme.CARD_PADDING)))


def row(*widgets):
    layout = BoxLayout(spacing=dp(theme.CARD_SPACING), size_hint_y=None, height=dp(36))
    for widget in widgets:
        layout.add_widget(widget)
    return layout


def editor(text, hint):
    return TextInput(text=text, hint_text=hint, font_name=FONT, font_size=dp(15),
                     size_hint_y=None, height=dp(90), padding=dp(10),
                     background_color=theme.DISPLAY_GLASS, foreground_color=TEXT, cursor_color=CYAN,
                     hint_text_color=MUTED, write_tab=False)


def duration(seconds):
    minutes, seconds = divmod(seconds, 60)
    return f'{minutes:02d}:{seconds:02d}'


class TrainMusicApp(App):
    title = f'TrainMusic · 电吉他练习台  v{get_app_version()}'
    icon = str(Path(__file__).resolve().parent / 'assets' / 'brand' / 'trainmusic.png')

    def build(self):
        Window.clearcolor = BG
        Window.softinput_mode = 'below_target'
        from practice_backup import recover
        recover(self.user_data_dir)
        self.store = PracticeStore(Path(self.user_data_dir) / 'practice.sqlite3')
        self.recordings = RecordingLibrary(self.user_data_dir)
        self.journal = Journal(self.user_data_dir)
        self.lab = self.active_tool = None
        self.recorder = self.draft = self.take_browser = None
        self.coach_path = Path(self.user_data_dir) / 'coach.json'
        self.coach_config = CoachConfig.load(self.coach_path)
        register_fonts()
        load_skin()
        coach_appearance.load(self.user_data_dir)
        self.coach_history = CoachHistory(Path(self.user_data_dir) / 'coach-history.sqlite3')
        self.coach_busy = False
        self.coach_closed = False
        self.coach_view = None
        self.metronome = Metronome()
        self.focus_view = None
        self.listening = None
        self.tuner = None
        self.tuner_dialog = None
        self.tuning = next(iter(TUNINGS))
        self.target_string = 0
        self.metro_display = None
        self.tempo_dial = None
        self.day = date.today().isoformat()
        self.review_week = date.today() - timedelta(days=date.today().weekday())
        self.timer_session = None
        self.note_editor = None
        self.review_editor = None
        self.page = 'today'
        self.preferred_mode = None
        self.tempo_overrides = {}
        self.load_day()
        self.coach_view = ChatView(self, self.coach_history)
        self.shell = MainLayout(self)
        self.shell.init_ui()
        self.topbar = self.shell._topbar
        self.page_coach = PageCoach(self)
        self.clock_event = Clock.schedule_interval(self.tick, 1)
        self.metro_event = Clock.schedule_interval(self.refresh_metronome, 1 / 30)
        return self.shell

    def load_day(self):
        self.pending_plan = self.journal.get('proposal','next')
        self.timer_session, items = self.store.get_day(self.day)
        self.entries = self.store.history()
        self.plan = []
        self.daily_plan = None
        if self.timer_session:
            self.daily_plan = self.store.plan_for(self.timer_session)
            self.plan = [dict(id=item.key, exercise=item, exercise_name=item.name,
                              completed=items.get(item.key, False), minutes=self.daily_plan.minutes[item.key])
                         for item in self.store.sequence(self.day)]

    def tick(self, _dt=0):
        today = date.today().isoformat()
        if today != self.day:
            if self.focus_view:
                self.focus_view.dismiss(animation=False)
            self.metronome.stop()
            self.save_today_note()
            self.note_editor = None
            self.store.pause(self.day)
            self.day = today
            self.tempo_overrides.clear()
            self.show(self.page)
        self.topbar._system_bus._refresh_time()
        if self.page == 'today':
            self.shell._warmup.refresh_phase()

    def show(self, page, *, keep_scroll=False):
        self.save_today_note()
        self.save_weekly_review()
        if self.page == 'ai':
            self.coach_view.persist_draft()
        self.page = page
        self.load_day()
        if not self.plan or all(item['completed'] for item in self.plan):
            self.shell._deployment_cover.reset()
        if page == 'course' and not keep_scroll:
            self.course_scroll.restore_position()
        self.shell.select(page)

    def next_mode(self):
        if self.pending_plan and all(item['completed'] for item in self.plan):
            return self.preferred_mode or 'm30'
        return self.preferred_mode or (self.entries[0]['mode'] if self.entries else 'standard')

    def target_bpm(self, key):
        if key in self.tempo_overrides:
            return self.tempo_overrides[key]
        stage = self.daily_plan.stage if self.daily_plan else 1
        progress = self.store.exercise_progress(stage).get(key)
        return progress['latest']['bpm'] if progress else PRACTICE_TARGETS[key].bpm

    def send_coach(self):
        view = self.coach_view
        if self.coach_busy or view is None or not view.input.text.strip():
            return
        config = self.coach_config
        if not config.is_configured:
            view.open_settings()
            return
        chat = view.chat_id
        prompt = view.input.text.strip()[:6000]
        view.input.text = ''
        view.persist_draft()
        self.coach_busy = True
        view.offset = 0
        view.follow = True
        self.coach_history.append(chat, 'user', prompt)
        view.render()
        history = [{'role': item['role'], 'content': item['text']} for item in self.coach_history.messages(chat, 20)
                   if item['role'] in ('user', 'assistant')][-12:]
        output = output_instruction(self.coach_history.output_mode(chat))

        def display(role, text):
            self.coach_history.append(chat, role, text)
            if view.chat_id == chat:
                view.render()

        def invoke(name, args):
            future = Future()

            def run(_dt):
                if not future.set_running_or_notify_cancel():
                    return
                try:
                    if self.coach_closed or self.coach_config != config:
                        raise ValueError('配置已改变或应用已关闭，本次操作已取消。')
                    self.save_today_note()
                    self.save_weekly_review()
                    result = act(self, name, args)
                    if 'message' in result:
                        display('tool', result['message'])
                        if name != 'open_screen':
                            self.review_editor = None
                            self.show(self.page, keep_scroll=True)
                            if name == 'deploy_plan':
                                self.shell._deployment_cover.lock()
                    future.set_result(result)
                except Exception as error:
                    future.set_exception(error)

            Clock.schedule_once(run, 0)
            try:
                return future.result(timeout=12)
            except TimeoutError:
                future.cancel()
                raise ValueError('本地工具响应超时。') from None

        def worker():
            try:
                reply = converse(config, history, invoke, output)
            except ValueError as error:
                Clock.schedule_once(lambda _, text=str(error): finish(text, False), 0)
            except Exception:
                Clock.schedule_once(lambda _: finish('AI 响应格式不兼容，无法完成此次请求。', False), 0)
            else:
                Clock.schedule_once(lambda _: finish(reply, True), 0)

        def finish(reply, ok):
            self.coach_busy = False
            if self.coach_closed:
                return
            view.refresh()
            if self.coach_config != config:
                return
            display('assistant' if ok else 'tool', reply)

        Thread(target=worker, daemon=True).start()

    def save_today_note(self):
        if self.note_editor is not None:
            self.store.save_note(self.day, self.note_editor.text)

    def save_weekly_review(self):
        if self.review_editor is not None:
            week = self.review_week.isoformat()
            note = self.review_editor.text.strip()
            if note != self.store.get_review(week):
                self.store.save_review(week, note)

    def deploy(self, mode, keys=None, button=None, *, short=False, focus_choice='', keep_plan=False):
        new_round = all(item['completed'] for item in self.plan)
        options = dict(short=short, focus_choice=focus_choice)
        if self.store.get_day(self.day)[0] is None:
            self.store.deploy(self.day, mode, keys, **options)
        else:
            self.store.change_mode(self.day, mode, keys, keep_plan=keep_plan, **options)
        if new_round and self.pending_plan:
            self.journal.remove('proposal','next')
        self.tempo_overrides.clear()
        self.preferred_mode = None
        self.show('today')
        self.shell.deployed(button)

    def toggle_item(self, key):
        self.store.toggle_item(self.day, key)
        self.after_task()

    def after_task(self):
        self.show('today', keep_scroll=True)
        if self.plan and all(item['completed'] for item in self.plan):
            show_battle_report(self)

    def finish_practice(self, exercise, difficulty, bpm):
        key = exercise.key
        metro = self.metronome
        def finish(clean=None):
            self.store.finish_task(self.day, key, difficulty, bpm, clean, signature=metro.signature,
                                   division=metro.division)
            self.tempo_overrides.pop(key, None)
            self.after_task()

        if self.store.recorded(self.day, key):
            finish()
            return
        dialog, panel = self.show_dialog('完成自检')
        dialog.coach_page = lambda: PageGuide('完成自检', self.daily_plan.lesson(key).title,
            (check, '练习感受只用于记录难度。请按自检标准评分，也可以只完成任务。'))
        dialog.size_hint = (.93, None)
        dialog.size_hint_max_x = dp(450)
        dialog.height = min(dp(330), Window.height * .94)
        panel.add_widget(label(f'{difficulty}  ·  {bpm} BPM  ·  {metro.signature} × {metro.division}', color=CYAN))
        check = self.daily_plan.lesson(key).check
        scroll = PracticeScrollView()
        scroll.add_widget(guide_text(check))
        panel.add_widget(scroll)
        def commit(result):
            dialog.dismiss(animation=False)
            finish(result)
        panel.add_widget(row(button('仍需巩固', lambda: commit(False), AMBER),
                             button('达到标准', lambda: commit(True), CYAN)))
        panel.add_widget(row(button('返回练习', dialog.dismiss, size=12),
                             button('只完成，不评分', lambda: commit(None), size=12)))
        dialog.open()

    def toggle_timer(self):
        if not self.timer_session:
            self.open_deploy()
            return
        self.store.toggle_timer(self.day)
        self.timer_session, _ = self.store.get_day(self.day)
        self.topbar._system_bus._refresh_time()
        self.shell._warmup.refresh_phase()

    def open_tasks(self):
        dialog, panel = self.show_dialog('MISSION STATUS / 今日任务')
        dialog.coach_page = lambda: PageGuide('今日任务', '点项目查看图解，练完后点完成。', tuple(
            f'{self.daily_plan.lesson(i["id"]).title} · {i["minutes"]} 分钟 · ' + ('完成' if i['completed'] else '待练')
            for i in self.plan) or ('先选择今日计划。',), '可在底部写下需要巩固的小节。')
        dialog.size_hint = (.93, .86)
        scroll = PracticeScrollView()
        body = auto_height(GridLayout(cols=1, spacing=dp(7)))
        scroll.add_widget(body)
        panel.add_widget(scroll)
        body.add_widget(row(button('调音器', self.open_tuner), button('节拍器', self.open_practice_tools)))
        if self.plan:
            daily = self.daily_plan
            body.add_widget(label(f'阶段 {daily.stage}  ·  计划 {daily.total} 分钟  ·  含休息 {daily.rest} 分钟',
                                  color=CYAN, size=13, bold=True))
            for i, item in enumerate(self.plan, 1):
                exercise = item['exercise']
                done = item['completed']
                def toggle(key=exercise.key):
                    dialog.dismiss()
                    self.toggle_item(key)
                key = button('撤销' if done else '完成', toggle, CYAN if done else MUTED, size=12, latched=done)
                key.size_hint_x = None
                key.width = dp(62)
                body.add_widget(row(button(f'{i:02d}  {daily.lesson(exercise.key).title} · {item["minutes"]} 分钟',
                                           lambda ex=exercise: self.open_exercise(ex), size=12), key))
            body.add_widget(button('调整时长和顺序', lambda: (dialog.dismiss(), self.open_deploy()), BLUE, size=12))
            body.add_widget(label('今日笔记', color=AMBER, bold=True))
            self.note_editor = editor(self.timer_session['note'], '曲名、小节、速度或下次要解决的问题')
            body.add_widget(self.note_editor)
        else:
            body.add_widget(button('选择今日计划', lambda: (dialog.dismiss(), self.open_deploy()), AMBER))
        def close(*_):
            self.save_today_note()
            self.note_editor = None
        dialog.bind(on_dismiss=close)
        panel.add_widget(button('保存并关闭' if self.plan else '关闭', dialog.dismiss))
        dialog.open()

    def open_center(self):
        from instrument_ui.hub import PracticeCenter
        PracticeCenter(self).open(animation=False)

    def open_focus(self):
        warmup = self.shell._warmup
        if self.focus_view or not warmup.current or not warmup._preview or not warmup._preview.lesson:
            return
        self.focus_view = FocusView(self, warmup.current['id'], warmup._preview.lesson)
        self.focus_view.open(animation=False)
        self.refresh_metronome()

    def open_practice_tools(self):
        dialog, panel = self.show_dialog('节拍器')
        dialog.size_hint = (.9, None)
        dialog.height = min(Window.height * .86, dp(430))
        scroller = PracticeScrollView()
        scroller.add_widget(self.metronome_panel())
        panel.add_widget(scroller)
        panel.add_widget(button('关闭', dialog.dismiss))

        def dismissed(*_):
            self.metro_display = None
            self.tempo_dial = None
            current = self.shell._warmup.current
            if current and current['id'] in PRACTICE_TARGETS:
                self.tempo_overrides[current['id']] = self.metronome.bpm
            if self.page == 'today':
                self.shell._warmup.refresh()

        dialog.bind(on_dismiss=dismissed)
        dialog.open()

    def metronome_panel(self):
        panel = card()
        panel.spacing = dp(9)
        display = auto_height(SmokedDisplay(orientation='vertical', padding=dp(13), spacing=dp(5)))
        display.add_widget(label('跟拍练习', size=12, color=MUTED))
        tempo = label('', size=34, color=TEXT)
        beat = label('', size=11, color=BLUE)
        display.add_widget(tempo)
        display.add_widget(beat)
        self.beat_meter = SegmentMeter(16, size_hint_y=None, height=dp(14))
        display.add_widget(self.beat_meter)
        panel.add_widget(display)
        transport = BoxLayout(spacing=dp(9), size_hint_y=None, height=dp(76))
        def adjust(ticks):
            self.metronome.set_bpm(self.metronome.bpm + ticks)
            self.tempo_dial.value = self.metronome.bpm
            self.tempo_dial._draw()
        self.tempo_dial = RotaryEncoder(lambda _: None, adjust, value=self.metronome.bpm,
                                        spring=True, size_hint_x=None, width=dp(72))
        transport.add_widget(self.tempo_dial)
        keys = BoxLayout(orientation='vertical', spacing=dp(5))
        play = button('播放节拍', self.toggle_metronome, AMBER, height=36)
        keys.add_widget(play)
        keys.add_widget(row(button('−1', lambda: self.metronome.set_bpm(self.metronome.bpm - 1), size=12),
                            button('TAP', self.metronome.tap, size=12),
                            button('+1', lambda: self.metronome.set_bpm(self.metronome.bpm + 1), size=12)))
        transport.add_widget(keys)
        panel.add_widget(transport)
        panel.add_widget(button('拍号与节拍设置', self.open_metronome, size=12))
        self.metro_display = tempo, beat, play
        self.refresh_metronome()
        return panel

    def toggle_metronome(self):
        if self.metronome.running:
            self.metronome.pause()
        elif self.tuner is None:
            self.metronome.resume()
        self.refresh_metronome()

    def open_tuner(self):
        if self.tuner_dialog is not None:
            return
        dialog, panel = self.show_dialog('GUITAR TUNER / 麦克风调音器')
        self.tuner_dialog = dialog
        dialog.coach_page = lambda: PageGuide('调音器', self.tuning + ' · ' + selection.text,
            ('开清音，只拨目标空弦，其余弦止音。', '等读数稳定后小幅转动弦钮，偏低调紧，偏高调松。', '六弦调完后再复查一轮。'))
        dialog.size_hint = (.9, .78)
        content = auto_height(GridLayout(cols=1, spacing=dp(7)))
        scroll = PracticeScrollView()
        scroll.add_widget(content)
        panel.add_widget(scroll)
        tuning = Spinner(text=self.tuning, values=tuple(TUNINGS), font_name=FONT,
                         option_cls=ChineseSpinnerOption, size_hint_y=None, height=dp(36))
        selection = Spinner(text='自动选弦', font_name=FONT, option_cls=ChineseSpinnerOption,
                            size_hint_y=None, height=dp(36))
        content.add_widget(row(tuning, selection))
        tuning.bind(text=lambda *_: update_strings())

        def update_strings():
            self.tuning = tuning.text
            selection.values = ['自动选弦'] + [f'{6 - index} 弦 · {note_name(note)}'
                                               for index, note in enumerate(TUNINGS[tuning.text])]
            selection.text = selection.values[self.target_string]

        update_strings()
        selection.bind(text=lambda _, value: setattr(self, 'target_string', selection.values.index(value)))
        display = card()
        note = label('—', size=34, color=CYAN, bold=True)
        reading = label('点击开始，再单独拨响一根空弦。', color=MUTED)
        meter = SegmentMeter(21, size_hint_y=None, height=dp(13))
        display.add_widget(note)
        display.add_widget(reading)
        display.add_widget(meter)
        display.add_widget(label('偏低  ◀              0              ▶  偏高', color=MUTED))
        content.add_widget(display)
        content.add_widget(label('电吉他声音太小时，接音箱并靠近手机麦克风。录音只用于本机识别，不保存或上传。', color=MUTED))
        status = label('', color=AMBER)
        content.add_widget(status)

        expiry = None

        def clear_reading(*_):
            nonlocal expiry
            if expiry is not None:
                expiry.cancel()
                expiry = None
            note.text = '—'
            note.color = CYAN
            reading.text = '等待单根空弦…' if self.tuner else '点击开始，再单独拨响一根空弦。'
            meter.show(0)
            status.text = ''

        tuning.bind(text=clear_reading)
        selection.bind(text=clear_reading)

        def update_display(hz, error):
            nonlocal expiry
            if error:
                stop()
                status.text = error
                return
            if hz is None:
                if note.text != '—' and expiry is None:
                    status.text = '上次读数 · 保留 5 秒，再拨弦即可更新'
                    expiry = Clock.schedule_once(clear_reading, 5)
                return
            if expiry is not None:
                expiry.cancel()
                expiry = None
                status.text = ''
            strings = TUNINGS[tuning.text]
            selected = selection.values.index(selection.text)
            target = strings[selected - 1] if selected else min(strings, key=lambda value: abs(cents(hz, value)))
            deviation = cents(hz, target)
            close = abs(deviation) <= 5
            note.text = f'{note_name(target)}  ·  {6 - strings.index(target)} 弦'
            note.color = theme.LED_GREEN if close else CYAN
            direction = '已调准' if close else '偏低 · 调紧' if deviation < 0 else '偏高 · 调松'
            reading.text = f'{hz:.1f} Hz  /  {deviation:+.0f} 音分  /  {direction}'
            meter.show_marker(max(0, min(20, round(10 + deviation / 5))), note.color)

        def stop():
            if self.tuner is not None:
                self.tuner.close()
                self.tuner = None
            mic.text = '开始麦克风'
            clear_reading()

        def start():
            if self.recorder or self.page_coach.panel:
                status.text = '请先结束练习录音或语音提问。'
                return
            if self.tuner_dialog is not dialog or self.tuner is not None:
                return
            self.metronome.stop()
            status.text = ''
            capture = MicrophoneTuner(platform, lambda hz, error: Clock.schedule_once(
                lambda _: update_display(hz, error) if self.tuner is capture else None, 0))
            self.tuner = capture
            mic.text = '停止麦克风'
            clear_reading()
            capture.start()

        def toggle():
            if self.tuner is not None:
                stop()
            elif platform == 'android':
                from android.permissions import Permission, check_permission, request_permissions
                if check_permission(Permission.RECORD_AUDIO):
                    start()
                else:
                    def permission_result(_permissions, grants):
                        def finish(_dt):
                            if self.tuner_dialog is dialog:
                                if grants and all(grants):
                                    start()
                                else:
                                    status.text = '麦克风权限未开启。请在系统设置中允许录音。'
                        Clock.schedule_once(finish, 0)
                    request_permissions([Permission.RECORD_AUDIO], permission_result)
            else:
                start()

        mic = button('开始麦克风', toggle, CYAN)
        panel.add_widget(row(mic, button('关闭', dialog.dismiss)))

        def dismissed(*_):
            stop()
            self.tuner_dialog = None
            if self.page == 'today':
                self.shell._warmup.refresh()

        dialog.bind(on_dismiss=dismissed)
        dialog.open()

    def refresh_metronome(self, _dt=0):
        metro = self.metronome
        if self.page == 'today':
            self.shell._warmup.follow_beat(metro)
        if self.metro_display is None:
            return
        tempo, readout, play = self.metro_display
        self.tempo_dial.value = metro.bpm
        tempo.text = f'{metro.bpm} BPM  /  {metro.signature}'
        play.text = '暂停节拍' if metro.running else '继续节拍' if metro.paused else '播放节拍'
        play.latched = metro.running
        position = metro.position()
        if position is None:
            self.beat_meter.show(0)
            unit = '八分音符' if metro.signature.endswith('/8') else '四分音符'
            readout.text = f'每拍 = {unit}  ·  {DIVISIONS[str(metro.division)]}'
            return
        measure, beat, subdivision = position
        self.beat_meter.show(round((beat + 1) * 16 / metro.beats), AMBER if beat == 0 else CYAN)
        marks = ' '.join(f'[{i + 1}]' if i == beat else str(i + 1) for i in range(metro.beats))
        section = f'小节 {measure}' if measure else '预备拍'
        device = ' · 无音频输出' if metro.audio_error else ''
        readout.text = f'{section}  {marks}  ·  {subdivision + 1}/{metro.division}{device}'

    def open_metronome(self):
        metro = self.metronome
        dialog, panel = self.show_dialog('METRONOME / 节拍设置')
        dialog.size_hint = (.9, .88)
        body = auto_height(GridLayout(cols=1, spacing=dp(5)))
        scroll = PracticeScrollView()
        scroll.add_widget(body)
        panel.add_widget(scroll)

        def select(caption, value, options, callback):
            spinner = Spinner(text=value, values=options, font_name=FONT, option_cls=ChineseSpinnerOption, color=CYAN,
                              background_normal='', background_color=theme.PANEL_RAISED)
            spinner.bind(text=lambda _, text: callback(text))
            body.add_widget(row(label(caption, color=MUTED), spinner))

        def apply(attribute, value):
            setattr(metro, attribute, value)
            if attribute != 'count_in':
                metro.restart()

        bpm_field = TextInput(text=str(metro.bpm), input_filter='int', multiline=False, font_name=FONT,
                              foreground_color=CYAN, background_color=theme.DISPLAY_GLASS)
        body.add_widget(row(bpm_field, button('设定 BPM', lambda: set_tempo())))

        def set_tempo():
            if bpm_field.text:
                metro.set_bpm(int(bpm_field.text[:3]))
            bpm_field.text = str(metro.bpm)

        bpm_field.bind(on_text_validate=lambda *_: set_tempo())

        def signature_changed(value):
            metro.set_signature(value)
            render_accents()

        select('拍号', metro.signature, SIGNATURES, signature_changed)
        select('每拍细分', DIVISIONS[str(metro.division)], tuple(DIVISIONS.values()),
               lambda value: apply('division', int(next(key for key, name in DIVISIONS.items() if name == value))))
        select('音量', f'{round(metro.volume * 100)}%', ('0%', '25%', '50%', '65%', '75%', '100%'),
               lambda value: apply('volume', int(value[:-1]) / 100))
        select('一小节预备拍', '开' if metro.count_in else '关', ('关', '开'),
               lambda value: apply('count_in', value == '开'))
        body.add_widget(label('逐拍设置 · 点击切换普通 / 重音 / 静音', color=MUTED))
        accents = auto_height(GridLayout(cols=4, spacing=dp(4)))
        body.add_widget(accents)

        def change_accent(index):
            metro.accents[index] = (metro.accents[index] + 1) % len(ACCENTS)
            metro.restart()
            render_accents()

        def render_accents():
            accents.clear_widgets()
            for index, mode in enumerate(metro.accents):
                accents.add_widget(button(f'{index + 1} {ACCENTS[mode]}', lambda index=index: change_accent(index),
                                          (CYAN, AMBER, MUTED)[mode], size=12))

        render_accents()
        panel.add_widget(button('返回练习', dialog.dismiss))
        dialog.open()

    def show_dialog(self, title):
        dialog = ModalView(size_hint=(0.82, None), height=dp(200), background='',
                           background_color=(0, 0, 0, 0))
        panel = InstrumentPanel(padding=dp(12), spacing=dp(5))
        heading = label(title, color=AMBER, bold=True)
        header = row(heading, CoachKey())
        header.height = dp(30)
        heading.bind(height=lambda _, height: setattr(header, 'height', max(dp(30), height)))
        panel.add_widget(header)
        dialog.add_widget(panel)
        if '节拍' in title:
            metro = self.metronome
            dialog.coach_page = lambda: PageGuide('节拍器', f'{metro.bpm} BPM · {metro.signature} · 每拍 {metro.division} 格',
                ('先听一小节，跟着重音数拍。', '用空弦对齐每一格，再加左手。', '连续四小节稳定后再加速。'))
        else:
            dialog.coach_page = lambda: PageGuide(title, '这里列出了示范动图的作者和使用许可。', ('关闭后可回到原动作。',))
        return dialog, panel

    def open_deploy(self, mode=None, button=None):
        if mode is None:
            mode = self.timer_session['mode'] if any(not i['completed'] for i in self.plan) else self.next_mode()
        PlanPopup(self, mode, button=button).open()

    def course_page(self):
        self.course_scroll = PracticeScrollView()
        self.course_content = auto_height(GridLayout(cols=1, padding=dp(theme.PAGE_MARGIN), spacing=dp(theme.CARD_SPACING)))
        self.course_scroll.add_widget(self.course_content)
        self.render_course()
        return self.course_scroll

    def render_course(self):
        self.course_content.clear_widgets()
        done = self.store.milestones()
        self.course_content.add_widget(label(f'五阶段路线  ·  已验收 {len(done)}/{len(STAGES)}',
                                      size=18, bold=True))
        self.course_content.add_widget(label('周数仅供参考。用验收标准决定何时进入下一阶段。', color=MUTED))
        from instrument_ui.hub import SkillTree
        self.course_content.add_widget(button('技能树  /  今日复习',lambda: SkillTree(self).open(),CYAN))
        for index, (title, timing, focus, check) in enumerate(STAGES, 1):
            panel = card()
            panel.add_widget(label(f'{index:02d}  {title}', color=AMBER, bold=True))
            panel.add_widget(label(timing, color=MUTED))
            panel.add_widget(label(f'练习重点：{focus}'))
            panel.add_widget(label(f'验收：{check}', color=CYAN))
            links = auto_height(GridLayout(cols=2, spacing=dp(5)))
            for key in STAGE_PRACTICE[index - 1]:
                if key.startswith('drill-'):
                    drill = int(key.split('-')[1])
                    links.add_widget(button(GUIDES[key].title, lambda drill=drill: self.open_drill(drill), size=11))
                else:
                    exercise = next(item for item in EXERCISES if item.key == key)
                    links.add_widget(button(exercise.name, lambda exercise=exercise: self.open_exercise(exercise), size=11))
            panel.add_widget(links)
            caption = f'已验收 · {done[index]} · 撤销' if index in done else '标记达标'
            panel.add_widget(button(caption, lambda stage=index: self.toggle_stage(stage), CYAN, latched=index in done))
            self.course_content.add_widget(panel)

    def toggle_stage(self, stage):
        self.store.toggle_milestone(stage, self.day)
        position = self.course_scroll.scroll_y
        self.render_course()
        self.course_scroll.restore_position(position)

    def open_drill(self, index, *, clip=None):
        key = f'drill-{index}'
        guide = GUIDES[key]
        dialog, panel = self.show_dialog(f'GUIDANCE / {guide.title}')
        dialog.size_hint = (.9, .8)
        details = guide_layout(panel)
        player = GuidePlayer(key, clip=clip)
        dialog.coach_player = player
        dialog.coach_page = lambda: player_page(player, drill_page(key))
        details.add_widget(player)
        if index in (20, 21, 23, 28):
            details.add_widget(ListeningBar(self, dialog, player=player, harmonic=index == 23))
            if index == 23:
                details.add_widget(guide_text('先听普通音，再听泛音。两段音色不同，重点听拨片刚离弦后冒出的高音。实录已升四个半音，轻揉弦会让音高继续变化。', color=MUTED))
        dialog.bind(on_dismiss=lambda *_: player.stop())
        details.add_widget(guide_text(guide.detail, color=CYAN))
        close = button('关闭', dialog.dismiss)
        if len(player.modes) > 1:
            panel.add_widget(row(button('动图来源', self.open_credits, BLUE), close))
        else:
            panel.add_widget(close)
        dialog.open()

    def open_credits(self):
        dialog, panel = self.show_dialog('电吉他动图  /  作者与许可')
        dialog.size_hint = (.92, .84)
        details = guide_layout(panel)
        credits = [SAMPLES / 'LICENSE.txt', DEMO_DIR / 'LICENSE.txt']
        for line in '\n'.join(path.read_text(encoding='utf-8') for path in credits).splitlines():
            if line:
                details.add_widget(guide_text(line, color=CYAN if line.startswith('https://') else TEXT))
        panel.add_widget(button('关闭', dialog.dismiss))
        dialog.open()

    def open_chord(self, chord):
        name = chord_name(chord)
        positions = chord['positions']
        dialog, panel = self.show_dialog(f'CHORD / {name}')
        dialog.size_hint = (.9, .82)
        diagram = GuitarDiagram('chords', chord=name, position=positions[0])
        panel.add_widget(diagram)
        caption = label('', color=CYAN)
        panel.add_widget(caption)
        listening = ListeningBar(self, dialog, diagram=diagram)
        panel.add_widget(listening)
        panel.add_widget(label('从左到右为第 6 到第 1 弦。O 空弦，X 不弹，数字为手指，横线为横按。', color=MUTED))
        index = 0
        dialog.coach_page = lambda: chord_page(name, positions[index], f'指法 {index+1}/{len(positions)}')

        def select(change):
            nonlocal index
            listening.stop()
            index += change
            position = positions[index]
            diagram.position = position
            diagram.draw()
            suffix = ' · 含横按' if position['barres'] else ''
            caption.text = f'指法 {index + 1}/{len(positions)} · 起始第 {position["baseFret"]} 品{suffix}'
            back.disabled = index == 0
            forward.disabled = index + 1 == len(positions)

        back = button('上一套', lambda: select(-1))
        forward = button('下一套', lambda: select(1))
        panel.add_widget(row(back, forward))
        select(0)
        panel.add_widget(label('指法 · tombatossals/chords-db（MIT）', color=MUTED, size=theme.FONT_CAPTION))
        panel.add_widget(row(button('音频来源', self.open_credits, BLUE), button('关闭', dialog.dismiss)))
        dialog.open()

    def open_exercise(self, exercise):
        dialog, panel = self.show_dialog(f'GUIDANCE / {exercise.name}')
        dialog.size_hint = (.9, .9)
        guide = GUIDES[exercise.key]
        daily = self.daily_plan if self.daily_plan and exercise.key in self.daily_plan.minutes else None
        key = exercise.key
        current = next((item['id'] for item in self.plan if not item['completed']), None)
        if key == current:
            # Keep the current phase visible while scrolling the instructions.
            phase_text = label('', color=CYAN, size=12)
            pause = button('', self.toggle_timer, BLUE, height=30, size=12)
            pause.size_hint_x, pause.width = None, dp(76)
            panel.add_widget(row(phase_text, pause))

            def refresh_phase(_dt):
                session = self.timer_session
                if not session or self.daily_plan != daily:
                    dialog.dismiss()
                    return False
                elapsed = self.store.elapsed(session) - session['item_start']
                phase, left = daily.phase_at(key, elapsed)
                phase_text.text = (f'{phase.name}  ·  剩余 {duration(left)}' if phase else '本项到时，完成自检')
                pause.text = '暂停计时' if session['active_since'] is not None else '继续计时'

            refresh_phase(0)
            event = Clock.schedule_interval(refresh_phase, .5)
            dialog.bind(on_dismiss=lambda *_: event.cancel())
        details = guide_layout(panel)
        if daily:
            lesson = daily.lesson(key)
            title = f'{lesson.title}  ·  {daily.minutes[key]} 分钟'
            if key == daily.focus:
                title += '  /  ' + ('重点巩固' if daily.weak else '今日重点')
            details.add_widget(label(title, color=CYAN, bold=True))
        tab = lesson_tab(self.daily_plan.stage, key) if self.daily_plan else None
        if not tab:
            details.add_widget(label(guide.title, color=AMBER, size=13, bold=True))
        player = GuidePlayer(key, lesson=tab, metro=self.metronome)
        dialog.coach_player = player
        dialog.coach_page = lambda: player_page(player, active_exercise(self, exercise))
        details.add_widget(player)
        if key == 'chords':
            details.add_widget(ListeningBar(self, dialog, player=player))
        dialog.bind(on_dismiss=lambda *_: player.stop())
        scroll = details.parent
        if tab:
            play_along = button('', lambda: play_score(), CYAN, size=13)

            def refresh_play(_dt=0):
                if self.metronome.running:
                    play_along.text = '暂停跟拍' + (' · 无音频输出' if self.metronome.audio_error else '')
                elif self.metronome.paused and player.mode == 'lesson' and player._following():
                    play_along.text = f'继续跟拍  ·  {practice.tempo.text} BPM'
                else:
                    play_along.text = f'跟谱练习  ·  {practice.tempo.text} BPM'

            def play_score():
                if self.metronome.running:
                    self.toggle_metronome()
                else:
                    practice.start()
                refresh_play()

            details.add_widget(play_along)
        if exercise.key == 'setup':
            details.add_widget(button('打开调音器', self.open_tuner, CYAN))
        if exercise.key == 'chords':
            keys = auto_height(GridLayout(cols=3, spacing=dp(4)))

            def highlight_chord(name):
                for control in keys.children:
                    control.color = AMBER if control.text == name else BLUE
                    control.latched = control.text == name

            for name in CHORDS:
                keys.add_widget(button(name, lambda name=name: player.choose_chord(name), height=32))
            player.bind(chord=lambda _, name: highlight_chord(name))
            highlight_chord(player.chord)
            details.add_widget(keys)
        shortcuts = []

        def section(title, caption):
            heading = label(title, color=AMBER, bold=True)
            details.add_widget(heading)

            def jump():
                overflow = details.height - scroll.height
                if overflow > 0:
                    scroll.restore_position(max(0, (heading.top - scroll.height + dp(4)) / overflow))

            shortcuts.append(button(caption, jump, BLUE, size=12))

        if daily:
            section(f'今日分段  /  {lesson.title}', '分段')
            for phase in daily.phases(key):
                details.add_widget(guide_text(f'{phase.name} {phase.minutes} 分钟  ·  {phase.cue}',
                                              color=CYAN if phase.name in ('自检', '复查') else TEXT))
            if lesson.drill is not None:
                drill = lesson.drill
                details.add_widget(button(f'专项图解  /  {GUIDES[f"drill-{drill}"].title}',
                                          lambda: self.open_drill(drill), CYAN, size=12))
        section(f'基础动作  /  {guide.title}', '要领')
        details.add_widget(guide_text(guide.detail, color=MUTED))
        for number, step in enumerate(exercise.steps, 1):
            details.add_widget(guide_text(f'{number}. {step}'))
        details.add_widget(guide_text(f'常见问题  /  {exercise.correction}', color=AMBER))
        if not self.daily_plan or key not in PRACTICE_TARGETS:
            details.add_widget(guide_text(f'自检：{exercise.check}', color=CYAN))
        if exercise.key in PRACTICE_TARGETS:
            section('跟拍与记录', '跟拍')
            practice = self.exercise_practice_panel(exercise, player, dialog, scroll)
            details.add_widget(practice)
            if tab:
                refresh_play()
                play_event = Clock.schedule_interval(refresh_play, .5)
                dialog.bind(on_dismiss=lambda *_: play_event.cancel())

            def refresh_progress(*_):
                practice.restore_beat()
                if practice.saved and self.page != 'ai':
                    self.show(self.page, keep_scroll=True)

            dialog.bind(on_dismiss=refresh_progress)
        if exercise.key == 'chords':
            details.add_widget(label('和弦数据：GitHub · tombatossals/chords-db（MIT）', color=MUTED,
                                     size=theme.FONT_CAPTION))
        panel.add_widget(row(button('示范', lambda: scroll.restore_position(), BLUE, size=12),
                             *shortcuts, button('关闭', dialog.dismiss, size=12)))
        dialog.open()

    def start_exercise_beat(self, key, bpm):
        metro = self.metronome
        division = PRACTICE_TARGETS[key].division
        if metro.signature != '4/4' or metro.division != division:
            metro.stop()
            metro.set_signature('4/4')
            metro.division = division
        warmup = self.shell._warmup
        if warmup.current and warmup.current['id'] == key:
            warmup.set_bpm(bpm)
        else:
            metro.set_bpm(bpm)
        metro.resume()
        self.refresh_metronome()

    def exercise_practice_panel(self, exercise, player, dialog, scroll):
        target = PRACTICE_TARGETS[exercise.key]
        key = exercise.key
        base = Skill.make(key, self.daily_plan.stage if self.daily_plan else 1)
        profiles = self.store.skill_progress(key)
        panel = card()
        panel.saved = False
        if self.daily_plan:
            lesson = self.daily_plan.lesson(key)
            panel.add_widget(guide_text(f'{lesson.title}  /  本课自检  ·  {lesson.check}', color=CYAN))
        panel.add_widget(guide_text(target.counting, color=MUTED))
        if self.store.get_day(self.day)[0] is None:
            panel.add_widget(label('保存记录前请先开始今日计划。', size=12, color=MUTED))
            def begin():
                dialog.dismiss()
                self.deploy('quick', short=True, focus_choice=key if key != 'song' else '')
            panel.add_widget(button('开始 15 分钟速练', begin, size=12))

        def picker(text, values, option_cls=ChineseSpinnerOption):
            return Spinner(text=text, values=values, font_name=FONT, option_cls=option_cls,
                           size_hint_y=None, height=dp(36), background_normal='',
                           background_color=theme.PANEL_RAISED, color=TEXT)

        passage = editor('', '曲名及小节（留空使用本课）')
        passage.multiline = False
        passage.height = dp(40)
        method = picker('整句', METHODS)
        signature = picker('4/4', (*SIGNATURES, '6/4'))
        division = picker(f'{target.division} 细分', tuple(f'{n} 细分' for n in range(1, 5)))
        panel.add_widget(label('练习内容  /  练法、拍号与细分', size=12, color=MUTED))
        recent = picker('选择已存片段', (), PracticeOption)
        recent.font_size = dp(13)
        choices = {}

        def update_recent():
            nonlocal choices
            choices = recent_practices(profiles, base)
            recent.values = tuple(choices)
            recent.disabled = not choices
            recent.text = '选择已存片段' if choices else '暂无已存片段'

        def switch_to(skill):
            restore_beat()
            passage.text, method.text = skill.passage, skill.method
            signature.text, division.text = skill.signature, f'{skill.division} 细分'
            refresh_skill()
            status.text = '已恢复练习设置，点「跟拍练习」开始。'
            Clock.schedule_once(lambda _: scroll.scroll_to(tempo, padding=dp(52), animate=False), .1)

        def recall(_, name):
            if name in choices:
                switch_to(choices[name])
                recent.text = '选择已存片段'

        recent.bind(text=recall)
        update_recent()
        panel.recent = recent
        reset = button('回到本课', lambda: switch_to(base), BLUE, size=12)
        reset.size_hint_x, reset.width = None, dp(80)
        panel.add_widget(row(recent, reset))
        panel.add_widget(passage)
        panel.add_widget(row(method, signature, division))
        summary = label('', color=CYAN, size=12)
        panel.summary = summary
        panel.add_widget(summary)
        tempo = TextInput(text=str(self.target_bpm(exercise.key)), multiline=False,
                          input_filter='int', font_name=FONT, foreground_color=CYAN,
                          background_color=theme.DISPLAY_GLASS)
        panel.tempo = tempo
        status = label('同一内容、同速连续两轮达标后，可选择提速。', size=12, color=MUTED)
        note = editor('', '记录指法或卡点')
        note.height = dp(64)
        panel.note = note
        drafts = {}
        draft_skill = base

        def context():
            return dict(passage=passage.text, method=method.text, signature=signature.text,
                        division=int(division.text[0]))

        def current_skill():
            return Skill.make(key, base.stage, **context())

        def accept():
            offered = tempo_offer(key, profiles.get(current_skill().id))
            if offered is None:
                return
            tempo.text = str(offered)
            status.text = '已填入建议速度，点「跟拍练习」开始。'

        offer = button('', accept, CYAN, height=34, size=12)
        panel.add_widget(offer)

        def refresh_skill(*_, keep_speed=False):
            nonlocal draft_skill
            try:
                skill = current_skill()
            except ValueError as error:
                summary.text = str(error)
                offer.disabled, offer.opacity, offer.height = True, 0, 0
                return
            item = profiles.get(skill.id)
            latest = item['latest'] if item else None
            if draft_skill != skill:
                if note.text:
                    drafts[draft_skill] = note.text
                note.text = drafts.pop(skill, '')
                draft_skill = skill
            if not keep_speed:
                tempo.text = str(latest['bpm'] if latest else target.bpm)
                result.text = '选择本轮自检结果'
                status.text = '已切换练习内容，成绩独立记录。'
            if latest:
                summary.text = (f'最近 {latest["bpm"]} · 单次最高 {item["best"] or "—"} · '
                                f'稳定 {item["stable"] or "—"} BPM\n'
                                f'{latest["day"]} · {"达标" if latest["clean"] else "待巩固"}'
                                f' · {progress_hint(latest)}')
                memo = ' '.join(latest['note'].split())
                if memo and memo != '首页自检':
                    summary.text += '\n上次笔记  ·  ' + (memo[:60] + '…' if len(memo) > 60 else memo)
            else:
                summary.text = '新练习 · 尚无自检记录'
            offered = tempo_offer(key, item)
            offer.disabled, offer.opacity, offer.height = not offered, int(bool(offered)), dp(34) if offered else 0
            if offered:
                action = '回到稳定速度' if offered < latest['bpm'] else '试试'
                offer.text = f'{action} {offered} BPM'
            else:
                offer.text = ''

        def selected_bpm():
            value = int(tempo.text) if tempo.text else 0
            if not 30 <= value <= 300:
                raise ValueError('请输入 30–300 的 BPM。')
            return value

        metro = self.metronome
        previous_beat = None

        def restore_beat(*_):
            nonlocal previous_beat
            if previous_beat is not None:
                metro.stop()
                metro.bpm, metro.signature, metro.division, metro.accents = previous_beat
                previous_beat = None
                self.refresh_metronome()

        panel.restore_beat = restore_beat

        def start():
            nonlocal previous_beat
            try:
                bpm = selected_bpm()
                skill = current_skill()
            except ValueError as error:
                status.text = str(error)
                return
            if self.tuner is not None:
                status.text = '请先关闭麦克风调音，再播放节拍。'
                return
            if skill == base:
                restore_beat()
                self.start_exercise_beat(exercise.key, bpm)
                if player.lesson:
                    player.select_mode('lesson')
            else:
                if previous_beat is None:
                    previous_beat = metro.bpm, metro.signature, metro.division, metro.accents[:]
                metro.stop()
                metro.set_signature(signature.text)
                metro.bpm, metro.division = bpm, int(division.text[0])
                if player.playing:
                    player.toggle()
                metro.start()
            status.text = f'已设置 {bpm} BPM · {signature.text} · {division.text}'

        def stop():
            self.metronome.stop()
            status.text = '节拍已停止。'

        panel.start = start
        panel.add_widget(row(label('BPM', color=CYAN), tempo, button('跟拍练习', start, AMBER, size=12)))
        panel.add_widget(button('停止节拍', stop, size=12))
        result = picker('选择本轮自检结果', ('达到自检标准', '仍需巩固'))
        panel.result = result
        panel.passage, panel.method = passage, method
        panel.signature, panel.division = signature, division
        for control in (passage, method, signature, division):
            control.bind(text=refresh_skill)
        refresh_skill(keep_speed=True)
        panel.add_widget(result)
        panel.add_widget(note)

        def save():
            try:
                bpm = selected_bpm()
                if result.text not in result.values:
                    raise ValueError('请先选择本轮自检结果。')
                skill = self.store.record_attempt(self.day, key, bpm, result.text == result.values[0],
                                                  note.text, **context())
            except ValueError as error:
                status.text = str(error)
                return
            status.text = f'已保存 {bpm} BPM · {result.text}，可在复盘中查看。'
            profiles.update(self.store.skill_progress(key))
            update_recent()
            refresh_skill(keep_speed=True)
            if skill == base:
                self.tempo_overrides.pop(key, None)
            panel.saved = True
            result.text = '选择本轮自检结果'
            note.text = ''

        panel.add_widget(button('保存本轮记录', save, CYAN))
        panel.add_widget(status)
        return panel

    def history_page(self, content):
        history = self.entries
        content.add_widget(label('练习复盘', size=18, bold=True))
        def browse():
            from instrument_ui.studio import TakeBrowser
            TakeBrowser(self).open(animation=False)
        content.add_widget(button('录音回听  /  本地录音', browse, CYAN))
        from instrument_ui.hub import WeeklyReport
        content.add_widget(button('能力周报与下周计划', lambda: WeeklyReport(self).open(), BLUE))
        completed = sum(day['total'] > 0 and day['done'] == day['total'] for day in history)
        total = sum(self.store.elapsed(day) for day in history)
        content.add_widget(label(f'{len(history)} 天有计划  /  {completed} 天全部完成  /  共计 {total // 60} 分钟',
                                       color=CYAN))
        stats = self.store.statistics(self.day)
        content.add_widget(label(f'连续 {stats["streak"]} 天  /  本周 {stats["week_days"]} 天'
                                      f'  /  本周 {stats["week_seconds"] // 60} 分钟', color=BLUE, size=12))
        progress = self.store.skill_progress()
        speed_panel = card()
        speed_panel.add_widget(label('技能档案  /  BPM', bold=True))
        speed_panel.add_widget(label('稳定速度取最近一次同内容、同速连续两轮达标的速度。', size=12, color=MUTED))
        for item in sorted(progress.values(), key=lambda p: p['latest']['id'], reverse=True):
            latest = item['latest']
            speed_panel.add_widget(label(attempt_title(latest), color=CYAN, size=13))
            speed_panel.add_widget(label(f'最近 {latest["bpm"]} · 单次最高 {item["best"] or "—"} · '
                                         f'稳定 {item["stable"] or "—"} · {item["count"]} 轮', size=12))
        if not progress:
            speed_panel.add_widget(label('打开一项练习，跟拍后保存本轮结果，进步会记录在这里。', color=MUTED))
        for attempt in self.store.recent_attempts(5):
            result = '达标' if attempt['clean'] else '待巩固'
            speed_panel.add_widget(label(f'{attempt["day"]} · {attempt_title(attempt)} · '
                                         f'{attempt["bpm"]} BPM · {result}', size=11, color=MUTED))
            if attempt['note']:
                speed_panel.add_widget(label(attempt['note'], size=12))
        content.add_widget(speed_panel)
        panel = card()
        week = self.review_week.isoformat()
        end = self.review_week + timedelta(days=6)
        panel.add_widget(label(f'每周复盘  ·  {week} 至 {end.isoformat()}', color=AMBER, bold=True))
        notes = editor(self.store.get_review(week), '录音回放：哪里更稳？哪里有杂音？下周只改哪一件事？')
        self.review_editor = notes
        panel.add_widget(notes)
        save = button('保存复盘', self.save_weekly_review)
        save.bind(on_release=lambda *_: setattr(save, 'text', '复盘已保存'))
        notes.bind(text=lambda *_: setattr(save, 'text', '保存复盘'))
        panel.add_widget(row(button('上一周', lambda: self.change_week(-1)), save,
                             button('下一周', lambda: self.change_week(1))))
        content.add_widget(panel)
        if not history:
            content.add_widget(label('还没有练习记录。开始今日练习后会出现在这里。', color=MUTED))
        for day in history:
            panel = card()
            mode = minutes_for(day['mode'])
            panel.add_widget(label(f"{day['day']}  ·  本轮 {mode} 分钟  ·  "
                                   f"{day['current_done']}/{day['current_total']} 项", color=CYAN, bold=True))
            finished = day['previous_rounds'] + int(0 < day['current_total'] == day['current_done'])
            panel.add_widget(label(f'当天完成 {finished} 轮  ·  累计 {duration(self.store.elapsed(day))}', size=12))
            if day['note']:
                panel.add_widget(label(day['note'], color=MUTED))
            content.add_widget(panel)

    def change_week(self, direction):
        self.save_weekly_review()
        self.review_editor = None
        self.review_week += timedelta(weeks=direction)
        self.show('history')

    def on_stop(self):
        if self.coach_closed:
            return
        self.coach_closed = True
        if self.lab:
            self.lab.dismiss(animation=False)
        if self.active_tool:
            self.active_tool.dismiss(animation=False)
        if self.focus_view:
            self.focus_view.dismiss(animation=False)
        if self.recorder:
            self.recorder.close(discard=True)
        if self.take_browser:
            self.take_browser.dismiss(animation=False)
        if self.draft:
            self.recordings.delete(self.draft)
        self.shell.safe_area.close()
        if self.listening:
            self.listening.stop()
        self.page_coach.close()
        if self.tuner is not None:
            self.tuner.close()
        if self.coach_view is not None:
            self.coach_view.close()
        self.coach_history.close()
        self.clock_event.cancel()
        self.metro_event.cancel()
        self.save_today_note()
        self.save_weekly_review()
        self.store.pause(self.day)
        self.metronome.stop()

    def on_resume(self):
        if platform == 'android':
            self.shell.safe_area.refresh()

    def on_pause(self):
        if self.lab:
            self.lab.cancel()
        if self.active_tool:
            self.active_tool.pause_media()
        if self.focus_view and self.recorder:
            self.focus_view.finish_capture(review=False)
        if self.take_browser:
            self.take_browser.stop_audio()
        if self.listening:
            self.listening.stop()
        if platform != 'android' and self.page_coach.panel:
            self.page_coach.panel.cancel_audio()
        if self.tuner_dialog is not None:
            self.tuner_dialog.dismiss(animation=False)
        self.metronome.stop()
        return True


if __name__ == '__main__':
    TrainMusicApp().run()
