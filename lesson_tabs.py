"""Playable examples for the main ('跟拍') section of each electric lesson.

One column per metronome subdivision. String 1 is the high E on top.
"""
from dataclasses import dataclass

from curriculum import PRACTICE_TARGETS
from guitar_guides import CHORDS


@dataclass(frozen=True)
class Column:
    notes: tuple[tuple[int, int], ...]
    mark: str
    cue: str


REST = Column((), 'x', '止音')
HOLD = Column((), '~', '保持延音')


def note(string, fret, mark='', action=''):
    location = f'{string} 弦 ' + (f'{fret} 品' if fret else '空弦')
    return Column(((string, fret),), mark, f'{location}  {action}'.strip())


def picking(*positions):
    return tuple(note(s, f, 'DU'[i % 2], '下拨' if i % 2 == 0 else '上拨')
                 for i, (s, f) in enumerate(positions))


def chord(name):
    frets = CHORDS[name][0]
    return Column(tuple((6 - i, f) for i, f in enumerate(frets) if f >= 0), name, f'扫 {name}')


def power(root, name):
    return Column(((6, root), (5, root+2), (4, root+2)), name, f'{name}  根音 6 弦 {root} 品')


def change(*shapes, third=False):
    return tuple(col for shape in shapes for col in
                 (shape, HOLD, shape if third else HOLD, REST))


_MUTED = note(6, 0, 'PM', '掌根闷音')
_OPEN = note(6, 0, 'O', '放响')
_DOWN = note(6, 5, 'D', '下拨')
_UP = note(6, 5, 'U', '上拨')
_OFFBEAT = Column(((1, 0), (2, 1), (3, 2)), 'U', '上拨 Am 的细三弦')

_TABS = {
    'picking': (
        picking((3, 1), (3, 2), (3, 3), (3, 4)),
        picking((4, 5), (4, 7), (3, 5), (3, 7)),
        picking(*((s, f) for s in (4, 3) for f in (5, 7, 6, 8))),
        (note(3, 5, 'D', '拨响'), note(3, 7, 'h', '击弦'), note(3, 5, 'p', '勾弦'), REST),
        picking((4, 2), (3, 2), (2, 1), (3, 2), (4, 2), (3, 0), (2, 0), (3, 0)),
    ),
    'rhythm': (
        (_DOWN, HOLD, REST, REST) * 2,
        (_DOWN, _UP, _DOWN, REST, _DOWN, _UP, REST, _UP),
        (_MUTED,) * 4 + (_OPEN,) * 4,
        tuple(note(6, 5, ('>' if i in (0, 3, 6) else '') + 'DU'[i % 2],
                   ('重' if i in (0, 3, 6) else '轻') + ('上拨' if i % 2 else '下拨'))
              for i in range(8)),
        (REST, _OFFBEAT) * 4,
    ),
    'chords': (
        change(chord('Em'), chord('Am')),
        change(chord('G'), chord('D'), third=True),
        change(power(3, 'G5'), power(5, 'A5'), power(8, 'C5'), power(3, 'G5')),
        change(chord('G5'), chord('C5'), third=True),
        tuple(col for name, root in [('Am', (5, 0)), ('C', (5, 3)), ('G', (6, 3)), ('Em', (6, 0))]
              for col in (note(*root, name, '根音'), HOLD, chord(name), REST)),
    ),
    'fretboard': (
        tuple(note(6, f, n) for f, n in zip((0, 3, 5, 3), 'EGAG')),
        (note(6, 5, 'A'), note(5, 0, 'A')) * 2 + (note(6, 8, 'C'), note(5, 3, 'C')) * 2,
        (note(6, 5, 'A'), note(6, 8, 'C'), note(5, 5, 'D'), note(5, 7, 'E'),
         note(4, 5, 'G'), note(4, 7, 'A'), HOLD, HOLD),
        (note(3, 7, 'D', '原音'), note(3, 9, 'E', '目标音'), note(3, 7, 'b9', '推至 E'), REST),
        (note(6, 5, 'A'), note(4, 7, 'A'), note(1, 5, 'A'), note(4, 7, 'A')),
    ),
    'song': (
        tuple(note(6, f) for f in (0, 0, 3, 0, 0, 0, 3, 5)),
        (note(6, 0), REST, note(6, 3), note(6, 0), note(6, 0), REST, note(6, 5), note(6, 3)),
        (_MUTED, _MUTED, chord('G5'), REST, _MUTED, _MUTED, power(5, 'A5'), REST),
        (note(6, 0), note(6, 0), note(6, 3), note(6, 5), chord('A5'), HOLD, HOLD, HOLD),
        (note(6, 5, 'A'), note(6, 8, 'C'), note(5, 5, 'D'), REST,
         note(5, 7, 'E'), note(5, 5, 'D'), note(6, 8, 'C'), note(6, 5, 'A')),
    ),
}


@dataclass(frozen=True)
class LessonTab:
    columns: tuple[Column, ...]
    division: int

    def position(self, measure, beat, subdivision):
        if measure == 0:
            return None  # metronome count-in
        return (((measure - 1) * 4 + beat) * self.division + subdivision) % len(self.columns)

    def caption(self, index):
        beat, sub = divmod(index, self.division)
        count = f'{beat % 4 + 1} 拍' + ('后半' if sub else '')
        return f'第 {beat // 4 + 1} 小节  ·  {count}  ·  {self.columns[index].cue}'


def lesson_tab(stage, key):
    if key == 'setup':
        return None
    return LessonTab(_TABS[key][stage - 1], PRACTICE_TARGETS[key].division)
