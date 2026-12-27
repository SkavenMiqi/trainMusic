"""Offline electric guitar samples. String indices run from low E to high E."""
from array import array
from functools import lru_cache
from pathlib import Path
import sys
import wave

from guitar_guides import CHORDS

SAMPLES = Path(__file__).parent / 'assets' / 'guitar' / 'audio'
RATE = 24000
OPEN = (40, 45, 50, 55, 59, 64)


def chord_notes(name, position=None):
    frets = position['frets'] if position else CHORDS[name][0]
    offset = position['baseFret'] - 1 if position else 0
    return tuple((6-i, OPEN[i] + fret + (offset if fret else 0))
                 for i, fret in enumerate(frets) if fret >= 0)


@lru_cache(maxsize=16)
def _sample(midi):
    with wave.open(str(SAMPLES / f'{midi}.wav')) as src:
        samples = array('h', src.readframes(src.getnframes()))
    if sys.byteorder != 'little':
        samples.byteswap()
    return samples


def render_chord(path, notes, separate):
    gap = int(RATE * (.53 if separate else .027))
    duration = int(RATE * (.76 if separate else 2))
    mix = [0] * (gap * (len(notes)-1) + duration)
    for i, (_, midi) in enumerate(notes):
        start = i * gap
        sample = _sample(midi)
        for j, value in enumerate(sample[:duration]):
            if separate and j >= duration-4800:
                value = int(value * (duration-j) / 4800)
            mix[start+j] += value
    gain = min(.9 if separate else 1.2/len(notes)**.5, 26000/max(1, max(mix), -min(mix)))
    pcm = array('h', (int(v*gain) for v in mix))
    if sys.byteorder != 'little':
        pcm.byteswap()
    with wave.open(str(path), 'wb') as dest:
        dest.setparams((1, 2, RATE, 0, 'NONE', 'NONE'))
        dest.writeframes(pcm.tobytes())
    return gap / RATE, len(pcm) / RATE
