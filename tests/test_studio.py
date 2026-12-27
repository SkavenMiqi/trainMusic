"""Exercise loop timing and recording persistence without accessing an audio device."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import wave

from metronome import Metronome, render_pattern
from practice_loops import Clip, LoopPattern, LoopPlan
from practice_recordings import RATE, RecordingLibrary


class LoopTests(TestCase):
    def setUp(self):
        self.plan = LoopPlan(Clip(1, 'chords', 3, 6), 60, rest=1, step=5)

    def test_inclusive_cross_bar_count_rest_and_speed(self):
        beats = list(self.plan.beats())
        self.assertEqual([p.kind for p in beats[:4]], ['count'] * 4)
        self.assertEqual([p.position(0) for p in beats[4:8]],
                         [(1, 2, 0), (1, 3, 0), (2, 0, 0), (2, 1, 0)])
        self.assertEqual([p.bpm for p in beats if p.kind == 'rest'], [60, 65, 70])
        self.assertEqual(len(beats), 4 + 4*4 + 3)
        self.assertEqual((beats[-1].kind, beats[-1].iteration, beats[-1].bpm), ('play', 4, 75))

    def test_subdivision_positions_match_pcm_and_rest_is_silent(self):
        plan = replace(self.plan, clip=Clip(1, 'rhythm', 2, 3), bpm=121, step=-3, count_in=False)
        pattern = LoopPattern(plan, 48000, [1, 0, 0, 0], .6, render_pattern)
        self.assertEqual(pattern.at(0)[1], (1, 1, 0))
        self.assertEqual(pattern.at(pattern.substeps[1]-1)[1], (1, 1, 0))
        self.assertEqual(pattern.at(pattern.substeps[1])[1], (1, 1, 1))
        start, end = pattern.starts[2:4]
        self.assertIsNone(pattern.at(start)[1])
        self.assertFalse(any(pattern.pcm[2*start:2*end]))
        self.assertTrue(any(pattern.pcm[2*end:2*end+500]))
        self.assertEqual(pattern.frames, round(sum(60 / p.bpm for p in plan.beats()) * 48000))
        self.assertEqual(pattern.at(pattern.frames), (None, None))

    def test_invalid_selections_and_ramp_limits(self):
        for a, b in [(0, 1), (2, 1), (3, 9)]:
            with self.assertRaises(ValueError):
                Clip(1, 'chords', a, b)
        for fields in (dict(bpm=299), dict(bpm=30, step=-1), dict(repeats=0), dict(rest=6)):
            with self.assertRaises(ValueError):
                replace(self.plan, **fields)
        self.assertEqual(replace(self.plan, bpm=285).final_bpm, 300)
        self.assertEqual(Clip.whole(3, 'chords').last, 16)

    def test_finite_audio_never_wraps_and_resumes_at_audible_sample(self):
        with patch('metronome.sd.RawOutputStream', side_effect=lambda **kwargs: Mock(time=0.)):
            m = Metronome()
            self.addCleanup(m.stop)
            m.start_loop(replace(self.plan, repeats=1, count_in=False))
            timing = SimpleNamespace(outputBufferDacTime=2.)
            m.fill_audio(bytearray(200), 100, timing, None)
            m.stream.time = 3.5
            m.pause()
            self.assertEqual(m.position(), (1, 3, 0))
            m.resume()
            self.assertEqual(m.cursor, 72000)
            m.cursor = m.pattern.frames-10
            out = bytearray([1]*600)
            m.fill_audio(out, 300, timing, None)
            self.assertFalse(any(out[20:]))
            m.stream.time = 4.6
            self.assertIsNone(m.position())
            self.assertTrue(m.loop_finished)
            self.assertFalse(m.running)
            m.stop()
            self.assertFalse(m.loop_finished)


class RecordingTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.library = RecordingLibrary(self.root)
        self.plan = LoopPlan(Clip(1, 'chords', 3, 6), 60)

    def capture(self, plan, device):
        with patch('practice_recordings.input_device', return_value='模拟设备'), \
                patch('practice_recordings._desktop_input', side_effect=device):
            job = self.library.capture('win', plan)
            job.start()
            self.assertTrue(job.done.wait(2))
            job.close()
            return job

    def take(self, plan):
        job = self.capture(plan, lambda stop, emit: emit(bytes(RATE)))
        take = job.result()
        self.assertEqual(take.seconds, .5)
        self.assertEqual(take.device, '模拟设备')
        self.library.save(take)
        return take

    def test_reopen_export_delete_and_reminder_are_independent(self):
        first, second = self.take(self.plan), self.take(self.plan)
        self.library.remember(self.plan, '第四拍')
        lib = RecordingLibrary(self.root)
        self.assertCountEqual(lib.takes(self.plan.clip), [first, second])
        export = lib.export(first, self.root / 'exports')
        self.assertEqual(export.read_bytes(), first.path.read_bytes())
        with wave.open(str(export), 'rb') as audio:
            self.assertEqual((audio.getnchannels(), audio.getframerate(), audio.getnframes()), (1, RATE, RATE//2))
        lib.delete(first)
        self.assertEqual(lib.takes(), [second])
        self.assertFalse(first.path.exists())
        self.assertTrue(export.exists())
        self.assertEqual(lib.reminder(Clip.whole(1, 'chords')), (self.plan, '第四拍'))
        self.assertIsNone(lib.reminder(Clip.whole(2, 'chords')))
        lib.forget(self.plan.clip)
        self.assertIsNone(lib.reminder(self.plan.clip))

    def test_only_same_content_and_same_speed_are_comparable(self):
        a = self.take(self.plan)
        b = self.take(replace(self.plan, repeats=1))
        self.assertTrue(a.comparable(b))
        for fields in (dict(bpm=65), dict(step=5), dict(clip=Clip(2, 'chords', 3, 6)),
                       dict(clip=Clip(1, 'chords', 2, 5))):
            self.assertFalse(a.comparable(self.take(replace(self.plan, **fields))))

    def test_denied_input_or_empty_stream_leaves_no_files(self):
        for device in (PermissionError(), lambda *_: None):
            job = self.capture(self.plan, device)
            self.assertTrue(job.error)
            self.assertIsNone(job.result())
            self.assertFalse(job.path.exists())
        self.assertEqual(self.library.takes(), [])

    def test_draft_is_private_until_saved_and_discard_closes_device(self):
        closed = []
        def device(stop, emit):
            emit(bytes(2400))
            stop.wait(2)
            closed.append(True)
        with patch('practice_recordings.input_device', return_value='模拟设备'), \
                patch('practice_recordings._desktop_input', side_effect=device):
            job = self.library.capture('win', self.plan)
            job.start()
            self.assertTrue(job.ready.wait(2))
            self.assertEqual(self.library.takes(), [])
            job.close(discard=True)
        self.assertTrue(closed)
        self.assertFalse(job.thread.is_alive())
        self.assertFalse(job.path.exists())
