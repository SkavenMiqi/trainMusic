"""Stepped practice-duration control and reusable exercise allocation display."""

from kivy.graphics import Color, Line, Rectangle, RoundedRectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.slider import Slider
from kivy.uix.spinner import Spinner

from curriculum import EXERCISES
from daily_plan import DURATIONS, minutes_for
from . import theme
from .controls import SmokedDisplay


def _label(size, color, align='left', **kwargs):
    label = Label(font_size=dp(size), color=color, halign=align, valign='middle',
                  shorten=True, shorten_from='right', **kwargs)
    label.bind(size=label.setter('text_size'))
    return label


class DurationSlider(Slider):
    """Keep the entire scale, including the numbers, on one touch surface."""

    def __init__(self, mode):
        super().__init__(min=DURATIONS[0], max=DURATIONS[-1], step=DURATIONS[1] - DURATIONS[0],
                         value=minutes_for(mode), padding=dp(12), size_hint_y=None, height=dp(43),
                         cursor_size=(0, 0), background_width=0, border_horizontal=(0, 0, 0, 0))
        self._ticks = []
        for minutes in DURATIONS:
            tick = Label(text=str(minutes), font_size=dp(10), size_hint=(None, None),
                         size=(dp(22), dp(15)))
            self.add_widget(tick)
            self._ticks.append(tick)
        self.bind(pos=self._draw, size=self._draw, value=self._draw)
        self._draw()

    def _draw(self, *_):
        self.canvas.after.clear()
        if self.width <= 2 * self.padding:
            return
        left = self.x + self.padding
        length = self.width - 2 * self.padding
        y = self.top - dp(14)
        knob = left + self.value_normalized * length
        with self.canvas.after:
            Color(*theme.METAL_DARK)
            Rectangle(pos=(left, y - dp(2)), size=(length, dp(4)))
            Color(*theme.VFD_CYAN)
            Rectangle(pos=(left, y - dp(1)), size=(knob - left, dp(2)))
            for index, tick in enumerate(self._ticks):
                x = left + length * index / (len(DURATIONS) - 1)
                tick.center = x, self.y + dp(8)
                tick.color = theme.VFD_ORANGE if DURATIONS[index] == self.value else theme.TEXT_SECONDARY
                Color(*(theme.VFD_CYAN if DURATIONS[index] <= self.value else theme.METAL))
                Rectangle(pos=(x - dp(1), y - dp(4)), size=(dp(2), dp(8)))
            Color(*theme.PANEL_RAISED)
            RoundedRectangle(pos=(knob - dp(8), y - dp(10)), size=(dp(16), dp(20)), radius=[dp(3)])
            Color(*theme.VFD_ORANGE)
            Line(rounded_rectangle=(knob - dp(8), y - dp(10), dp(16), dp(20), dp(3)), width=dp(1))
            Rectangle(pos=(knob - dp(1), y - dp(6)), size=(dp(2), dp(12)))


class _AllocationRow(BoxLayout):
    def __init__(self, index, move):
        super().__init__(padding=(dp(5), dp(2)), spacing=dp(4))
        self.number = _label(11, theme.TEXT_MUTED, text=f'{index + 1:02d}',
                             size_hint_x=None, width=dp(17))
        self.add_widget(self.number)
        self.name = _label(12, theme.TEXT_PRIMARY)
        self.lesson = _label(11, theme.TEXT_SECONDARY)
        self.captions = BoxLayout()
        self.captions.add_widget(self.name)
        self.captions.add_widget(self.lesson)
        self.add_widget(self.captions)
        self.minutes = _label(12, theme.VFD_CYAN, 'right', size_hint_x=None, width=dp(35), bold=True)
        self.add_widget(self.minutes)
        self.arrows = []
        self.index = index
        if move:
            for icon, direction in [('↑', -1), ('↓', 1)]:
                key = Button(text=f'[font=Symbols]{icon}[/font]', markup=True, size_hint_x=None,
                             font_size=dp(17), width=dp(34), background_normal='',
                             background_color=theme.PANEL_RAISED,
                             disabled=not 0 <= index + direction < len(EXERCISES))
                key.bind(on_release=lambda _, delta=direction: move(index, delta))
                self.add_widget(key)
                self.arrows.append((key, direction))
        with self.canvas.before:
            Color(*theme.DISPLAY_GLASS)
            self._base = Rectangle()
            self._ink = Color(*theme.VFD_CYAN)
            self._level = Rectangle()
        self._ratio = 0
        self._lesson = ''
        self.bind(size=self._layout, pos=self._draw)

    def update(self, exercise, plan):
        for arrow, direction in self.arrows:
            arrow.disabled = not 0 <= self.index + direction < len(plan.minutes)
        key = exercise.key
        self.name.text = exercise.name
        self._lesson = plan.lesson(key).title
        self.minutes.text = f'{plan.minutes[key]} 分'
        self._ratio = plan.minutes[key] / plan.total
        focus = plan.focus == key
        self.number.color = theme.VFD_ORANGE if focus else theme.TEXT_MUTED
        self.name.color = theme.VFD_ORANGE if focus else theme.TEXT_PRIMARY
        self._ink.rgba = self.minutes.color = theme.VFD_ORANGE if focus else theme.VFD_CYAN
        self._layout()

    def _layout(self, *_):
        # The desktop home panel is short and wide. Portrait has room for two lines.
        stacked = self.height >= dp(37)
        show_lesson = stacked or self.width >= dp(305)
        self.captions.orientation = 'vertical' if stacked else 'horizontal'
        self.captions.spacing = dp(4) if stacked else 0
        self.name.valign = 'bottom' if stacked else 'middle'
        self.name.font_size = dp(13 if self.height >= dp(50) else 12)
        self.lesson.valign = 'top' if stacked else 'middle'
        self.lesson.size_hint_x = 1 if show_lesson else None
        if not show_lesson:
            self.lesson.width = 0
        self.lesson.text = self._lesson if show_lesson else ''
        self._draw()

    def _draw(self, *_):
        self._base.pos, self._base.size = self.pos, self.size
        self._level.pos = self.pos
        self._level.size = self.width * self._ratio, dp(1.5)


