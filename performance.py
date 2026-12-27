"""Reference-only measurements on isolated clean notes. All times are seconds."""

from dataclasses import dataclass
from math import log10, log2, sqrt
from statistics import median, pstdev

from lesson_tabs import lesson_tab
from tuner import RATE, TUNINGS, cents, detect_pitch, note_name

OPEN = TUNINGS['标准 EADGBE']
HOP = RATE // 200


def rms(samples):
    return sqrt(sum(x * x for x in samples) / max(1, len(samples)))


def db(level):
    return round(20 * log10(max(1, level) / 32768), 1)


def levels(samples):
    return [rms(samples[i : i + HOP]) for i in range(0, len(samples), HOP)]


def quality(samples, floor=0):
    if not samples or max(map(abs, samples)) < max(400, floor * 4):
        return '静音或电平太低，请检查输入。'
    if sum(abs(x) >= 32600 for x in samples) > max(4, len(samples) * 0.0005):
        return '输入削波，请调低增益后重试。'
    if floor > 450:
        return '底噪过高，请检查增益和环境。'
    return ''


def calibrate(samples, clicks=(1.0, 1.5, 2.0)):
    env = levels(samples)
    floor = median(env[:150]) if env else 0
    if error := quality(samples, floor):
        raise ValueError(error)
    delays = []
    for time in clicks:
        start = int(time * 200)
        section = env[start : start + 80]
        if not section or max(section) < max(220, floor * 7):
            raise ValueError('未收到三次清晰回声。请让麦克风靠近扬声器，或接入声卡回环。')
        index = next(i for i, v in enumerate(section) if v >= max(160, floor * 5, max(section) * 0.32))
        delays.append(index * 5)
    if max(delays) - min(delays) > 15:
        raise ValueError('回声间隔不稳定，请在安静环境重测。')
    return dict(noise=round(floor, 2), delay=median(delays), spread=max(delays) - min(delays))


@dataclass(frozen=True)
class Target:
    time: float
    beat: int
    sub: int
    midi: int

    @property
    def label(self):
        return f'{(self.beat - 1) // 4 + 1} 小节 {(self.beat - 1) % 4 + 1} 拍' + (
            '后半' if self.sub else ''
        )


def targets(plan):
    tab = lesson_tab(plan.clip.stage, plan.clip.key)
    start, expected = 0.0, []
    for p in plan.beats():
        duration = 60 / p.bpm
        if duration / tab.division < 0.25:
            raise ValueError('每个音需至少 250 毫秒，请调低起速。')
        if p.kind == 'play':
            for sub in range(tab.division):
                col = tab.columns[p.beat * tab.division + sub]
                if not col.notes:
                    continue
                if len(col.notes) != 1 or col.mark in ('PM', 'h', 'p', 'b9'):
                    raise ValueError('当前选段含和弦、闷音或连奏技巧，请换成清音单音练习。')
                string, fret = col.notes[0]
                expected.append(
                    Target(start + duration * sub / tab.division, p.beat + 1, sub, OPEN[6 - string] + fret)
                )
        start += duration
    if not expected:
        raise ValueError('选段中没有单音起音。')
    return expected


def onset(env, at, floor, radius=0.115):
    """Look for the first distinct attack, not the loudest part of a sustain."""
    lo, hi = max(0, round((at - radius) * 200)), min(len(env) - 2, round((at + radius) * 200) + 1)
    gate = max(130, floor * 4)
    for i in range(lo, hi):
        before = median(env[max(0, i - 6) : i]) if i else 0
        if env[i] > max(gate, before * 2.1) and max(env[i + 1 : i + 3]) > max(gate, before * 1.8):
            return i / 200


def note_frequency(samples, onset_time):
    hz = []
    for offset in (0.018, 0.045, 0.075):
        start = int((onset_time + offset) * RATE)
        frame = samples[start : start + 480]
        if len(frame) == 480:
            value = detect_pitch(frame)
            if value:
                hz.append(value)
    if len(hz) < 2 or 1200 * log2(max(hz) / min(hz)) > 45:
        return None
    return median(hz)


@dataclass(frozen=True)
class Hit:
    target: Target
    state: str
    offset: int | None = None
    pitch: float | None = None

    @property
    def priority(self):
        if self.state == '漏音':
            return 4
        if self.state == '错音':
            return 3
        if self.state == '正确' and abs(self.offset) > 40:
            return 1 + abs(self.offset) / 120
        return 0

    @property
    def text(self):
        description = f'{self.target.label}  ·  {note_name(self.target.midi)}  ·  {self.state}'
        if self.pitch is not None:
            actual = round(self.target.midi + self.pitch / 100)
            description += f' {note_name(actual)}' if self.state == '错音' else f' {self.pitch:+.0f} 音分'
        if self.offset is not None:
            timing = '偏早' if self.offset < -40 else '偏晚' if self.offset > 40 else '拍内'
            description += f'  ·  {timing} {self.offset:+d} ms'
        return description


