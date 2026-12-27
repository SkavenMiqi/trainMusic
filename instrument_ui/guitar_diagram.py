from functools import lru_cache
from math import ceil

from kivy.core.text import Label as CanvasLabel
from kivy.graphics import Color, Ellipse, Line, Rectangle
from kivy.metrics import dp
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.widget import Widget

from guitar_guides import CHORDS, GUIDES, PENTATONIC
from . import theme


# Low E to high e, then back without repeating either end of the run.
_UP = tuple((string, fret, note) for string in range(6, 0, -1)
            for fret, note in PENTATONIC[string - 1])
SCALE_PATH = _UP + _UP[-2:0:-1]

# String number for each step. Use the same tab orientation for all single notes.
TAB_STRINGS = {
    'song': (6,) * 8, 'drill-18': (6,) * 8, 'drill-14': (3,) * 4, 'drill-15': (3,) * 4,
    'drill-22': (3, 2, 1, 1), 'drill-27': (4, 4, 3, 3), 'drill-29': (6, 4, 1, 4),
    'drill-30': (6, 6, 5, 5),
}


@lru_cache(maxsize=128)
def _lettering(text, size):
    label = CanvasLabel(text=text, font_size=size, bold=True)
    label.refresh()
    return label.texture


class GuitarDiagram(Widget):
    def __init__(self, key, *, chord='Em', position=None, compact=False, lesson=None, expanded=False, **kwargs):
        super().__init__(**kwargs)
        self.key, self.chord, self.compact = key, chord, compact
        self.position = position
        self.heard = None
        self.lesson = lesson
        self.expanded = expanded
        self.selection = None
        self.active = None  # Only set by the guide player. Archive tiles stay static.
        self.bind(pos=self.draw, size=self.draw)
        self.draw()

    def text(self, text, x, y, color=theme.TEXT_PRIMARY, size=15, *, background=False):
        texture = _lettering(text, max(7, round(size * self.scale, 1)))
        w, h = texture.size
        if background:
            Color(*theme.DISPLAY_GLASS)
            Rectangle(pos=(x - w / 2 - 2, y - h / 2), size=(w + 4, h))
        Color(*color)
        Rectangle(texture=texture, pos=(x - w / 2, y - h / 2), size=(w, h))

    def line(self, points, color=theme.METAL, width=1):
        Color(*color)
        Line(points=points, width=dp(width))

    def dot(self, text, x, y, color, radius=10):
        radius *= self.scale
        Color(*color)
        Ellipse(pos=(x - radius, y - radius), size=(2 * radius, 2 * radius))
        if text:
            self.text(text, x, y, theme.CHASSIS, 12 if len(text) < 3 else 9)

    def draw(self, *_):
        self.canvas.clear()
        if min(self.size) < 4:
            return
        self.scale = min(self.width / 280, self.height / 160, dp(1.45))
        if self.lesson:
            self._columns = min(4 if self.compact else 8, len(self.lesson.columns))
            limit = dp(3.5 if self.expanded else 1.5)
            self.scale = min(self.width / (36 + self._columns * 29), self.height / 160, limit)
        elif self.key not in ('chords', 'fretboard', 'song'):
            count = len(GUIDES[self.key].strings)
            self._columns = count
            if self.compact and self.width < dp(220) and count > 4:
                self._columns = 4 if count % 4 == 0 else 3
            if self.compact:
                rows = ceil(count / self._columns)
                design_width = min(42, 216 / self._columns) * self._columns + 20
                self.scale = min(self.width / design_width, self.height / (rows * 70), dp(1.45))
        with self.canvas:
            Color(*theme.DISPLAY_GLASS)
            Rectangle(pos=self.pos, size=self.size)
            Color(*theme.VFD_CYAN_DIM)
            Line(rectangle=(*self.pos, *self.size), width=.75)
            if self.lesson:
                self.draw_lesson()
            elif self.active is not None and self.key in ('setup', 'drill-0', 'drill-1'):
                self.draw_tuning()
            elif self.active is not None and self.key in ('picking', 'drill-2', 'drill-3'):
                self.draw_picking()
            elif self.active is not None and self.key == 'drill-16':
                self.draw_bend()
            elif self.active is not None and self.key == 'drill-25':
                self.draw_pick_direction()
            elif self.key == 'chords':
                self.draw_chord()
            elif self.key == 'fretboard':
                self.draw_scale()
            elif self.key == 'song' or (self.active is not None and self.key in TAB_STRINGS):
                self.draw_tab()
            else:
                self.draw_sequence()

    def draw_lesson(self):
        s = self.scale
        count = self._columns
        start = (self.active or 0) // count * count
        gap, row = 29 * s, 18 * s
        if self.expanded:
            gap = (self.width - 36 * s) / count
            row = min(self.height / 9, 31 * s)
        left, top = self.center_x - (count / 2) * gap + 6 * s, self.center_y + 2.5 * row
        if self.selection:
            first, last = self.selection
            lo = max(0, (first - 1) * self.lesson.division - start)
            hi = min(count, last * self.lesson.division - start)
            if lo < hi:
                Color(*theme.VFD_CYAN[:3], .12)
                Rectangle(pos=(left + lo * gap, top - 6.8 * row), size=((hi-lo) * gap, 8.6 * row))
                self.line((left+lo*gap, top-.1*row, left+hi*gap, top-.1*row), theme.VFD_CYAN, 1.1)
        if self.active is not None:
            Color(*theme.VFD_ORANGE_DIM)
            Rectangle(pos=(left + (self.active - start) * gap, top - 6.8 * row), size=(gap, 8.6 * row))
        for i in range(6):
            y = top - i * row
            self.text(str(i + 1), left - 11*s, y, theme.TEXT_SECONDARY, 12)
            self.line((left, y, left + count * gap, y), width=.55 + .1*i)
        for offset, col in enumerate(self.lesson.columns[start:start + count]):
            i = start + offset
            beat, sub = divmod(i, self.lesson.division)
            accent = theme.VFD_ORANGE if i == self.active else theme.VFD_CYAN
            x = left + (offset + .5) * gap
            if offset and not sub and beat % 4 == 0:
                self.line((x-gap/2, top, x-gap/2, top-5*row), theme.VFD_BLUE)
            ink = accent if self.expanded and i == self.active else theme.TEXT_PRIMARY
            labels = getattr(self.lesson, 'beat_labels', None)
            beat_text = labels[i] if labels else ('+' if sub else str(beat % 4 + 1))
            self.text(beat_text, x, top + 1.15*row, ink, 12)
            for string, fret in col.notes:
                self.text(str(fret), x, top - (string - 1)*row, accent, 14, background=True)
            if col.mark:
                self.text(col.mark, x, top - 6.1*row, accent, 12)

    def draw_tuning(self):
        s = self.scale
        for i, note in enumerate(GUIDES[self.key].strings):
            y = self.center_y + (i - 2.5) * 23 * s
            accent = theme.VFD_ORANGE if i == self.active else theme.VFD_CYAN
            self.text(str(6 - i), self.center_x - 115 * s, y, accent, 13)
            self.line((self.center_x - 97 * s, y, self.center_x + 81 * s, y),
                      accent if i == self.active else theme.METAL, .65 + (5 - i) * .2)
            self.text(note, self.center_x + 108 * s, y, accent, 14)
            if i == self.active:
                self.dot('', self.center_x, y, accent)

    def draw_picking(self):
        s = self.scale
        left, y = self.center_x - 104 * s, self.center_y + 10 * s
        for i in range(5):
            x = left + i * 52 * s
            self.line((x, y - 14 * s, x, y + 14 * s), width=2 if i == 0 else 1)
        self.line((left, y, left + 208 * s, y), theme.TEXT_SECONDARY, 1.2)
        for i, value in enumerate(GUIDES[self.key].strings):
            x = left + (int(value) - .5) * 52 * s
            accent = theme.VFD_ORANGE if i == self.active else theme.VFD_CYAN
            self.text(value, x, y + 32 * s, accent, 14)
            self.dot(value, x, y, accent)
            x = left + (i + .5) * 52 * s
            direction = -1 if i % 2 == 0 else 1
            tip = y + (-34 + direction * 9) * s
            base = tip - direction * 6 * s
            self.line((x, tip - direction * 18 * s, x, tip), accent, 1.2)
            self.line((x - 5 * s, base, x, tip, x + 5 * s, base), accent, 1.2)
            self.text(f'{value} {"D" if direction < 0 else "U"}', x, y - 60 * s, accent, 12)

    def draw_bend(self):
        # Third string, viewed as in tablature. The fretting hand stays on fret 7.
        s = self.scale
        left, y = self.center_x - 108 * s, self.center_y
        for i in range(5):
            x = left + 54 * i * s
            self.line((x, y - 45 * s, x, y + 28 * s))
            if i < 4:
                self.text(str(6 + i), x + 27 * s, y + 43 * s, theme.TEXT_SECONDARY, 12)
        x = left + (189 if self.active == 1 else 81) * s
        tip = y - 28 * s if self.active == 3 else y
        self.line((left, y, x, tip, left + 216 * s, y), theme.VFD_CYAN, 1.5)
        if self.active == 3:
            self.line((x, y + 22 * s, x, tip), theme.VFD_ORANGE, 1.5)
        if self.active < 4:
            self.dot('E' if self.active in (1, 3) else 'D', x, tip, theme.VFD_ORANGE)
        self.text(('7', '9', '7', '7b9', 'MUTE')[self.active],
                  self.center_x, y - 60 * s, theme.VFD_BLUE, 14)

    def draw_pick_direction(self):
        s, x, y = self.scale, self.center_x, self.center_y
        for i in range(3):
            height = y + (i - 1) * 40 * s
            self.text(str(4 - i), x - 110 * s, height, theme.TEXT_SECONDARY, 12)
            self.line((x - 90 * s, height, x + 90 * s, height),
                      theme.VFD_CYAN if i == 1 else theme.METAL)
        # On a TAB view, a downstroke travels towards the thinner strings at the top.
        direction = -1 if self.active % 2 else 1
        tip = y + direction * 9 * s
        self.line((x, tip, x - 21*s, tip + 14*s, x - 34*s, tip + 13*s, x - 40*s, tip,
                   x - 34*s, tip - 13*s, x - 21*s, tip - 14*s, x, tip),
                  theme.VFD_ORANGE, 1.5)
        self.text('D' if direction > 0 else 'U', x - 24*s, tip, theme.VFD_ORANGE, 14, background=True)
        arrow = x + 26*s
        self.line((arrow, y - direction*17*s, arrow, y + direction*17*s), theme.VFD_ORANGE, 1.5)
        self.line((arrow - 7*s, tip, arrow, y + direction*17*s, arrow + 7*s, tip), theme.VFD_ORANGE, 1.5)
        self.text('3 / G', x, y + 62 * s, theme.VFD_BLUE, 12)

    def draw_chord(self):
        if self.position is None:
            frets, fingers = CHORDS[self.chord]
            base, barres = 1, ()
        else:
            frets, fingers = self.position['frets'], self.position['fingers']
            base, barres = self.position['baseFret'], self.position['barres']
        rows = max(4, max(frets))
        gap = min(23, 100 / rows) * self.scale
        left = self.center_x - 2.5 * gap
        top = self.center_y + 39 * self.scale
        self.text(self.chord, self.center_x, top + 35 * self.scale, theme.VFD_ORANGE, 14)
        if base > 1:
            self.text(f'{base}fr', left - 23 * self.scale, top - gap / 2, theme.TEXT_SECONDARY, 12)
        for i in range(rows + 1):
            y = top - i * gap
            self.line((left, y, left + 5 * gap, y), width=2 if i == 0 and base == 1 else 1)
        for i in range(6):
            x = left + i * gap
            if self.heard == 6-i:
                self.line((x, top, x, top - rows * gap), theme.VFD_ORANGE, 3)
            else:
                self.line((x, top, x, top - rows * gap))
        for fret in barres:
            strings = [i for i, value in enumerate(frets) if value == fret]
            if len(strings) >= 2:
                y = top - (fret - .5) * gap
                self.line((left + strings[0] * gap, y, left + strings[-1] * gap, y), theme.VFD_CYAN, 3)
        for i, (fret, finger) in enumerate(zip(frets, fingers)):
            x = left + i * gap
            if fret <= 0:
                self.text('X' if fret < 0 else 'O', x, top + gap * .7, theme.TEXT_SECONDARY)
            else:
                self.dot(str(finger) if finger else '', x, top - (fret - .5) * gap, theme.VFD_CYAN)

    def draw_scale(self):
        gap = 44 * self.scale
        row = 19 * self.scale
        left, top = self.center_x - 2 * gap, self.center_y + 2.5 * row
        for i in range(5):
            x = left + i * gap
            self.line((x, top, x, top - 5 * row))
            if i < 4:
                self.text(str(i + 5), x + gap / 2, top + row, theme.TEXT_SECONDARY)
        for i, positions in enumerate(PENTATONIC):
            y = top - i * row
            self.line((left, y, left + 4 * gap, y))
            self.text('eBGDAE'[i], left - 15 * self.scale, y, theme.TEXT_SECONDARY)
            for fret, note in positions:
                x = left + (fret - 4.5) * gap
                self.dot(note, x, y, theme.VFD_ORANGE if note == 'A' else theme.VFD_CYAN, radius=8)
                if self.active is not None and SCALE_PATH[self.active] == (i + 1, fret, note):
                    Color(*theme.TEXT_PRIMARY)
                    Line(circle=(x, y, 10 * self.scale), width=dp(1.2))

    def draw_tab(self):
        strings = TAB_STRINGS[self.key]
        frets = GUIDES[self.key].strings
        if self.key == 'drill-22':
            frets = tuple(n.split('/')[-1] for n in frets)
        elif self.key == 'drill-29':
            frets = ('5', '7', '5', '7')
        gap, row = 192 * self.scale / len(strings), 17 * self.scale
        left, top = self.center_x - 96 * self.scale, self.center_y + 2.5 * row
        if self.active is not None:
            Color(*theme.VFD_ORANGE_DIM)
            Rectangle(pos=(left + self.active * gap, top - 5.7 * row), size=(gap, 7.7 * row))
        for i, name in enumerate('eBGDAE'):
            y = top - i * row
            self.text(f'{i + 1} {name}', left - 19 * self.scale, y, theme.TEXT_SECONDARY, 12)
            self.line((left, y, left + len(strings) * gap, y))
        offset = 2 if self.key == 'drill-30' else 0
        for i, (string, fret) in enumerate(zip(strings, frets)):
            beat = (i + offset) % 4 + 1
            if i and beat == 1:
                self.line((left + i * gap, top, left + i * gap, top - 5 * row), theme.VFD_BLUE)
            x = left + (i + .5) * gap
            self.text(str(beat), x, top + row * 1.35, theme.TEXT_SECONDARY, 12)
            accent = theme.VFD_ORANGE if self.active == i else theme.VFD_CYAN
            if fret == 'A5':
                for j, n in enumerate(reversed(CHORDS[fret][0])):
                    if n >= 0:
                        self.text(str(n), x, top - j * row, accent, background=True)
            else:
                self.text(fret, x, top - (string - 1) * row, accent, background=True)

    def draw_sequence(self):
        guide = GUIDES[self.key]
        columns = self._columns
        rows = ceil(len(guide.strings) / columns)
        gap = min(42, 216 / columns) * self.scale
        left = self.center_x - (columns - 1) * gap / 2
        if not self.compact and guide.caption:
            self.text(guide.caption, self.center_x, self.center_y + 47 * self.scale, theme.VFD_BLUE, 14)
        for i, value in enumerate(guide.strings):
            row, column = divmod(i, columns)
            x = left + column * gap
            y = self.center_y + ((rows - 1) * 35 - row * 70) * self.scale
            if column == 0:
                row_count = min(columns, len(guide.strings) - i)
                self.line((left - gap / 2, y, left + (row_count - .5) * gap, y), theme.VFD_BLUE_DIM, 1.5)
            accent = theme.VFD_ORANGE if i == (self.active or 0) else theme.VFD_CYAN
            if self.active == i:
                Color(*theme.VFD_ORANGE)
                Line(circle=(x, y, 12 * self.scale), width=dp(1.25))
            if self.key == 'setup':
                self.text(value, x, y + 15 * self.scale, accent)
                footer = str(6 - i)
            else:
                self.dot(value, x, y, theme.TEXT_SECONDARY if value == '–' else accent)
                if self.key == 'picking':
                    footer = 'DUDU'[i]
                elif self.key == 'rhythm':
                    footer = str(i // 2 + 1) if i % 2 == 0 else '+'
                else:
                    footer = str(i + 1)
            self.text(footer, x, y - 25 * self.scale, theme.TEXT_SECONDARY, 12)


class GuitarThumbnail(ButtonBehavior, GuitarDiagram):
    pass
