"""Fitness current-target console connected to guitar practice."""
import re

from kivy.metrics import dp
from kivy.core.text import Label as CoreLabel
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label

from curriculum import PRACTICE_TARGETS
from lesson_tabs import lesson_tab
from tuner import TUNINGS, note_name
from . import theme
from .controls import MechanicalButton
from .exercise_swap_ui import PracticeMetronome, instrument_frame
from .guitar_diagram import GuitarThumbnail
from .plan_popup import HomePlanner
from .rotary import RotaryEncoder
from coach_ui.appearance import state as appearance


class WarmupWidget(BoxLayout):
    def __init__(self, app, **kwargs):
        super().__init__(orientation='vertical', padding=[dp(2), dp(2)], spacing=dp(4), **kwargs)
        self.app = app
        self.metro_panel = None
        self.current = None
        self._current_key = None
        header = BoxLayout(size_hint_y=None, height=dp(30))
        self._title = Label(markup=True, color=theme.TEXT_PRIMARY, font_size=dp(theme.FONT_H3),
                            bold=True, halign='left', valign='middle')
        self._title.bind(size=self._title.setter('text_size'))
        header.add_widget(self._title)
        self.focus_button = MechanicalButton(text='专注练习', kind='command', bold=True,
                                             color=theme.VFD_ORANGE, font_size=dp(13),
                                             size_hint_x=None, width=dp(82))
        self.focus_button.bind(on_release=lambda *_: app.open_focus())
        header.add_widget(self.focus_button)
        self._count = Label(color=theme.TEXT_MUTED, font_size=dp(theme.FONT_CAPTION), bold=True,
                            halign='right', valign='middle', size_hint_x=None, width=dp(44))
        self._count.bind(size=self._count.setter('text_size'))
        header.add_widget(self._count)
        self.add_widget(header)
        self._body_inner = BoxLayout(orientation='vertical', spacing=dp(4))
        self.add_widget(self._body_inner)
        self.refresh()
        appearance.bind(enhanced=self.refresh)

    def refresh(self, *_):
        self.metro_panel = None
        self._metro_controls = ()
        self._body_inner.clear_widgets()
        self._preview = None
        self.planner = None
        self._title.text = '[b]当前目标[/b]'
        plan = self.app.plan
        self.current = next((item for item in plan if not item['completed']), None)
        available = bool(self.current and self.current['id'] in PRACTICE_TARGETS)
        self.focus_button.disabled = not available
        self.focus_button.opacity = float(available)
        self.focus_button.width = dp(74) if available else 0
        if self.app.metronome.paused and (not available or self.current['id'] != self._current_key):
            self.app.metronome.stop()
        if not plan:
            self._title.text = '[color=ff9950][size=10sp]DAILY PLAN[/size][/color]\n[b]今日训练时长[/b]'
            self._count.text = ''
            self.planner = HomePlanner(self.app)
            self._body_inner.add_widget(self.planner)
            return
        self._count.text = f'{sum(item["completed"] for item in plan)}/{len(plan)}'
        if self.current is None:
            self.app.metronome.stop()
            self._title.text = '[color=00ffcc][size=10sp]MISSION COMPLETE[/size][/color]\n[b]全部完成[/b]'
            notice = Label(text='[color=ff5d5d][b]SESSION REPORT[/b][/color]\n'
                                f'本轮 {len(plan)} 项练习已完成。\n点击底部「今日任务」写下曲目、小节与卡点。',
                           markup=True, color=theme.TEXT_PRIMARY, font_size=dp(12), halign='left', valign='top')
            notice.bind(size=notice.setter('text_size'))
            self._body_inner.add_widget(notice)
            again = MechanicalButton(text='再练一轮', kind='system', color=theme.VFD_ORANGE,
                                     font_size=dp(12), size_hint_y=None, height=dp(36))
            again.bind(on_release=lambda *_: self.app.open_deploy())
            self._body_inner.add_widget(again)
            key = MechanicalButton(text='查看练习复盘', kind='system', color=theme.VFD_CYAN,
                                   font_size=dp(12), size_hint_y=None, height=dp(32))
            key.bind(on_release=lambda *_: self.app.show('history'))
            self._body_inner.add_widget(key)
            return
        exercise = self.current['exercise']
        if exercise.key in PRACTICE_TARGETS:
            metro = self.app.metronome
            previous = metro.bpm, metro.division
            metro.bpm = self.app.target_bpm(exercise.key)
            if exercise.key != self._current_key:
                metro.division = PRACTICE_TARGETS[exercise.key].division
            if previous != (metro.bpm, metro.division):
                metro.restart()
        self._current_key = exercise.key
        self._body_inner.add_widget(self._make_card(exercise))
        console = BoxLayout(orientation='vertical', spacing=dp(4))
        top = BoxLayout(spacing=dp(4))
        preview = BoxLayout(padding=dp(4))
        instrument_frame(preview, theme.VFD_CYAN)
        diagram = GuitarThumbnail(key=exercise.key, compact=True,
                                  lesson=lesson_tab(self.app.daily_plan.stage, exercise.key))
        self._preview = diagram
        diagram.bind(on_release=lambda *_: self.app.open_exercise(exercise))
        preview.add_widget(diagram)
        top.add_widget(preview)
        cues = BoxLayout(orientation='vertical', padding=dp(4))
        instrument_frame(cues, theme.VFD_ORANGE)
        self._phase_label = Label(color=theme.VFD_ORANGE, bold=True, size_hint_y=.26)
        self._phase_label.bind(size=lambda w, s: setattr(w, 'font_size', min(dp(14), s[0] / 6, s[1] * .8)))
        cues.add_widget(self._phase_label)
        self._cue = Label(color=theme.TEXT_PRIMARY, font_size=dp(12),
                          halign='center', valign='middle', shorten=False)
        self._cue.bind(size=self._cue.setter('text_size'))
        self._cue.bind(size=self._fit_cue)
        self._instruction = ''
        cues.add_widget(self._cue)
        self.refresh_phase()
        top.add_widget(cues)
        console.add_widget(top)
        self.metro_panel = PracticeMetronome(self.app, self.tap_tempo)
        console.add_widget(self.metro_panel)
        self._body_inner.add_widget(console)

    def follow_beat(self, metro):
        position = metro.position()
        if self.metro_panel:
            self.metro_panel.update(metro, position)
        if self._metro_controls:
            for control, value in zip(self._metro_controls, (metro.bpm, metro.beats, metro.division)):
                control.sync(value)
        preview = self._preview
        if preview is None or not preview.lesson:
            return
        if metro.signature != '4/4' or metro.division != preview.lesson.division:
            position = None
        index = preview.lesson.position(*position) if position else None
        if preview.active != index:
            preview.active = index
            preview.draw()
        if self.app.focus_view:
            self.app.focus_view.update(position, index)

    def _fit_cue(self, *_):
        # Wrap by character for the narrow portrait display, keeping fret
        # numbers together. The full text is also available in the guide.
        cue = self._cue
        if not self._instruction or min(cue.size) < dp(10):
            return
        text = self._instruction.replace(' ', '')
        for size in range(13, 7, -1):
            font = CoreLabel(font_name=cue.font_name, font_size=dp(size))
            lines = ['']
            for token in re.findall(r'(?:[0-9]+[弦品拍]?|[A-Za-z]+[0-9]*|.)[，。、」]*', text):
                if lines[-1] and font.get_extents(lines[-1] + token)[0] > cue.width - 1:
                    lines.append('')
                lines[-1] += token
            if len(lines) * font.get_extents('练')[1] <= cue.height:
                break
        cue.font_size = dp(size)
        cue.text = '\n'.join(lines)

    def refresh_phase(self):
        if not self.current or not self.app.timer_session:
            return
        session = self.app.timer_session
        elapsed = self.app.store.elapsed(session) - session['item_start']
        phase, left = self.app.daily_plan.phase_at(self.current['id'], elapsed)
        self._phase_label.text = f'{phase.name} {left // 60:02d}:{left % 60:02d}' if phase else '本项到时'
        self._phase_label.color = theme.VFD_BLUE if session['active_since'] is None else theme.VFD_ORANGE
        text = phase.cue if phase else '按实际表现自检，或继续巩固。'
        if text != self._instruction:
            if phase and phase.name == '休息':
                self.app.metronome.stop()
            self._instruction = text
            self._fit_cue()

    def tap_tempo(self):
        metro = self.app.metronome
        before = metro.bpm
        metro.tap()
        if self.current and self.current['id'] in PRACTICE_TARGETS and before != metro.bpm:
            self.app.tempo_overrides[self.current['id']] = metro.bpm
            self.bpm = metro.bpm
            self.follow_beat(metro)

    def _make_card(self, exercise):
        card = BoxLayout(orientation='vertical', padding=[dp(10), dp(6)], spacing=dp(3), size_hint=(1, None))
        instrument_frame(card, theme.METAL_LIGHT)
        card.bind(minimum_height=card.setter('height'))
        tag_row = BoxLayout(size_hint_y=None, height=dp(30), spacing=dp(6))
        kind = '今日重点' if self.app.daily_plan.focus == exercise.key else exercise.name
        tag = Label(text=f'[color=51e8d4][b]{kind}[/b][/color]', markup=True,
                     font_size=dp(theme.FONT_CAPTION), halign='left', valign='middle')
        tag.text += f'\n[size=9sp][color=879395]{self.current["minutes"]} 分钟[/color][/size]'
        tag.bind(size=tag.setter('text_size'))
        tag_row.add_widget(tag)
        info = MechanicalButton(text='打开调音器' if exercise.key == 'setup' else '练习要领',
                                kind='system', glow_color=theme.VFD_CYAN,
                                color=theme.VFD_CYAN, font_size=dp(theme.FONT_LABEL),
                                size_hint=(None, None), size=(dp(74), dp(28)))
        info.bind(on_release=lambda *_: self.app.open_tuner() if exercise.key == 'setup'
                  else self.app.open_exercise(exercise))
        tag_row.add_widget(info)
        card.add_widget(tag_row)
        name = Label(text=self.app.daily_plan.lesson(exercise.key).title,
                     color=theme.TEXT_PRIMARY, bold=True, font_size=dp(14),
                     halign='left', valign='middle', size_hint_y=None, height=dp(20), shorten=True)
        name.bind(size=name.setter('text_size'))
        card.add_widget(name)
        if exercise.key == 'song':
            section = self.app.journal.assigned()
            if section:
                from .songs import SectionPractice
                key = MechanicalButton(text='练习段落  ·  '+section['name'][:12], kind='system',
                                       color=theme.VFD_CYAN, font_size=dp(13),size_hint_y=None,height=dp(34))
                key.bind(on_release=lambda *_:SectionPractice(self.app,section).open())
                card.add_widget(key)
        controls = BoxLayout(size_hint_y=None, height=dp(94 if appearance.enhanced else 50), spacing=dp(6))
        if exercise.key in PRACTICE_TARGETS:
            self.bpm = self.app.target_bpm(exercise.key)
            metro = self.app.metronome
            controls.add_widget(self._stepper(self.bpm, 'BPM', 30, 300,
                                              self.set_bpm))
            controls.add_widget(self._stepper(metro.beats, '拍/小节', 2, 7,
                                              lambda value: metro.set_signature(f'{value}/4')))
            controls.add_widget(self._stepper(metro.division, '细分', 1, 4,
                                              lambda value: self._set_division(value)))
            self._metro_controls = tuple(reversed(controls.children))
        else:
            tunings = tuple(TUNINGS)

            def select_tuning(value):
                self.app.tuning = tunings[value]

            def select_string(value):
                self.app.target_string = value

            def string_caption(value):
                return f'{7 - value} 弦 · {note_name(TUNINGS[self.app.tuning][value - 1])}' if value else '自动选弦'

            controls.add_widget(self._stepper(tunings.index(self.app.tuning), '', 0, len(tunings) - 1,
                                              select_tuning, lambda value: tunings[value]))
            controls.add_widget(self._stepper(self.app.target_string, '', 0, 6, select_string, string_caption))
        card.add_widget(controls)
        done_buttons = BoxLayout(size_hint_y=None, height=dp(32), spacing=dp(6))
        for text, color, kind in [('太吃力', theme.LED_RED, 'inset'),
                                  ('正好', theme.TEXT_PRIMARY, 'command'),
                                  ('很轻松', theme.LED_GREEN, 'inset')]:
            key = MechanicalButton(text=text, kind=kind, glow_color=color, color=color,
                                   font_size=dp(theme.FONT_CAPTION))
            key.bind(on_release=lambda _, level=text: self.complete(exercise, level))
            done_buttons.add_widget(key)
        card.add_widget(done_buttons)
        if appearance.enhanced:
            def fit(_, height):
                controls.height = max(dp(40), min(dp(94), height * .20, (height - dp(255)) / 2))
            self._body_inner.bind(height=fit)
            card.bind(parent=lambda _, parent: self._body_inner.unbind(height=fit) if parent is None else None)
            fit(self._body_inner, self._body_inner.height)
        return card

    def set_bpm(self, value):
        self.app.metronome.set_bpm(value)
        self.bpm = self.app.metronome.bpm
        self.app.tempo_overrides[self.current['id']] = self.bpm

    def _set_division(self, value):
        self.app.metronome.division = value
        self.app.metronome.restart()

    def _stepper(self, value, unit, minimum, maximum, setter, formatter=None):
        box = BoxLayout(orientation='vertical', spacing=dp(2))
        caption = formatter or (lambda number: f'{number} {unit}')
        display = Label(text=caption(value), color=theme.TEXT_PRIMARY, bold=True,
                         font_size=dp(12), size_hint_y=None, height=dp(18))
        def fit_readout(*_):
            display.font_size = min(dp(12), max(dp(8), (display.width - dp(1)) / (len(display.text) * .62 + .5)))
        display.bind(width=fit_readout, text=fit_readout)
        box.add_widget(display)

        def preview(ticks):
            display.text = caption(value + int(ticks))

        def commit(ticks):
            nonlocal value
            value = max(minimum, min(maximum, value + int(ticks)))
            setter(value)
            encoder.value = value
            encoder.ticks = 0
            encoder._draw()
            preview(0)
            if formatter:
                self.refresh()

        encoder = RotaryEncoder(preview, commit, value=value, minimum=minimum, maximum=maximum)
        def sync(current):
            nonlocal value
            if current != value:
                value = encoder.value = current
                preview(0)
                encoder._draw()

        box.sync = sync
        box.add_widget(encoder)
        return box

    def complete(self, exercise, level):
        if not self.current or self.current['id'] != exercise.key:
            return
        if exercise.key in PRACTICE_TARGETS:
            self.app.finish_practice(exercise, level, self.bpm)
        else:
            self.app.toggle_item(exercise.key)
