from array import array
from pathlib import Path
import tempfile
import unittest
import wave

from guitar_audio import SAMPLES, RATE, chord_notes, render_chord
from guitar_guides import chord_catalog


class GuitarAudioTests(unittest.TestCase):
    def test_catalog_pitch_and_muting(self):
        for chord in chord_catalog():
            for pos in chord['positions']:
                notes = chord_notes('', pos)
                self.assertEqual([m for _, m in notes], pos['midi'])
                self.assertEqual([s for s, _ in notes], [6-i for i, f in enumerate(pos['frets']) if f >= 0])
                self.assertTrue(all(40 <= note <= 79 for _, note in notes))

    def test_files(self):
        for name in (*range(40, 80), 'pinch', 'compare'):
            with wave.open(str(SAMPLES / f'{name}.wav')) as f:
                self.assertEqual((f.getframerate(), f.getsampwidth(), f.getnchannels()), (RATE, 2, 1))
                self.assertGreater(f.getnframes(), RATE)
                self.assertGreater(max(array('h', f.readframes(RATE))), 1000)

    def test_preview_mix(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'preview.wav'
            for separate in (True, False):
                gap, length = render_chord(path, chord_notes('Em'), separate)
                self.assertAlmostEqual(gap, .53 if separate else .027)
                with wave.open(str(path)) as f:
                    self.assertEqual(f.getnframes(), round(length*RATE))
                    self.assertLessEqual(max(map(abs, array('h', f.readframes(f.getnframes())))), 26000)
