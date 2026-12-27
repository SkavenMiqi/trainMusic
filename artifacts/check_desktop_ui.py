"""Check the transplanted UI workflow using a temporary database and actual rendering."""
import json
import math
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUTPUT = ROOT / 'artifacts' / 'electric'
OUTPUT.mkdir(exist_ok=True)

from kivy.base import EventLoop
from kivy.clock import Clock
from kivy.core.text import Label as CoreLabel
from kivy.core.window import Window
from kivy.input.motionevent import MotionEvent
from kivy.metrics import dp
from kivy.uix.modalview import ModalView
from kivy.uix.label import Label
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput

from main import EXERCISES, PRACTICE_TARGETS, PracticeScrollView, TrainMusicApp
from daily_plan import DURATIONS, mode_for
from guitar_guides import GUIDES
from instrument_ui.guitar_diagram import GuitarThumbnail
from instrument_ui.guide_player import GuidePlayer
from instrument_ui.plan_popup import HomePlanner, PlanPopup
from instrument_ui.rotary import RotaryEncoder
from lesson_tabs import lesson_tab
from tuner import TUNINGS


def descendants(widget):
    yield widget
    for child in widget.children:
        yield from descendants(child)


class Pointer(MotionEvent):
    def __init__(self, x, y, button='left'):
        super().__init__('ui-check', id(self), (x, y), is_touch=True)
        self.button = button
        self.profile = ['pos', 'button']
        self.move_to(x, y)

    def depack(self, args):
        self.sx, self.sy = args[0] / Window.width, args[1] / Window.height
        super().depack(args)

    def move_to(self, x, y):
        self.move((x, y))
        self.scale_for_screen(Window.width, Window.height)


def click(widget):
    # These controls use parent coordinates. Calling their handlers exercises
    # ButtonBehavior without OS pointer position or focus dependencies.
    touch = Pointer(*widget.center)
    widget.on_touch_down(touch)
    touch.grab_current = widget
    widget.on_touch_up(touch)


def visible_click(widget):
    touch = Pointer(*widget.to_window(*widget.center))
    EventLoop.post_dispatch_input('begin', touch)
    EventLoop.post_dispatch_input('end', touch)


def turn(encoder, direction=1):
    encoder.on_touch_down(Pointer(*encoder.center, button='scrollup' if direction > 0 else 'scrolldown'))


def key(root, caption):
    return next(widget for widget in descendants(root) if getattr(widget, 'text', '') == caption)


