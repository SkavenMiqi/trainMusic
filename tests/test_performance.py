from math import pi, sin
from statistics import median
from unittest import TestCase

from guitar_audio import _sample
from performance import (
    RATE,
    bend,
    curve,
    vibrato,
    note_frequency,
    levels,
    onset,
    release,
    targets,
    analyze,
    calibrate,
)
from practice_loops import Clip, LoopPlan
from tuner import frequency, cents, downsample


def tone(midi, duration, shape=lambda t: 0, level=8000):
    phase = 0.0
    result = []
    for i in range(round(duration * RATE)):
        phase += frequency(midi + shape(i / RATE) / 100) * 2 * pi / RATE
        result.append(int(level * (sin(phase) + 0.15 * sin(2 * phase))))
    return result


def sample_errors(real=False):
    errors, offsets, missed, false = [], [], 0, 0
    for midi in range(40, 65):
        data = downsample(_sample(midi)[:9000], 3) if real else tone(midi, 0.375)
        data = [0] * 800 + data + [0] * 800
        env = levels(data)
        start = onset(env, 0.1, 0)
        if start is not None:
            offsets.append(round(1000 * abs(start - 0.1), 2))
        hz = note_frequency(data, start) if start is not None else None
        if hz:
            error = abs(cents(hz, midi))
            false += int(error > 40)
            errors.append(error)
        else:
            missed += 1
    return dict(cents=round(median(errors), 2), ms=median(offsets), missed=missed, false=false)


class PerformanceTests(TestCase):
    def test_pitch_and_onset_boundaries(self):
        for real in (False, True):
            score = sample_errors(real)
            self.assertLessEqual(score['cents'], 15, score)
            self.assertLessEqual(score['ms'], 20, score)
            self.assertLessEqual(score['missed'], 2, score)
            self.assertLessEqual(score['false'], 2, score)

    def test_cross_note_timing_and_safety(self):
        plan = LoopPlan(Clip.whole(1, 'picking'), 120, 1)
        samples = [0] * 40000
        for target, delta, transpose in zip(targets(plan), [-0.06, 0.07, 0, 0], [0, 0, None, 1]):
            if transpose is None:
                continue
            sound = tone(target.midi + transpose, 0.24)
            i = round((target.time + delta + 0.08) * RATE)
            samples[i : i + len(sound)] = sound
        results = analyze(samples, plan, dict(delay=80, noise=0))
        self.assertEqual([h.state for h in results], ['正确', '正确', '漏音', '错音'])
        self.assertEqual([h.offset for h in results[:2]], [-60, 70])
        self.assertEqual(results, analyze(samples, plan, dict(delay=80, noise=0)))
        self.assertEqual(max(results, key=lambda h: h.priority).target.beat, 3)
        for data in [[0] * 40000, [32767] * 40000]:
            with self.assertRaises(ValueError):
                analyze(data, plan, dict(delay=0, noise=0))
        for time in (0, 0.5, 1, 1.5):
            start = round((time + 0.08) * RATE)
            samples[start : start + 200] = tone(50, 0.025)
        with self.assertRaisesRegex(ValueError, '串音'):
            analyze(samples, plan, dict(delay=80, noise=0))
        with self.assertRaises(ValueError):
            targets(LoopPlan(Clip.whole(1, 'chords'), 50))

    def test_latency_and_drift(self):
        data = [0] * 24000
        for time in (1, 1.5, 2):
            i = round((time + 0.075) * RATE)
            data[i : i + 120] = tone(60, 0.015)
        self.assertEqual(calibrate(data)['delay'], 75)
        data[16000:16000] = [0] * 400
        with self.assertRaises(ValueError):
            calibrate(data)

    def test_techniques(self):
        for goal in (100, 200):
            for error, state in [(-45, '偏低'), (0, '到位'), (45, '偏高')]:
                _, values = curve(
                    tone(55, 1.8, lambda t: (goal + error) * min(1, max(0, (t - 0.3) * 2))), 0
                )
                result = bend(values, goal)
                self.assertEqual(result['state'], state)
                if not error:
                    self.assertGreater(result['hold_ms'], 800)
        _, values = curve(tone(55, 2.8, lambda t: 0 if t < 0.3 else 32 * sin(2 * pi * 5 * t)), 0)
        self.assertAlmostEqual(vibrato(values)['hz'], 5, delta=0.5)
        self.assertFalse(release(tone(55, 0.9) + [0] * 10000, 0)['audible'])
        self.assertTrue(release(tone(55, 2), 0)['audible'])