class _RowScroll(ScrollView):
    def update_from_scroll(self, *args):
        super().update_from_scroll(*args)
        # Fractional scroll translations blur these small labels on high-DPI displays.
        self.g_translate.xy = round(self.g_translate.x), round(self.g_translate.y)


FOCUS_CHOICES = {'自动重点': '', '重点 · 拨弦': 'picking', '重点 · 节奏': 'rhythm',
                 '重点 · 和弦': 'chords', '重点 · 指板': 'fretboard', '重点 · 曲目': 'song'}


class DurationPanel(BoxLayout):
    """Duration, optional focus override and a read-only preview until confirmed."""

    def __init__(self, mode, *, move=None, compact=False, options=None):
        super().__init__(orientation='vertical', spacing=dp(5))
        display = SmokedDisplay(orientation='vertical', size_hint_y=None, height=dp(96),
                                padding=(dp(5), dp(3)))
        header = BoxLayout(size_hint_y=None, height=dp(26))
        self.readout = _label(16, theme.VFD_CYAN, size_hint_x=None, width=dp(69), bold=True)
        self.stage = _label(11, theme.TEXT_SECONDARY, 'right')
        header.add_widget(self.readout)
        header.add_widget(self.stage)
        display.add_widget(header)
        self.slider = DurationSlider(mode)
        display.add_widget(self.slider)
        self.focus = _label(11, theme.VFD_ORANGE)
        display.add_widget(self.focus)
        self.add_widget(display)
        self.short = False
        self.focus_choice = ''
        self.options = options
        if options:
            controls = BoxLayout(spacing=dp(4), size_hint_y=None, height=dp(32))
            self.quick = Button(text='三项速练', background_normal='', font_size=dp(12))
            self.quick.bind(on_release=lambda *_: self.choose(not self.short, self.focus_choice))
            self.picker = Spinner(text='自动重点', values=tuple(FOCUS_CHOICES), font_size=dp(12),
                                  background_normal='', background_color=theme.PANEL_RAISED,
                                  color=theme.VFD_CYAN)
            self.picker.bind(text=self._choose_focus)
            controls.add_widget(self.quick)
            controls.add_widget(self.picker)
            self.add_widget(controls)
            self.choose(False, '', notify=False)

        scroll = _RowScroll(do_scroll_x=False, always_overscroll=False)
        self.row_box = BoxLayout(orientation='vertical', spacing=dp(3))
        self.minimum_row = dp(18 if compact else 49)
        self.rows = [_AllocationRow(index, move) for index in range(len(EXERCISES))]
        scroll.add_widget(self.row_box)
        self.add_widget(scroll)

    def _choose_focus(self, _, text):
        if FOCUS_CHOICES[text] != self.focus_choice:
            self.choose(self.short, FOCUS_CHOICES[text])

    def choose(self, short, focus_choice, *, notify=True):
        self.short = short
        self.focus_choice = '' if short and focus_choice == 'song' else focus_choice
        self.quick.text = '恢复六项' if short else '三项速练'
        self.quick.background_color = theme.VFD_ORANGE if short else theme.PANEL_RAISED
        self.quick.color = theme.CHASSIS if short else theme.VFD_ORANGE
        self.picker.values = [k for k, v in FOCUS_CHOICES.items() if not short or v != 'song']
        self.picker.text = next(k for k, v in FOCUS_CHOICES.items() if v == self.focus_choice)
        if short and self.slider.value != 15:
            self.slider.value = 15
        elif notify:
            self.options()

    def plan_options(self):
        if self.short and self.slider.value != 15:
            self.choose(False, self.focus_choice, notify=False)
        return dict(short=self.short, focus_choice=self.focus_choice)

    def update(self, plan, sequence):
        self.readout.text = f'{plan.total} 分钟'
        self.stage.text = f'第{plan.stage}阶段' + (f' · 含休息{plan.rest}分' if plan.rest else '')
        reason = plan.reason or ('自检待巩固' if plan.weak else '每日轮换')
        target = plan.lesson(plan.focus).title
        self.focus.text = f'{reason}  /  {target}'
        if len(self.row_box.children) != len(sequence):
            self.row_box.clear_widgets()
            for row in self.rows[:len(sequence)]:
                self.row_box.add_widget(row)
            self.row_box.size_hint_min_y = (self.minimum_row + self.row_box.spacing) * len(sequence) - self.row_box.spacing
        for row, exercise in zip(self.rows, sequence):
            row.update(exercise, plan)
