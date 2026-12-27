"""Build the offline WAV bank using the source files listed in audio/LICENSE.txt."""
import subprocess
import wave
from pathlib import Path

import imageio_ffmpeg
import numpy as np

SOURCE = Path(__file__).parent / 'electric-source'
OUTPUT = SOURCE.parent.parent / 'assets/guitar/audio'
OUTPUT.mkdir(exist_ok=True)
RATE = 24000
samples = {int(p.stem[-1])*12 + 12 + {'E': 4, 'Fs': 6, 'A': 9, 'C': 0, 'Ds': 3}[p.stem[:-1]]: p
           for p in SOURCE.glob('*.wav')}


def convert(source, semitones):
    # Preserve the pick attack. Limit the bandwidth before downsampling.
    args = [imageio_ffmpeg.get_ffmpeg_exe(), '-loglevel', 'error', '-i', str(source),
            '-af', f'asetrate={round(44100*2**(semitones/12))},aresample={RATE}',
            '-f', 'f32le', '-ac', '1', '-']
    x = np.frombuffer(subprocess.check_output(args), dtype='<f4').copy()
    x[:48] *= np.linspace(0, 1, 48)
    x[-2400:] *= np.linspace(1, 0, 2400)
    return x


def save(name, x):
    with wave.open(str(OUTPUT / f'{name}.wav'), 'wb') as out:
        out.setparams((1, 2, RATE, 0, 'NONE', 'NONE'))
        out.writeframes((32767*x).astype('<i2').tobytes())


for note in range(40, 80):
    nearest = min(samples, key=lambda n: abs(n-note))
    x = convert(samples[nearest], note-nearest)[:2*RATE]
    x[-4800:] *= np.linspace(1, 0, 4800)
    x *= min(.75 / max(abs(x)), .115 / np.sqrt(np.mean(x[:RATE]**2)))
    save(note, x)
    if note == 60:
        ordinary = x.copy()

# The source is G string lowered a whole tone, fret 3 (Ab3). Our target is C4.
pinch = convert(SOURCE / 'pinch.ogg', 4)
pinch *= min(.65 / max(abs(pinch)), .075 / np.sqrt(np.mean(pinch**2)))
save('pinch', pinch)
save('compare', np.concatenate([ordinary, np.zeros(int(.28*RATE)), pinch]))
