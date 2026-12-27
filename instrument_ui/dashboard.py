from kivy.graphics import Color, Rectangle
from kivy.metrics import dp
from kivy.uix.widget import Widget

from . import theme


class SegmentMeter(Widget):
    def __init__(self, count, **kwargs):
        super().__init__(**kwargs)
        self.count = count
        self.lit = 0
        self.marker = None
        self.accent = theme.VFD_CYAN
        self.bind(pos=self.draw, size=self.draw)

    def show(self, lit, accent=theme.VFD_CYAN):
        self.lit, self.accent = lit, accent
        self.marker = None
        self.draw()

    def show_marker(self, index, accent=theme.VFD_CYAN):
        self.marker, self.accent = index, accent
        self.draw()

    def draw(self, *_):
        self.canvas.clear()
        gap = dp(2)
        width = max(0, (self.width - (self.count - 1) * gap) / self.count)
        with self.canvas:
            for index in range(self.count):
                active = index == self.marker if self.marker is not None else index < self.lit
                Color(*(self.accent if active else theme.METAL_DARK))
                Rectangle(pos=(self.x + index * (width + gap), self.y), size=(width, self.height))
