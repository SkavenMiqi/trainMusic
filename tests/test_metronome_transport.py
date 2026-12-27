"""Playback position without hardware or real-time sleeps."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from metronome import Metronome


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.metro = Metronome()
        self.metro.count_in = True
        self.metro.division = 2
        self.clock = self._patch('metronome.monotonic', return_value=0.)
        self._patch('metronome.sd.query_devices', return_value={'default_samplerate': 48000})
        self.stream = self._patch('metronome.sd.RawOutputStream', side_effect=lambda **_: Mock(time=0.))
        self.addCleanup(self.metro.stop)

    def _patch(self, name, **kwargs):
        context = patch(name, **kwargs)
        self.addCleanup(context.stop)
        return context.start()

    def advance(self, seconds):
        self.metro.fill_audio(bytearray(512), 256, SimpleNamespace(outputBufferDacTime=1.), None)
        self.metro.stream.time = 1. + seconds

    def test_resume_honors_audible_offset_and_only_counts_in_once(self):
        m = self.metro
        m.start()
        self.advance(2.75)
        self.assertEqual(m.position(), (0, 2, 1))
        previous = m.stream
        m.pause()
        previous.close.assert_called_once()
        self.assertTrue(m.paused)
        self.assertEqual(m.position(), (0, 2, 1))
        m.resume()
        m.resume()
        self.assertEqual(self.stream.call_count, 2)
        self.assertEqual(m.cursor, 132000)
        self.advance(1.5)
        self.assertEqual(m.position(), (1, 0, 0))
        m.pause()
        m.set_bpm(120)
        self.assertFalse(m.running)
        m.resume()
        self.assertEqual(m.cursor, 6000)
        self.advance(.25)
        self.assertEqual(m.position(), (1, 0, 1))
        m.stop()
        self.assertIsNone(m.position())
        m.resume()
        self.assertEqual(m.position(), (0, 0, 0))

    def test_live_tempo_change_keeps_bar_and_subdivision(self):
        m = self.metro
        m.start()
        self.advance(10.75)
        before = m.position()
        self.assertEqual(before, (2, 2, 1))
        m.set_bpm(120)
        self.assertEqual(m.position(), before)
        self.assertEqual(m.cursor, 66000)
        self.advance(.25)
        self.assertEqual(m.position(), (2, 3, 0))
        m.pause()
        m.set_signature('3/4')
        self.assertIsNone(m.position())

    def test_silent_fallback_can_pause_and_resume(self):
        import sounddevice as sd
        self.stream.side_effect = sd.PortAudioError('no output')
        m = self.metro
        m.start()
        self.assertTrue(m.audio_error)
        self.clock.return_value = 4.8
        m.pause()
        self.clock.return_value = 23.
        self.assertEqual(m.position(), (1, 0, 1))
        m.resume()
        self.clock.return_value = 23.4
        self.assertEqual(m.position(), (1, 1, 0))
