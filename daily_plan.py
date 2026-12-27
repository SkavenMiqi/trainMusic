"""Offline electric guitar practice planning, in whole minutes."""
from dataclasses import dataclass
from datetime import date

from curriculum import EXERCISES, STAGES
from electric_lessons import lesson_for


DURATIONS = tuple(range(15, 121, 15))
# Keep the two original database and template keys.
_MODES = {m: {15: 'quick', 45: 'standard'}.get(m, f'm{m}') for m in DURATIONS}
_MINUTES = {v: k for k, v in _MODES.items()}


def mode_for(minutes):
    if type(minutes) is not int or minutes not in _MODES:
        raise ValueError('练习时长为 15–120 分钟，每档 15 分钟。')
    return _MODES[minutes]


def minutes_for(mode):
    if not isinstance(mode, str) or mode not in _MINUTES:
        raise ValueError('未知的练习时长。')
    return _MINUTES[mode]


@dataclass(frozen=True)
class Phase:
    name: str
    minutes: int
    cue: str


_TRANSFER = {
    'picking': '选一句曲子，圈出换弦处。先空弦走一遍拨片路线，再加回左手，录两遍比较。',
    'rhythm': '用同一个节奏分别弹空弦和按弦音。回听休止处，单独修正一次最晚的收音。',
    'chords': '把最慢的一对和弦放进四小节循环。录一遍，只听每个小节第 1 拍是否准时。',
    'fretboard': '把刚才的音编成四拍短句。唱一遍再弹，换个起音，最后落回原来的音。',
    'song': '把本轮最难的两拍接回前后小节，录两遍。第一遍检查节奏，第二遍只听杂音。',
}


@dataclass(frozen=True)
class DailyPlan:
    stage: int
    focus: str
    weak: bool
    minutes: dict[str, int]
    reason: str = ''
    chosen: str = ''

    @property
    def total(self):
        return sum(self.minutes.values())

    def lesson(self, key):
        return lesson_for(self.stage, key)

    def _break(self, key):
        if self.total < 60 or self.minutes[key] < 12:
            return 0
        return 2 if self.minutes[key] >= 18 else 1

    @property
    def rest(self):
        return sum(self._break(key) for key in self.minutes)

    def phases(self, key):
        lesson = self.lesson(key)
        minutes = self.minutes[key]
        if key == 'setup':
            prep, gain = int(minutes >= 4), int(minutes >= 5)
            parts = (Phase('准备', prep, lesson.prepare),
                     Phase('调音', minutes - prep - gain - 1, lesson.play),
                     Phase('排噪', gain, lesson.variation),
                     Phase('复查', 1, lesson.check))
            return tuple(part for part in parts if part.minutes)
        rest = self._break(key)
        active = minutes - rest
        prep = min(4, active // 4)
        variation = min(8, active // 3) if active >= 7 else 0
        transfer = active // 4 if active >= 15 else 0
        check = max(1, active // 6)
        main = active - prep - variation - check - transfer
        cue = lesson.play
        if self.weak and self.focus == key:
            cue = '先把上次卡住的动作减速单练，再接回原句。' + cue
        parts = (Phase('拆解', prep, lesson.prepare),
                 Phase('跟拍', main, cue),
                 Phase('休息', rest, '放下拨片，松开双手，休息后再继续。'),
                 Phase('变化', variation, lesson.variation),
                 Phase('应用', transfer, _TRANSFER[key]),
                 Phase('自检', check, lesson.check))
        return tuple(part for part in parts if part.minutes)

    def phase_at(self, key, seconds):
        """Return a cue and remaining seconds, without auto-completing tasks."""
        elapsed = max(0, seconds)
        for phase in self.phases(key):
            length = phase.minutes * 60
            if elapsed < length:
                return phase, length - elapsed
            elapsed -= length
        return None, 0


# Relative time for picking, rhythm, chords, fretboard and repertoire.
SKILLS = ('picking', 'rhythm', 'chords', 'fretboard', 'song')
_WEIGHTS = (
    (6, 4, 5, 3, 6),
    (4, 6, 6, 3, 6),
    (4, 5, 6, 6, 6),
    (6, 4, 4, 4, 8),
    (4, 5, 4, 6, 8),
)


def build_plan(day, mode, milestones, recent, *, short=False, focus_choice='', gaps=None):
    """recent maps each exercise to up to three clean flags, newest first."""
    total = minutes_for(mode)
    stage = next((i for i in range(1, len(STAGES) + 1) if i not in milestones), len(STAGES))
    weights = dict(zip(SKILLS, _WEIGHTS[stage - 1]))
    # Rotate the starting point to vary the daily focus and break ties.
    offset = date.fromisoformat(day).toordinal() % len(SKILLS)
    order = SKILLS[offset:] + SKILLS[:offset]
    if short and total != 15:
        raise ValueError('三项速练仅适用于 15 分钟。')
    if short:
        order = tuple(k for k in order if k != 'song')
    if focus_choice and focus_choice not in order:
        raise ValueError('请选择有效的训练重点。')
    gaps = gaps or {}
    failures = {k: recent[k][:3].count(False) for k in order if recent.get(k) and not recent[k][0]}
    overdue = {k: gaps[k] for k in order if gaps.get(k, 0) >= 3}
    if focus_choice:
        focus, reason = focus_choice, '手选重点'
    elif failures:
        focus = max(failures, key=lambda k: (failures[k], gaps.get(k, 0)))
        reason = f'最近{len(recent[focus][:3])}轮中{failures[focus]}轮待巩固'
    elif overdue:
        focus = max(overdue, key=overdue.get)
        reason = f'距上次自检{gaps[focus]}天'
    else:
        focus, reason = order[0], '每日轮换'
    if short:
        return DailyPlan(stage, focus, focus in failures, {'setup': 2, focus: 8, 'song': 5},
                         reason, focus_choice)
    for key, count in failures.items():
        weights[key] += 2 + count
    weights[focus] += 10 if focus_choice else 4
    # Allocate the next minute to the most under-served skill. Increasing the
    # slider replays the same allocation, so no block shrinks at a higher step.
    minutes = {'setup': min(5, 2 + total // 30), **dict.fromkeys(SKILLS, 2)}
    for _ in range(total - sum(minutes.values())):
        # Bound even a repeatedly failed exercise to a third of the session.
        available = (k for k in order if minutes[k] < total // 3)
        key = max(available, key=lambda k: weights[k] / (minutes[k] + 1))
        minutes[key] += 1
    return DailyPlan(stage, focus, focus in failures, minutes, reason, focus_choice)


def legacy_plan(mode):
    # No snapshot exists for practice days created by the two-template app.
    return DailyPlan(1, '', False, {ex.key: getattr(ex, mode) for ex in EXERCISES})