class CheckApp(TrainMusicApp):
    def build(self):
        self.checks, self.failure = [], None
        self.screenshots = {}
        root = super().build()
        self.steps = self.workflow()
        return root

    def on_start(self):
        Clock.schedule_once(lambda _: Clock.schedule_once(self.advance, 1.3), 0)

    def advance(self, _dt):
        try:
            wait = next(self.steps)
        except StopIteration:
            self.finish()
            return
        except Exception:
            self.failure = traceback.format_exc()
            self.finish()
            return
        Clock.schedule_once(self.advance, wait)

    def capture(self, name):
        from PIL import Image
        from kivy.graphics.opengl import glReadPixels, GL_RGBA, GL_UNSIGNED_BYTE
        size = tuple(map(int, Window.size))
        pixels = glReadPixels(0, 0, *size, GL_RGBA, GL_UNSIGNED_BYTE)
        image = Image.frombytes('RGBA', size, pixels).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        image.save(OUTPUT / f'{name}.png')
        self.screenshots[name] = {'pixels': size, 'window': tuple(Window.system_size)}

    def close_dialogs(self):
        for child in list(Window.children):
            if isinstance(child, ModalView):
                child.dismiss(animation=False)

    def dialog(self, kind=ModalView):
        return next(child for child in Window.children if isinstance(child, kind))

    def check(self, name):
        self.checks.append(name)
        print(f'PASS {name}', flush=True)

    def home_geometry(self):
        shell = self.shell
        assert abs(shell._topbar.height - dp(54)) < 1
        assert abs(shell._task_card.height - dp(110)) < 1
        left = shell._deployment_cover.parent.parent
        right = shell._warmup.parent
        assert abs(left.width / (left.width + right.width) - .32) < .002
        assert left.right < right.x
        assert shell._warmup.width > 0 and shell._warmup.height > 0

    def guide_bounds(self, popup, expected):
        scroll = next(widget for widget in descendants(popup) if isinstance(widget, PracticeScrollView))
        labels = [widget for widget in descendants(scroll) if isinstance(widget, Label)]
        for text in expected:
            rendered = next(widget for widget in labels if ''.join(widget.text.split()) == ''.join(text.split()))
            rendered.texture_update()
            font = CoreLabel(font_name=rendered.font_name, font_size=rendered.font_size)
            for line in rendered.text.splitlines():
                assert font.get_extents(line)[0] <= rendered.width + 1, (line, rendered.width)
                assert line.strip() not in ('1.', '2.'), rendered.text
            assert rendered.texture_size[1] <= rendered.height + 1
        details = scroll.children[0]
        assert details.padding[2] >= scroll.bar_width + dp(4)
        return scroll

    def exercise_bounds(self, popup, exercise):
        expected = [GUIDES[exercise.key].detail, *(f'{number}. {step}' for number, step in enumerate(exercise.steps, 1)),
                    f'自检：{exercise.check}']
        if exercise.key in PRACTICE_TARGETS:
            expected.append(PRACTICE_TARGETS[exercise.key].counting)
        return self.guide_bounds(popup, expected)

    def tuner_checks(self, popup, selection):
        from unittest.mock import patch
        with patch('main.MicrophoneTuner.start'):
            click(key(popup, '开始麦克风'))
        def displayed(fragment):
            return any(fragment in getattr(w, 'text', '') for w in descendants(popup))
        self.tuner.publish(73.4, None)
        self.tuner.publish(None, None)
        yield 1.2
        assert displayed('73.4 Hz') and displayed('上次读数')
        self.tuner.publish(74.2, None)
        yield .2
        assert displayed('74.2 Hz') and not displayed('上次读数')
        self.tuner.publish(None, None)
        yield 4.3
        assert displayed('74.2 Hz')
        yield 1
        assert displayed('等待单根空弦') and not displayed('74.2 Hz')
        self.tuner.publish(73.4, None)
        self.tuner.publish(None, None)
        yield .2
        selection.text = selection.values[6]
        assert not displayed('73.4 Hz')
        self.check('tuner hold, replacement, timeout and string change')

    def next_round_checks(self, shell, cover, warmup):
        assert not cover.locked
        click(key(warmup, '再练一轮'))
        yield .3
        popup = self.dialog(PlanPopup)
        popup.slider.value = 30
        yield .3
        popup.confirm()
        yield .6
        assert shell._task_card._count.text == '0/6'
        assert warmup.current and self.timer_session['active_since'] is not None
        assert self.daily_plan.total == 30 and cover.locked
        self.capture('home-next-round')
        self.check('redeploy after completion')

    def practice_checks(self):
        self.deploy('quick')
        yield .8
        self.open_tuner()
        yield .4
        popup = self.dialog()
        selection = next(w for w in descendants(popup) if isinstance(w, Spinner) and '自动选弦' in w.values)
        yield from self.tuner_checks(popup, selection)
        self.close_dialogs()
        yield .4
        for item in EXERCISES:
            self.toggle_item(item.key)
        yield .5
        self.close_dialogs()
        yield .4
        yield from self.next_round_checks(self.shell, self.shell._deployment_cover, self.shell._warmup)

    def workflow(self):
        shell = self.shell
        yield from self.coach_checks()
        warmup = shell._warmup
        cover = shell._deployment_cover
        assert self.store.get_day(self.day)[0] is None
        self.home_geometry()
        self.capture('home-default')
        home = next(widget for widget in descendants(warmup) if isinstance(widget, HomePlanner))
        slider = home.slider
        assert slider.value == 45
        touch = Pointer(slider.x + 1, slider.center_y)
        slider.on_touch_down(touch)
        touch.grab_current = slider
        for i, minutes in enumerate(DURATIONS):
            touch.move_to(slider.x + slider.padding + (slider.width - slider.padding * 2) * i / 7,
                          slider.center_y)
            slider.on_touch_move(touch)
            assert home.mode == mode_for(minutes) and home.readout.text == f'{minutes} 分钟'
            assert sum(int(r.minutes.text.split()[0]) for r in home.rows) == minutes
        slider.on_touch_up(touch)
        assert self.store.get_day(self.day)[0] is None
        self.check('drag through eight durations with live preview and no writes')
        Window.size = (360, 800)
        yield .55
        self.capture('home-slider')
        Window.size = (1200, 900)
        yield .6
        self.home_geometry()
        self.capture('home-empty')
        self.check('empty home matches reference geometry')
        Window.size = (540, 1200)
        yield .6
        self.home_geometry()
        self.capture('home-empty-portrait')
        Window.size = (1200, 900)
        yield .6
        click(key(cover, '顺序部署'))
        yield .3
        popup = self.dialog(PlanPopup)
        assert popup.sequential and popup.slider.value == 120
        popup.slider.value = 15
        click(key(popup, 'EXECUTE / 确认部署'))
        yield .7
        assert self.timer_session['mode'] == 'quick' and len(self.plan) == 6
        assert cover.locked
        self.capture('home-deployed')
        self.check('sequential deployment and locked cover')
        tuning_dial = lambda: next(widget for widget in descendants(warmup)
                                  if isinstance(widget, RotaryEncoder) and widget.maximum == 2)
        string_dial = lambda: next(widget for widget in descendants(warmup)
                                  if isinstance(widget, RotaryEncoder) and widget.maximum == 6)
        turn(tuning_dial())
        turn(string_dial())
        yield .3
        assert self.tuning == 'Drop D' and self.target_string == 1
        assert key(warmup, '6 弦 · D2')
        click(key(warmup, '打开调音器'))
        yield .3
        popup = self.dialog()
        tuning = next(widget for widget in descendants(popup) if isinstance(widget, Spinner) and 'Drop D' in widget.values)
        selection = next(widget for widget in descendants(popup) if isinstance(widget, Spinner) and '自动选弦' in widget.values)
        assert tuning.text == 'Drop D' and selection.text == '6 弦 · D2'
        yield from self.tuner_checks(popup, selection)
        tuning.text = '降半音'
        assert self.target_string == 6 and selection.text == '1 弦 · E♭4'
        self.close_dialogs()
        yield .3
        assert key(warmup, '降半音') and key(warmup, '1 弦 · E♭4')
        turn(string_dial())
        turn(tuning_dial())
        assert self.target_string == 6 and self.tuning == '降半音'
        for _ in range(6):
            turn(string_dial(), -1)
        turn(string_dial(), -1)
        turn(tuning_dial(), -1)
        turn(tuning_dial(), -1)
        turn(tuning_dial(), -1)
        assert self.target_string == 0 and self.tuning == next(iter(TUNINGS))
        # Exercise touch dragging as well as wheel input on the rebuilt controls.
        encoder = string_dial()
        touch = Pointer(*encoder.center)
        encoder.on_touch_down(touch)
        touch.move_to(encoder.center_x, encoder.center_y + dp(18))
        encoder.on_touch_move(touch)
        encoder.on_touch_up(touch)
        assert self.target_string == 1 and key(warmup, '6 弦 · E2'), self.target_string
        turn(string_dial(), -1)
        for name, size in [('home-default-deployed', (800, 600)), ('home-medium-deployed', (432, 880)),
                           ('home-narrow-deployed', (360, 800))]:
            Window.size = size
            yield .6
            self.home_geometry()
            assert tuning_dial().height > 0 and string_dial().height > 0
            self.capture(name)
        Window.size = (1200, 900)
        yield .6
        self.check('tuning dials, bounds, touch dragging and tuner round-trip sync')
        click(key(warmup, '正好'))
        yield .5
        assert warmup.current['id'] == 'picking'
        assert self.metronome.bpm == warmup.bpm == 50
        assert shell._task_card._count.text == '1/6'
        encoder = next(widget for widget in descendants(warmup) if isinstance(widget, RotaryEncoder) and widget.maximum == 300)
        encoder.on_touch_down(Pointer(*encoder.center, button='scrollup'))
        assert warmup.bpm == self.metronome.bpm == 51
        yield .2
        self.capture('home-active')
        Window.size = (800, 600)
        yield .6
        self.home_geometry()
        self.capture('home-default-active')
        Window.size = (1200, 900)
        yield .6
        self.check('task advancement and BPM rotary input')
        actions = warmup.metro_panel
        timer = self.topbar._system_bus.timer
        assert timer.running
        visible_click(timer)
        yield .25
        assert not timer.running and timer.caption.text == '暂停'
        self.capture('paused-countdown')
        visible_click(timer)
        yield .2
        assert timer.running
        visible_click(actions.play)
        yield .45
        assert self.metronome.running and actions.play.latched
        self.capture('live-console')
        visible_click(actions.play)
        yield .2
        assert not self.metronome.running
        from unittest.mock import patch
        for tap in (100, 100.6):
            with patch('metronome.monotonic', return_value=tap):
                visible_click(key(actions, 'TAP'))
        assert self.metronome.bpm == warmup.bpm == 100
        assert key(warmup, '100 BPM')
        visible_click(key(actions, '设置'))
        yield .4
        assert self.metro_display is not None and self.metronome.bpm == 100
        self.capture('tools')
        self.metronome.set_bpm(72)
        self.toggle_metronome()
        yield .3
        assert self.metronome.running and self.metro_display[2].latched
        self.toggle_metronome()
        assert not self.metronome.running
        self.close_dialogs()
        yield .3
        assert warmup.bpm == 72
        click(key(warmup, '太吃力'))
        yield .5
        attempt = self.store.day_attempts(self.day)[0]
        assert attempt['bpm'] == 72 and not attempt['clean']
        assert '太吃力' in attempt['note'] and self.metronome.division == 2
        assert shell._task_card._count.text == '2/6'
        self.check('countdown transport, direct metronome controls and self-assessment persistence')
        x, bottom, top = cover._rail()
        touch = Pointer(x, bottom)
        cover.on_touch_down(touch)
        touch.move_to(x, top)
        cover.on_touch_move(touch)
        cover.on_touch_up(touch)
        yield .7
        assert not cover.locked
        click(key(cover, '修改模板'))
        yield .35
        popup = self.dialog(PlanPopup)
        self.capture('template-edit')
        popup.select_mode('standard')
        popup.move(0, 1)
        popup.confirm()
        assert self.store.sequence('standard')[0].key == 'picking'
        popup.dismiss(animation=False)
        click(key(cover, '手选部署'))
        yield .25
        popup = self.dialog(PlanPopup)
        popup.slider.value = 45
        yield .3
        popup = self.dialog(PlanPopup)
        self.capture('plan')
        preview = popup._plan
        popup.confirm()
        yield .6
        assert self.timer_session['mode'] == 'standard'
        assert self.daily_plan == preview
        assert sum(item['completed'] for item in self.plan) == 2
        assert cover.locked
        self.check('vertical unlock, template editing and manual redeployment preserve progress')
        self.open_tasks()
        yield .3
        self.note_editor.text = '曲目 A · 第 1–2 小节 · 72 BPM'
        self.capture('tasks')
        self.close_dialogs()
        assert '72 BPM' in self.store.get_day(self.day)[0]['note']
        self.open_exercise(EXERCISES[1])
        yield .4
        popup = self.dialog()
        self.exercise_bounds(popup, EXERCISES[1])
        self.capture('exercise')
        result = next(widget for widget in descendants(popup) if isinstance(widget, Spinner))
        result.text = result.values[0]
        inputs = [widget for widget in descendants(popup) if isinstance(widget, TextInput)]
        next(widget for widget in inputs if widget.input_filter == 'int').text = '65'
        next(widget for widget in inputs if widget.multiline).text = '测试片段 · 两轮干净'
        click(key(popup, '保存本轮记录'))
        assert self.store.exercise_progress()['picking']['best'] == 65
        self.close_dialogs()
        self.open_exercise(warmup.current['exercise'])
        yield .35
        popup = self.dialog()
        result = next(widget for widget in descendants(popup) if isinstance(widget, Spinner))
        result.text = result.values[0]
        click(key(popup, '保存本轮记录'))
        self.close_dialogs()
        yield .35
        assert warmup.bpm == self.metronome.bpm == 55, (warmup.bpm, self.metronome.bpm)
        self.check('task notes and detailed practice recording')
        self.show('history')
        yield .5
        self.capture('review')
        self.review_editor.text = '下周集中练换弦时的同步。'
        self.change_week(-1)
        self.change_week(1)
        assert self.review_editor.text == '下周集中练换弦时的同步。'
        stats = shell._stats_panel
        stats._set_view('month')
        stats._set_metric('done')
        stats._show_section('calendar')
        yield .4
        self.capture('calendar')
        stats._calendar._show_day(self.day)
        yield .35
        self.capture('day-detail')
        self.close_dialogs()
        self.check('trend, calendar, day detail and weekly review')
        self.show('course')
        yield .5
        assert self.course_scroll.scroll_y == 1
        self.toggle_stage(1)
        yield .2
        assert 1 in self.store.milestones()
        self.capture('course')
        self.show('archive')
        yield .5
        library = shell._library_panels['guides']
        assert len(library._grid.children) == 12
        library._search.text = '力量和弦'
        yield .5
        assert len(library._pending_rows) == 2
        self.capture('archive')
        self.open_drill(20)
        yield .4
        self.guide_bounds(self.dialog(), [GUIDES['drill-20'].detail])
        self.capture('power-chord')
        self.close_dialogs()
        shell._library_view.current = 'chords'
        yield .5
        chords = shell._library_panels['chords']
        chords._search.text = 'Am'
        yield .5
        assert chords._pending_rows[0]['name_zh'] == 'Am'
        self.capture('chords')
        chords._pending_rows[0]['open']()
        yield .3
        self.close_dialogs()
        self.check('course milestones, guide search and chord library')
        self.show('today')
        Window.size = (360, 800)
        yield .6
        self.home_geometry()
        diagram = next(widget for widget in descendants(warmup) if isinstance(widget, GuitarThumbnail))
        assert diagram._columns == 4
        self.capture('home-narrow')
        for page in ('course', 'archive', 'history', 'ai'):
            self.show(page)
            yield .5
            self.capture(f'{page}-narrow')
        self.show('archive')
        shell._library_view.current = 'guides'
        yield .35
        click(library._filter_btns['动图'])
        yield .4
        assert len(library._grid.children) == 9
        self.capture('gallery')
        next(r for r in library._pending_rows if r['clip'] == 'pull')['open']()
        yield .3
        assert next(w for w in descendants(self.dialog()) if isinstance(w, GuidePlayer)).mode == 'pull'
        click(key(self.dialog(), '动图来源'))
        yield .25
        assert key(self.dialog(), '电吉他动图  /  作者与许可')
        self.close_dialogs()
        self.check('gallery opens selected animation and offline credits')
        self.show('today')
        self.open_tuner()
        yield .35
        assert self.tuner_dialog is not None
        self.capture('tuner-narrow')
        self.close_dialogs()
        assert self.tuner_dialog is None
        self.open_practice_tools()
        yield .35
        self.open_metronome()
        yield .35
        popup = self.dialog()
        signature = next(widget for widget in descendants(popup)
                         if isinstance(widget, Spinner) and '6/8' in widget.values)
        signature.text = '6/8'
        yield .25
        self.capture('metronome-settings-narrow')
        assert self.metronome.signature == '6/8'
        self.close_dialogs()
        yield .25
        assert key(warmup, '6 拍/小节')
        self.open_deploy()
        yield .35
        popup = self.dialog(PlanPopup)
        popup.slider.value = 120
        yield .2
        self.capture('plan-narrow')
        self.close_dialogs()
        assert self.daily_plan.total == 45
        self.open_exercise(EXERCISES[2])
        yield .4
        popup = self.dialog()
        player = next(w for w in descendants(popup) if isinstance(w, GuidePlayer))
        assert player.playing and 'palm_mute' in player.modes and player.mode == 'lesson'
        click(key(popup, '暂停计时'))
        yield .55
        assert self.timer_session['active_since'] is None
        click(key(popup, '继续计时'))
        assert self.timer_session['active_since'] is not None
        click(key(popup, f'跟谱练习  ·  {self.target_bpm("rhythm")} BPM'))
        yield .35
        assert self.metronome.running and self.metronome.signature == '4/4'
        assert player.sheet.active == warmup._preview.active
        self.capture('play-along')
        click(key(popup, '停止节拍'))
        assert not self.metronome.running
        player.select_mode('palm_mute')
        yield .3
        self.capture('palm-mute')
        first = player.index
        yield 1.1
        assert player.index != first
        player.step()
        assert not player.playing
        player.toggle()
        click(key(popup, '分段'))
        yield .3
        assert next(w for w in descendants(popup) if isinstance(w, PracticeScrollView)).scroll_y < 1
        self.capture('rhythm-phases')
        self.close_dialogs()
        assert not player.playing
        self.open_drill(16)
        yield .3
        player = next(w for w in descendants(self.dialog()) if isinstance(w, GuidePlayer))
        player.step(3)
        yield .15
        self.capture('bend')
        self.close_dialogs()
        self.check('electric guitar animation, frame advance, section navigation and cleanup')
        for index, modes in [(8, ('palm_mute',)), (14, ('hammer', 'pull')), (17, ('vibrato',)),
                             (22, ('sweep',)), (23, ('harmonic',)), (24, ('mute',)),
                             (28, ('chords',)), (13, ('scale',))]:
            self.open_drill(index)
            yield .22
            player = next(w for w in descendants(self.dialog()) if isinstance(w, GuidePlayer))
            for mode in modes:
                player.select_mode(mode, autoplay=False)
                assert player.mode == mode and player.count > 1
                for _ in range(player.count):
                    player.step()
                assert player.index == 0
                player.step(1)
                yield .12
                self.capture('clip-' + mode)
            self.close_dialogs()
        self.check('all nine offline GIFs decode and loop')
        Window.size = (540, 1200)
        yield .6
        self.capture('home-active-portrait')
        Window.size = (432, 880)
        yield .6
        self.capture('home-medium')
        self.open_exercise(warmup.current['exercise'])
        yield .35
        self.exercise_bounds(self.dialog(), warmup.current['exercise'])
        self.capture('exercise-narrow')
        self.close_dialogs()
        self.check('360, 432 and 540 pixel portrait layouts')
        for width in (360, 432):
            Window.size = (width, 800 if width == 360 else 880)
            yield .5
            for exercise in EXERCISES:
                self.open_exercise(exercise)
                yield .25
                popup = self.dialog()
                scroll = self.exercise_bounds(popup, exercise)
                if exercise.key == 'setup':
                    self.close_dialogs()
                    continue
                save = key(popup, '保存本轮记录')
                scroll.scroll_to(save, padding=dp(8), animate=False)
                yield .2
                x, y = save.to_window(*save.pos)
                sx, sy = scroll.to_window(*scroll.pos)
                assert sx <= x and x + save.width <= sx + scroll.width + 1
                assert sy <= y and y + save.height <= sy + scroll.height + 1
                if exercise.key == 'picking':
                    result = next(widget for widget in descendants(popup) if isinstance(widget, Spinner))
                    result.text = '仍需巩固'
                    before = len(self.store.day_attempts(self.day))
                    visible_click(save)
                    yield .1
                    assert len(self.store.day_attempts(self.day)) == before + 1
                    self.capture(f'exercise-save-{width}')
                self.close_dialogs()
                yield .1
        self.check('guide wrapping, scrollbar clearance and visible save controls at 360 and 432 widths')
        # Select the AI icon through the original five-position page dial.
        dial = shell._page_selector
        x, y = dial._page_dial_center()
        ox, oy = dial._icon_offsets()
        touch = Pointer(x + ox * math.cos(math.radians(-45)), y + oy * math.sin(math.radians(-45)))
        dial.on_touch_down(touch)
        dial.on_touch_up(touch)
        yield .4
        assert self.page == shell.sm.current == 'ai'
        assert dial.value == 5
        self.capture('ai')
        self.coach_view.open_settings()
        yield .3
        self.capture('ai-settings')
        self.close_dialogs()
        self.check('shared page dial and AI settings')
        self.show('today')
        yield .5
        assert not shell.sm.transition.is_active
        while warmup.current:
            click(key(warmup, '正好'))
        yield .4
        assert all(self.store.get_day(self.day)[1].values())
        assert self.timer_session['active_since'] is None
        assert shell._task_card._count.text == '6/6'
        self.capture('completion-report')
        self.close_dialogs()
        yield .3
        self.capture('home-completed')
        self.check('completion report, stopped timer and six-task progress')
        yield from self.next_round_checks(shell, cover, warmup)
        for stage in range(1, 6):
            for skill in PRACTICE_TARGETS:
                player = GuidePlayer(skill, lesson=lesson_tab(stage, skill))
                player.sheet.size = dp(264), dp(166)
                for _ in range(player.count):
                    player.step()
                    assert player.sheet.active == player.index
                player.stop()
        self.check('all 25 lesson tabs draw and step across bars')

    def coach_checks(self):
        from guitar_guides import chord_catalog
        from unittest.mock import patch
        from ai_coach import CoachConfig
        ai = self.page_coach
        bus = self.topbar._system_bus
        slider = bus.output.slider
        touch = Pointer(slider.x + 1, slider.center_y)
        slider.on_touch_down(touch)
        touch.grab_current = slider
        for mode in range(4):
            touch.move_to(slider.x + slider.width*(mode+.5)/4, slider.center_y)
            slider.on_touch_move(touch)
            assert self.coach_history.output_mode(self.coach_view.chat_id) == slider.mode == mode
        slider.on_touch_up(touch)
        self.check('four output levels, active chat persistence')
        for name in ('archive', 'history', 'ai', 'course', 'today'):
            self.show(name)
            yield .3
            visible_click(bus.coach_key)
            yield .25
            assert ai.panel and ai.panel.answer
            if name == 'today':
                self.capture('coach-home')
                assert ai.panel.output_control.slider.mode == 3
                ai.panel.output_control.slider._select_at(ai.panel.output_control.slider.x)
                assert slider.mode == 0
                self.coach_view.set_output_mode(2)
            visible_click(key(ai.panel, '关闭'))
            yield .2
            assert not ai.panel and self.page == name
        self.check('integrated coach key on all five screens')
        Window.size = (360, 800)
        yield .3
        self.capture('coach-button')
        self.open_drill(14, clip='diagram')
        yield .3
        source = self.dialog()
        player = source.coach_player
        visible_click(key(source, 'AI'))
        yield .3
        panel = ai.panel
        assert not player.playing and '击弦' in panel.page.title
        with patch('coach_ui.floating.WindowsSpeech.start', lambda job, done, **kw: done('这个指法怎么练', '')):
            visible_click(panel.mic)
            yield .3
        assert '这个指法怎么练' in panel.output.text and '7 品' in panel.answer
        self.capture('coach-drill')
        visible_click(key(panel, '关闭'))
        yield .3
        assert source is self.dialog() and player.playing
        self.close_dialogs()
        self.check('voice callback, frozen step and resume')
        self.open_drill(23)
        yield .35
        popup = self.dialog()
        visible_click(key(popup, '对比听'))
        yield .4
        assert self.listening and self.listening.sound.state == 'play'
        self.capture('listen-pinch')
        yield 2.1
        assert '人工泛音' in self.listening.status.text
        self.close_dialogs()
        assert not self.listening
        self.open_chord(chord_catalog()[0])
        yield .3
        visible_click(key(self.dialog(), '逐弦听'))
        yield .3
        assert self.listening and self.listening.diagram.heard == 5
        self.capture('listen-chord')
        visible_click(key(self.dialog(), '下一套'))
        yield .2
        assert not self.listening
        visible_click(key(self.dialog(), '扫弦听'))
        yield .25
        assert self.listening and self.listening.sound.state == 'play'
        self.check('pinch comparison, chord playback and string highlight')
        original = self.coach_config
        self.coach_config = CoachConfig(key='test-only')
        visible_click(key(self.dialog(), 'AI'))
        yield .3
        panel = ai.panel
        assert '指法 2/' in panel.page.title and '3 品' in panel.answer
        self.capture('coach-chord')
        with patch('page_coach.request_coach', return_value={'content':'测试回答'}) as model:
            self.coach_view.set_output_mode(1)
            panel.input.text = '怎么按'
            visible_click(panel.send)
            yield .3
            assert panel.answer == '测试回答'
            assert '指法 2/' in model.call_args.args[1][0]['content']
            assert '适度' in model.call_args.args[1][0]['content']
        self.coach_config = original
        self.close_dialogs()
        Window.size = (800, 600)
        yield .35
        self.check('selected chord shape and mock online answer')

    def finish(self):
        result = {'checks': self.checks, 'failure': self.failure, 'database': 'temporary',
                  'reference': 'fitness-original current UI', 'screenshots': self.screenshots}
        report = 'coach-check.json' if '--coach-only' in sys.argv else 'desktop-check.json'
        if '--practice-only' in sys.argv:
            report = 'practice-check.json'
        (OUTPUT / report).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        if self.failure:
            print(self.failure, file=sys.stderr)
        self.stop()


if __name__ == '__main__':
    if '--coach-only' in sys.argv:
        CheckApp.workflow = CheckApp.coach_checks
    if '--practice-only' in sys.argv:
        CheckApp.workflow = CheckApp.practice_checks
    Window.size = (800, 600)
    with tempfile.TemporaryDirectory(prefix='trainmusic-ui-') as data:
        app = CheckApp()
        app._user_data_dir = data
        app.run()
        if app.failure:
            raise SystemExit(1)
