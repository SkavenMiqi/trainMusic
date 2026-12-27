"""Finite beat selections for the existing 4/4 lesson tabs. Endpoints are inclusive."""
from bisect import bisect_right
from dataclasses import dataclass

from electric_lessons import lesson_for
from lesson_tabs import lesson_tab


def beat_name(number):
    bar, beat = divmod(number - 1, 4)
    return f'{bar+1} 小节 {beat+1} 拍'


@dataclass(frozen=True)
class Clip:
    stage: int
    key: str
    first: int
    last: int

    @classmethod
    def whole(cls, stage, key):
        tab = lesson_tab(stage, key)
        return cls(stage, key, 1, len(tab.columns) // tab.division)

    def __post_init__(self):
        tab = lesson_tab(self.stage, self.key)
        if not tab or not 1 <= self.first <= self.last <= len(tab.columns) // tab.division:
            raise ValueError('起点 A 必须在终点 B 之前或同一拍。')

    @property
    def name(self):
        return lesson_for(self.stage, self.key).title

    @property
    def label(self):
        if self == self.whole(self.stage, self.key):
            return '整句'
        return f'{beat_name(self.first)} 至 {beat_name(self.last)}'

    @property
    def division(self):
        return lesson_tab(self.stage, self.key).division

    def practice_context(self):
        if self == self.whole(self.stage, self.key):
            return {}
        return dict(passage=f'{self.name} · {self.label}', method='局部')


@dataclass(frozen=True)
class LoopPlan:
    clip: Clip
    bpm: int
    repeats: int = 4
    rest: int = 0
    step: int = 0
    count_in: bool = True
    connect: bool = False

    def __post_init__(self):
        if not (1 <= self.repeats <= 8 and 0 <= self.rest <= 4 and -10 <= self.step <= 10):
            raise ValueError('请检查循环次数、休息和变速设置。')
        if not 30 <= self.bpm <= 300 or not 30 <= self.final_bpm <= 300:
            raise ValueError('变速后超出 30–300 BPM，请调整起速、次数或步长。')

    @property
    def final_bpm(self):
        return self.bpm + self.step * (self.repeats - 1)

    def beats(self):
        if self.count_in:
            for n in range(4):
                yield Point('count', 1, self.bpm, n)
        for i in range(self.repeats):
            bpm = self.bpm + i * self.step
            for beat in range(self.clip.first - 1, self.clip.last):
                yield Point('play', i + 1, bpm, beat)
            if i + 1 < self.repeats:
                for beat in range(self.rest):
                    yield Point('rest', i + 1, bpm, beat)


@dataclass(frozen=True)
class Point:
    kind: str
    iteration: int
    bpm: int
    beat: int

    def position(self, subdivision):
        if self.kind == 'rest':
            return None
        bar, beat = divmod(self.beat, 4)
        return (0 if self.kind == 'count' else bar + 1, beat, subdivision)


class LoopPattern:
    """Build one finite click track. Audio and the tab share the same sample offsets."""
    def __init__(self, plan, rate, accents, volume, render):
        self.plan, self.rate = plan, rate
        self.points = tuple(plan.beats())
        self.starts = []
        self.substeps = []
        self.division = plan.clip.division
        # Reuse the metronome's short click envelopes. Pad each subdivision
        # separately so rounding never accumulates over multiple repetitions.
        regular = render(rate, 60, 4, self.division, accents, volume)
        pulse = round(.025 * rate)
        self.frames = round(rate * sum(60 / p.bpm for p in self.points))
        self.pcm = bytearray(2 * self.frames)
        seconds = 0.
        for point in self.points:
            self.starts.append(round(seconds * rate))
            for sub in range(self.division):
                start = round(seconds * rate)
                self.substeps.append(start)
                seconds += 60 / point.bpm / self.division
                if point.kind != 'rest':
                    click = regular.steps[(point.beat % 4) * self.division + sub]
                    self.pcm[2*start:2*(start+pulse)] = regular.pcm[2*click:2*(click+pulse)]

    def at(self, frame):
        if not 0 <= frame < self.frames:
            return None, None
        i, sub = divmod(bisect_right(self.substeps, frame) - 1, self.division)
        point = self.points[i]
        return point, point.position(sub)
