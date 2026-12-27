from array import array
from dataclasses import dataclass
from math import exp, pi, sin
from time import monotonic

from kivy.utils import platform

if platform != 'android':
    import sounddevice as sd


def android_loop(pattern):
    from jnius import autoclass

    track = autoclass('android.media.AudioTrack')(3, pattern.rate, 4, 2, len(pattern.pcm), 0)
    try:
        if track.getState() == 0:
            raise RuntimeError('AudioTrack not initialized')
        data = bytearray(pattern.pcm)
        if track.write(data, 0, len(data)) != len(data) or track.setLoopPoints(0, pattern.frames, -1) != 0:
            raise RuntimeError('AudioTrack could not start looping')
        track.play()
        return track
    except Exception:
        track.release()
        raise


SIGNATURES = ('2/4', '3/4', '4/4', '5/4', '6/8', '7/8', '7/4')
DIVISIONS = {'1': '不细分', '2': '二等分', '3': '三等分', '4': '四等分'}
ACCENTS = ('普通', '重音', '静音')


@dataclass(frozen=True)
class Pattern:
    rate: int
    frames: int
    steps: tuple[int, ...]
    pcm: bytes


def render_pattern(rate, bpm, beats, division, accents, volume):
    frames_per_step = rate * 60 / (bpm * division)
    steps = tuple(round(i * frames_per_step) for i in range(beats * division))
    frames = round(len(steps) * frames_per_step)
    samples = array('h', [0]) * frames
    for i, start in enumerate(steps):
        beat, subdivision = divmod(i, division)
        accent = accents[beat]
        if accent == 2:
            continue
        frequency, level = (760, .21) if subdivision else (1760, .85) if accent else (1110, .53)
        end = steps[i + 1] if i + 1 < len(steps) else frames
        for sample in range(min(round(rate * .025), end - start)):
            t = sample / rate
            samples[start + sample] = int(32767 * volume * level * sin(2 * pi * frequency * t) * exp(-t * 230))
    return Pattern(rate, frames, steps, samples.tobytes())


class Metronome:
    def __init__(self):
        self.bpm = 60
        self.signature = '4/4'
        self.division = 1
        self.accents = [1, 0, 0, 0]
        self.volume = .65
        self.count_in = False
        self.running = False
        self.audio_error = False
        self.stream = None
        self.track = None
        self.taps = []
        self.pattern = None

    @property
    def beats(self):
        return int(self.signature[0])

    def tap(self, now=None):
        now = monotonic() if now is None else now
        if self.taps and now - self.taps[-1] > 2.5:
            self.taps.clear()
        if self.taps and now - self.taps[-1] < .15:
            return
        self.taps = (self.taps + [now])[-5:]
        if len(self.taps) >= 2:
            self.set_bpm(round(60 * (len(self.taps) - 1) / (now - self.taps[0])))

    def set_bpm(self, bpm):
        bpm = max(30, min(300, bpm))
        if bpm != self.bpm:
            self.bpm = bpm
            self.restart()

    def set_signature(self, signature):
        if self.signature != signature:
            self.signature = signature
            self.accents = [1] + [0] * (self.beats - 1)
            if signature in ('6/8', '7/8'):
                self.accents[3] = 1
            if signature == '7/8':
                self.accents[5] = 1
            self.restart()

    def restart(self):
        if self.running:
            self.start(with_count_in=False)

    def start(self, *, with_count_in=True):
        self.stop()
        self.counting_in = with_count_in and self.count_in
        self.audio_error = False
        self.audio_start = None
        self.cursor = 0
        self.visual_start = monotonic()
        rate = 48000
        if platform != 'android':
            try:
                rate = round(sd.query_devices(kind='output')['default_samplerate'])
            except sd.PortAudioError:
                self.audio_error = True
        self.pattern = render_pattern(rate, self.bpm, self.beats, self.division, self.accents, self.volume)
        if platform == 'android':
            try:
                self.track = android_loop(self.pattern)
                self.visual_start = monotonic()
            except Exception:
                self.audio_error = True
        elif not self.audio_error:
            try:
                self.stream = sd.RawOutputStream(samplerate=rate, channels=1, dtype='int16',
                                                 latency='low', callback=self.fill_audio)
                self.stream.start()
            except sd.PortAudioError:
                self.stop()
                self.audio_error = True
        self.running = True

    def fill_audio(self, out, frames, timing, _status):
        if self.audio_start is None:
            self.audio_start = timing.outputBufferDacTime
        pattern = self.pattern
        written = 0
        while written < frames:
            count = min(frames - written, pattern.frames - self.cursor)
            out[2 * written:2 * (written + count)] = pattern.pcm[2 * self.cursor:2 * (self.cursor + count)]
            self.cursor = (self.cursor + count) % pattern.frames
            written += count

    def position(self):
        if not self.running or (self.stream and self.audio_start is None):
            return None
        elapsed = self.stream.time - self.audio_start if self.stream else monotonic() - self.visual_start
        if elapsed < 0:
            return None
        frame = int(elapsed * self.pattern.rate)
        measure, offset = divmod(frame, self.pattern.frames)
        step = next(i for i in range(len(self.pattern.steps) - 1, -1, -1) if self.pattern.steps[i] <= offset)
        beat, subdivision = divmod(step, self.division)
        measure += 0 if self.counting_in else 1
        return measure, beat, subdivision

    def stop(self):
        self.running = False
        if self.track is not None:
            self.track.release()
            self.track = None
        if self.stream is not None:
            self.stream.close()
            self.stream = None
