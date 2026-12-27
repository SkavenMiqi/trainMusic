"""Always available metronome for the current exercise."""
from kivy.graphics import Color, RoundedRectangle, Line
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.widget import Widget
from kivy.uix.label import Label

from . import theme, fx
from .controls import MechanicalButton


def instrument_frame(widget, accent):
    metal = fx.gradient_texture((.27, .32, .35, 1), (.11, .14, .16, 1))
    face = fx.gradient_texture(tuple(.062 + c*.055 for c in accent[:3]) + (1,), (.034, .047, .056, 1))

    def draw(*_):
        canvas = widget.canvas.before
        canvas.clear()
        x, y, w, h = *widget.pos, *widget.size
        if min(w, h) < dp(12):
            return
        with canvas:
            for inset, texture in ((0, metal), (1, None), (2, face)):
                d = dp(inset)
                Color(*((1, 1, 1, 1) if texture else (.005, .012, .015, 1)))
                RoundedRectangle(pos=(x+d, y+d), size=(w-2*d, h-2*d),
                                 radius=[dp(6-inset)], texture=texture)

    widget.bind(pos=draw, size=draw)
    draw()


class BeatLights(Widget):
    """One lamp per beat with smaller ticks for its subdivisions."""

    def __init__(self):
        super().__init__()
        self.pattern = None
        self.bind(pos=self.draw, size=self.draw)

    def update(self, metro, position):
        value = (tuple(metro.accents), metro.division, position[1:] if position else None)
        if value != self.pattern:
            self.pattern = value
            self.draw()

    def draw(self, *_):
        self.canvas.clear()
        if not self.pattern or min(self.size) < dp(4):
            return
        accents, division, cursor = self.pattern
        gap = dp(4)
        w = (self.width + gap) / len(accents)
        h = min(self.height*.64, dp(14))
        y = self.y + (self.height-h)/2
        with self.canvas:
            for i, accent in enumerate(accents):
                x = self.x + i*w
                color = (theme.VFD_CYAN, theme.VFD_ORANGE, theme.METAL_LIGHT)[accent]
                active = cursor and cursor[0] == i
                Color(*color[:3], .88 if active else .18 if accent != 2 else .05)
                RoundedRectangle(pos=(x,y), size=(w-gap, h), radius=[dp(2)])
                Color(*color[:3], .85 if active or accent == 1 else .35)
                Line(rounded_rectangle=(x, y, w-gap, h, dp(2)), width=dp(.6))
                if division > 1 and h > dp(6):
                    step = (w-gap)/division
                    for part in range(division):
                        Color(*theme.CHASSIS[:3], .85 if active and cursor[1] == part else .25)
                        RoundedRectangle(pos=(x+step*(part+.16), y+h*.32),
                                         size=(step*.68, h*.36), radius=[dp(1)])


class PracticeMetronome(BoxLayout):
    def __init__(self, app, tap):
        super().__init__(orientation='vertical', padding=(dp(9), dp(6)), spacing=dp(2))
        self.app = app
        instrument_frame(self, theme.VFD_CYAN)
        header = BoxLayout()
        self.name = Label(text='节拍器', color=theme.VFD_CYAN, bold=True, halign='left', valign='middle')
        self.tempo = Label(color=theme.TEXT_PRIMARY, halign='right', valign='middle', size_hint_x=1.7)
        for item in (self.name, self.tempo):
            item.bind(size=item.setter('text_size'))
            header.add_widget(item)
        self.add_widget(header)
        self.beats = BeatLights()
        self.beats.size_hint_y = .75
        self.add_widget(self.beats)
        self.keys = BoxLayout(size_hint_y=None, spacing=dp(5))
        self.play = MechanicalButton(kind='system', glow_color=theme.VFD_CYAN, color=theme.VFD_CYAN,
                                     size_hint_x=1.25, bold=True)
        self.play.bind(on_release=lambda *_: app.toggle_metronome())
        self.keys.add_widget(self.play)
        for caption, action in [('TAP', tap), ('设置', app.open_practice_tools)]:
            key = MechanicalButton(text=caption, color=theme.TEXT_PRIMARY, glow_color=theme.VFD_BLUE)
            key.bind(on_release=lambda _, action=action: action())
            self.keys.add_widget(key)
        self.add_widget(self.keys)
        self.bind(size=self._fit)
        self._fit()
        self.update(app.metronome, app.metronome.position())

    def _fit(self, *_):
        self.keys.height = min(dp(44), self.height*.39)
        size = max(dp(10), min(dp(15), self.width/15, self.height*.155))
        self.name.font_size = self.tempo.font_size = size
        for key in self.keys.children:
            key.font_size = size

    def update(self, metro, position):
        self.beats.update(metro, position)
        self.name.text = ('跟拍暂停' if metro.paused else
                          '无音频' if metro.running and metro.audio_error else
                          '预备拍' if position and not position[0] else '节拍器')
        self.tempo.text = f'{metro.bpm} BPM  ·  {metro.signature}'
        self.play.text = '暂停' if metro.running else '继续' if metro.paused else '播放'
        self.play.latched = metro.running
        self.play.color = theme.VFD_ORANGE if metro.running else theme.VFD_CYAN