def analyze(samples, plan, calibration):
    expected = targets(plan)
    env = levels(samples)
    floor = max(calibration['noise'], median(env[:90]) if plan.count_in and len(env) >= 90 else 0)
    if error := quality(samples, floor):
        raise ValueError(error)
    delay = calibration['delay'] / 1000
    if plan.count_in:
        # A strong metronome leak can mimic a note at every beat.
        peaks = []
        for n in range(4):
            i = round((n * 60 / plan.bpm + delay) * 200)
            peaks.append(max(env[max(0, i - 2) : i + 6], default=0))
        if sum(p > max(230, floor * 6, max(env) * 0.2) for p in peaks) >= 3:
            raise ValueError('预备拍有明显串音，请用耳机并保持安静。')
    result = []
    for target in expected:
        at = target.time + delay
        start = onset(env, at, floor)
        if start is None:
            region = env[max(0, round(at * 200) - 10) : round(at * 200) + 20]
            silent = len(region) >= 20 and max(region) < max(130, floor * 4)
            result.append(Hit(target, '漏音' if silent else '无法判断'))
            continue
        freq = note_frequency(samples, start)
        if not freq:
            result.append(Hit(target, '无法判断'))
            continue
        error = cents(freq, target.midi)
        if abs(error) <= 40:
            state = '正确'
        elif abs(error) >= 65:
            state = '错音'
        else:
            state = '无法判断'
        result.append(Hit(target, state, round(1000 * (start - at)), round(error, 1)))
    if not any(h.state in ('正确', '错音') for h in result):
        raise ValueError('没有稳定、可分离的单音，请检查串音或改用手动自检。')
    return result


def curve(samples, floor):
    if error := quality(samples, floor):
        raise ValueError(error)
    series = []
    for pos in range(0, len(samples) - 480, RATE // 40):
        frame = samples[pos : pos + 480]
        freq = detect_pitch(frame) if rms(frame) >= max(140, floor * 4) else None
        series.append(1200 * log2(freq / 440) if freq else None)
    start = next((i for i, v in enumerate(series) if v is not None), None)
    if start is None or len(series) - start < 12:
        raise ValueError('没有稳定音高，请先弹稳起始音。')
    series = series[start:]
    base = [v for v in series[:6] if v is not None]
    if len(base) < 4 or max(base) - min(base) > 60:
        raise ValueError('起始音不稳定，请先保持原音约 0.2 秒。')
    origin = median(base)
    values = [round(v - origin) if v is not None and abs(v - origin) < 550 else None for v in series]
    if sum(v is not None for v in values) < 12:
        raise ValueError('有效音高片段太短。')
    return round(69 + origin / 100), values


def bend(values, goal):
    valid = [v for v in values if v is not None]
    peak, hold, run, arrival = max(valid), 0, 0, None
    for i, value in enumerate(values):
        if value is not None and abs(value - goal) <= 25:
            run += 1
            if run >= 3 and arrival is None:
                arrival = (i - 2) * 25
            hold = max(hold, run)
        else:
            run = 0
    state = (
        '偏低'
        if peak < goal - 25
        else '偏高'
        if peak > goal + 25
        else '到位'
        if arrival is not None
        else '掠过'
    )
    return dict(state=state, peak=peak, hold_ms=hold * 25, arrival_ms=arrival, end=valid[-1], goal=goal)


def vibrato(values):
    valid = sorted(v for v in values if v is not None)
    lo, hi = valid[len(valid) // 10], valid[-1 - len(valid) // 10]
    center = (lo + hi) / 2
    crossings, ready = [], False
    for i, val in enumerate(values):
        if val is None:
            ready = False
        elif val < center - 6:
            ready = True
        elif ready and val > center + 6:
            crossings.append(i)
            ready = False
    if len(crossings) < 3 or hi - lo < 14:
        raise ValueError('揉弦周期不足，请持续至少三个周期。')
    gaps = [b - a for a, b in zip(crossings, crossings[1:])]
    period = median(gaps)
    return dict(width=hi - lo, hz=round(40 / period, 2), variation=round(pstdev(gaps) / period * 100))


def release(samples, floor):
    if error := quality(samples, floor):
        raise ValueError(error)
    env = levels(samples)
    played = max(env[:180], default=0)
    if played < max(floor * 5, 300):
        raise ValueError('第一拍没有检测到有效声音。')
    tail = rms(samples[round(1.10 * RATE) : round(1.80 * RATE)])
    return dict(
        remaining=round(db(tail) - db(played), 1), audible=tail > max(130, floor * 4, played * 0.04)
    )
