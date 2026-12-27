from kivy.animation import Animation
from kivy.app import App
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.widget import Widget
from kivy.graphics import Color, Rectangle, Line, RoundedRectangle
from kivy.properties import NumericProperty
from kivy.metrics import dp
from instrument_ui import theme
from .appearance import state as appearance
from .output_modes import DEFAULT_MODE, MODES


class CoachKey(Button):
    """Inline page help in the timer module and in dialog title bars."""

    def __init__(self, **kwargs):
        super().__init__(text='AI', font_size=dp(11), bold=True, color=theme.VFD_CYAN,
                         size_hint_x=None, width=dp(36), padding=(dp(13), 0, 0, 0),
                         background_color=(0, 0, 0, 0), **kwargs)
        self.bind(on_release=lambda *_: App.get_running_app().page_coach.toggle(),
                  pos=self._draw, size=self._draw, state=self._draw)

    def _draw(self, *_):
        self.canvas.before.clear()
        y = self.y + self.height / 2
        h = min(dp(22), self.height - dp(2))
        with self.canvas.before:
            Color(*theme.VFD_CYAN[:3], .32 if self.state == 'down' else .13)
            RoundedRectangle(pos=(self.x, y-h/2), size=(self.width, h), radius=[dp(3)])
            Color(*theme.VFD_CYAN)
            for i, v in enumerate((1.5, 3.5, 2.5, 1)):
                x = self.x + dp(5 + 2.6*i)
                Line(points=(x, y-dp(v), x, y+dp(v)), width=dp(.7))


class OutputControl(BoxLayout):
    def __init__(self, view, **kwargs):
        super().__init__(spacing=dp(3), **kwargs)
        self.caption = Label(font_size=dp(10), size_hint_x=None, width=dp(23))
        self.slider = OutputModeSlider(self.caption)
        self.slider.set_mode(view.output_mode)
        self.slider.on_change = view.set_output_mode
        view.bind(output_mode=self._sync)
        self.add_widget(self.slider)
        self.add_widget(self.caption)

    def _sync(self, _, mode):
        self.slider.set_mode(mode)


class OutputModeSlider(Widget):
    level = NumericProperty(DEFAULT_MODE)
    COLORS = (theme.VFD_BLUE, theme.LED_GREEN, theme.VFD_ORANGE, (.78, .55, 1, 1))

    def __init__(self, status_label, **kwargs):
        super().__init__(**kwargs)
        self.mode = DEFAULT_MODE
        self.on_change = None
        self.status_label = status_label
        with self.canvas:
            Color(*theme.DISPLAY_GLASS)
            self._bg = Rectangle(pos=self.pos, size=self.size)
            Color(*theme.METAL_DARK)
            self._edge = Line(rectangle=(*self.pos, *self.size), width=dp(0.8))
            self._segments = []
            for _ in MODES:
                self._segments.append((Color(*theme.METAL_DARK), Rectangle()))
        self.bind(pos=self._draw, size=self._draw, level=self._draw)
        self.set_mode(DEFAULT_MODE)

    def set_mode(self, mode):
        changed = mode != self.mode
        self.mode = mode
        self.status_label.text = MODES[mode][0]
        self.status_label.color = self.COLORS[mode]
        if changed:
            Animation.cancel_all(self, 'level')
            if self.parent and appearance.enhanced:
                Animation(level=mode, duration=.16, t='out_cubic').start(self)
            else:
                self.level = mode
        self._draw()

    def _select_at(self, x):
        mode = int((x - self.x) * len(MODES) / max(1, self.width))
        mode = min(len(MODES) - 1, max(0, mode))
        if mode != self.mode:
            self.set_mode(mode)
            if self.on_change:
                self.on_change(mode)

    def on_touch_down(self, touch):
        if not touch.is_mouse_scrolling and self.collide_point(*touch.pos):
            touch.grab(self)
            self._select_at(touch.x)
            return True
        return super().on_touch_down(touch)

    def on_touch_move(self, touch):
        if touch.grab_current is self:
            self._select_at(touch.x)
            return True
        return super().on_touch_move(touch)

    def on_touch_up(self, touch):
        if touch.grab_current is self:
            touch.ungrab(self)
            self._select_at(touch.x)
            return True
        return super().on_touch_up(touch)

    def _draw(self, *_):
        height = min(self.height, dp(15))
        self._bg.pos = self.x, self.y + (self.height-height)/2
        self._bg.size = self.width, height
        self._edge.rectangle = (*self._bg.pos, *self._bg.size)
        gap = dp(2)
        segment_w = max(0, (self.width - gap * (len(MODES) - 1) - dp(6)) / len(MODES))
        segment_h = max(dp(2), height - dp(6))
        x = self.x + dp(3)
        y = self._bg.pos[1] + dp(3)
        for index, (color, rect) in enumerate(self._segments):
            fraction = max(0, min(1, self.level + 1 - index))
            color.rgba = [a + (b-a)*fraction for a, b in zip(theme.METAL_DARK, self.COLORS[self.mode])]
            rect.pos = (x, y)
            rect.size = (segment_w, segment_h)
            x += segment_w + gap
