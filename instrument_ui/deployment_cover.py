"""Sliding glass interlock for the three home deployment controls."""

from kivy.animation import Animation
from kivy.graphics import Color, Line, Quad, Rectangle, RoundedRectangle
from kivy.metrics import dp
from kivy.properties import NumericProperty
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.label import Label
from kivy.uix.stencilview import StencilView
from kivy.uix.widget import Widget

from . import theme
from . import fx
from . import sounds


def glass_motion(progress):
    """Retract the latch first, then glide the pane into its channel."""
    latch = min(1, progress / .24)
    slide = max(0, (progress - .16) / .84)
    return 1 - latch*latch*(3-2*latch), slide*slide*(3-2*slide)


class DeploymentCover(FloatLayout):
    _lift = NumericProperty(0)
    _travel = NumericProperty(0)

    def __init__(self, controls, *, locked=False, **kwargs):
        self._touch = None
        self._locked = locked
        self._opening = False
        super().__init__(**kwargs)
        self._lift = 0 if locked else 1
        controls.pos_hint = {'x': 0, 'y': 0}
        self.add_widget(controls)
        clip = StencilView(pos_hint={'x': 0, 'y': 0})
        self.add_widget(clip)
        self._lid = Widget()
        clip.add_widget(self._lid)
        self._hint = Label(size_hint=(None, None), font_size=dp(11))
        self.add_widget(self._hint)
        self._glass = fx.gradient_texture((.18, .27, .32, .42), (.035, .075, .105, .60))
        self._metal = fx.gradient_texture((.31, .38, .42, 1), (.07, .09, .11, 1))
        self._lit_segment = fx.gradient_texture((.29, .96, .84, 1), (.025, .49, .41, 1))
        self.bind(pos=self._draw, size=self._draw, _lift=self._draw, _travel=self._draw)
        self._draw()

    @property
    def locked(self):
        return self._locked

    def lock(self):
        if self._touch is not None:
            self._touch.ungrab(self)
            self._touch = None
        Animation.cancel_all(self, '_travel', '_lift')
        self._locked = True
        self._opening = False
        self._travel = 0
        Animation(_lift=0, duration=.44).start(self)

    def reset(self):
        if self._touch is not None:
            self._touch.ungrab(self)
            self._touch = None
        Animation.cancel_all(self, '_travel', '_lift')
        self._locked = self._opening = False
        self._travel = 0
        self._lift = 1

    def _rail(self):
        return self.center_x, self.y + dp(14), self.top - dp(44)

    def on_touch_down(self, touch):
        if not self._locked or not self.collide_point(*touch.pos):
            return super().on_touch_down(touch)
        rail_x, bottom, _ = self._rail()
        if (self._touch is None and not self._opening and self._lift == 0
                and self.width >= dp(40) and self.height >= dp(70)
                and not touch.is_mouse_scrolling
                and abs(touch.x - rail_x) <= dp(18) and abs(touch.y - bottom) <= dp(16)):
            Animation.cancel_all(self, '_travel')
            self._travel = 0
            self._touch = touch
            self._start_y = touch.y
            touch.grab(self)
        return True

    def on_touch_move(self, touch):
        if touch is self._touch:
            rail_x, _, top = self._rail()
            target = top - dp(8)
            progress = (touch.y - self._start_y) / max(dp(1), target - self._start_y)
            limit = 1 if abs(touch.x - rail_x) <= dp(22) else .96
            travel = max(0, min(limit, progress))
            # Sound every second LED segment, rather than every pointer event.
            if int(travel * 12) != int(self._travel * 12):
                sounds.play_rotary_tick()
            self._travel = travel
            return True
        return super().on_touch_move(touch)

    def on_touch_up(self, touch):
        if touch is self._touch:
            self.on_touch_move(touch)
            touch.ungrab(self)
            self._touch = None
            if self._travel == 1:
                self._opening = True
                sounds.play_cover_open()
                opening = Animation(_lift=1, duration=.58)
                opening.bind(on_complete=self._finish_opening)
                opening.start(self)
            else:
                Animation(_travel=0, duration=.22, t='out_cubic').start(self)
            return True
        return super().on_touch_up(touch)

    def _finish_opening(self, *_):
        self._locked = False
        self._opening = False
        self._travel = 0

    def _draw(self, *_):
        self._lid.canvas.clear()
        rail_x, bottom, top = self._rail()
        alpha, slide = glass_motion(self._lift)
        ready = self._travel == 1
        accent = theme.VFD_CYAN if ready else theme.VFD_ORANGE
        self._hint.text = '松手开盖' if ready else '上滑解锁'
        self._hint.color = accent
        self._hint.opacity = alpha
        self._hint.pos = (self.x + dp(3), self.top - dp(36))
        self._hint.size = (max(0, self.width - dp(6)), dp(14))
        if self.width < dp(40) or self.height < dp(70):
            return

        x, y = self.x + dp(1), self.y + dp(1)
        width, height = self.width - dp(2), self.height - dp(2)
        edge = y + height * slide
        with self._lid.canvas:
            if slide < 1:
                Color(1, 1, 1, 1)
                RoundedRectangle(pos=(x, edge), size=(width, height), radius=[dp(6)], texture=self._glass)
                Color(.57, .75, .82, .44)
                Line(rounded_rectangle=(x, edge, width, height, dp(6)), width=dp(.65))
                Color(.66, .87, .94, .055)
                band = edge + height * (.68 - .24*slide)
                Quad(points=(x, band, x+width, band+width*.55, x+width, band+width*.88, x, band+width*.33))
                if alpha:
                    self._draw_rail(rail_x, bottom, top, alpha=alpha, accent=accent)
            lip_y = min(self.top-dp(2), edge)
            Color(.19, .28, .32, 1)
            RoundedRectangle(pos=(x + dp(3), lip_y), size=(width - dp(6), dp(2)), radius=[dp(1)])
            Color(.67, .83, .89, .83)
            Line(points=(x + dp(6), lip_y + dp(1.5), x + width - dp(6), lip_y + dp(1.5)),
                 width=dp(.65), cap='none')


    def _draw_rail(self, x, bottom, top, alpha, accent):
        length = top - bottom
        handle_y = bottom + length * self._travel
        Color(.013, .027, .032, .96 * alpha)
        RoundedRectangle(pos=(x - dp(7), bottom - dp(5)), size=(dp(14), length + dp(10)), radius=[dp(3)])
        Color(.32, .43, .46, .78 * alpha)
        Line(rounded_rectangle=(x - dp(7), bottom - dp(5), dp(14), length + dp(10), dp(3)), width=dp(.65))

        # The slider track doubles as a vertical segmented VFD progress bar.
        segment_bottom = bottom + dp(9)
        segment_length = max(dp(4), length - dp(18))
        count = max(2, min(24, int(segment_length / dp(7))))
        pitch = segment_length / count
        gap = min(dp(2), pitch * .25)
        bar_x = round(x - dp(4.5))
        for index in range(count):
            low = round(segment_bottom + index * pitch + gap / 2)
            high = round(segment_bottom + (index + 1) * pitch - gap / 2)
            segment_height = max(1, high - low)
            Color(.045, .27, .235, .86 * alpha)
            Rectangle(pos=(bar_x, low), size=(dp(9), segment_height))
            fill = min(1, self._travel * count - index)
            if fill > 0:
                Color(1, 1, 1, alpha)
                Rectangle(pos=(bar_x, low), size=(dp(9), segment_height * fill), texture=self._lit_segment)

        Color(1, 1, 1, alpha)
        RoundedRectangle(pos=(x - dp(11), handle_y - dp(9)), size=(dp(22), dp(18)),
                         radius=[dp(4)], texture=self._metal)
        Color(*accent[:3], alpha)
        Line(rounded_rectangle=(x - dp(11), handle_y - dp(9), dp(22), dp(18), dp(4)), width=dp(.8))
        for dy in (-dp(2), dp(3)):
            y = handle_y + dy
            Line(points=(x - dp(4), y - dp(2), x, y + dp(2), x + dp(4), y - dp(2)), width=dp(.9), cap='none')
