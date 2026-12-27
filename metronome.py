from array import array
from dataclasses import dataclass
from math import exp, pi, sin
from time import monotonic

from kivy.utils import platform
from practice_loops import LoopPattern

if platform != 'android':
    import sounddevice as sd


def android_loop(pattern, cursor=0):
    from jnius import autoclass

    finite = isinstance(pattern, LoopPattern) or getattr(pattern, 'once', False)
    size = len(pattern.pcm) - 2 * cursor if finite else len(pattern.pcm)
    track = autoclass('android.media.AudioTrack')(3, pattern.rate, 4, 2, size, 0)
    try:
        if track.getState() == 0:
            raise RuntimeError('AudioTrack not initialized')
        data = bytearray(memoryview(pattern.pcm)[2 * cursor:])
        if not finite:
            data.extend(pattern.pcm[:2 * cursor])
        if track.write(data, 0, len(data)) != len(data) or (
                not finite and track.setLoopPoints(0, pattern.frames, -1) != 0):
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
        self.paused = False
        self._offset = 0.
        self.counting_in = False
        self.loop_point = None
        self.loop_finished = False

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
            if self.running:
                self._play(self._measures(), self.counting_in)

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
        elif self.paused:
            self.stop()

    def pause(self):
        if not self.running:
            return
        offset = self._measures()
        pattern = self.pattern
        self.stop()
        self.pattern = pattern
        self._offset = offset
        self.paused = True

    def resume(self):
        if self.paused:
            if isinstance(self.pattern, LoopPattern):
                self._output(self._offset, False, self.pattern)
            else:
                self._play(self._offset, self.counting_in)
        elif not self.running:
            self.start()

    def start(self, *, with_count_in=True):
        self._play(0., with_count_in and self.count_in)

    def start_loop(self, plan):
        self.stop()
        self.set_signature('4/4')
        self.division = plan.clip.division
        rate = 24000 if platform == 'android' else 48000
        self._output(0., False, LoopPattern(plan, rate, self.accents, self.volume, render_pattern))

    def _play(self, offset, counting_in):
        rate = 48000
        if platform != 'android':
            try:
                rate = round(sd.query_devices(kind='output')['default_samplerate'])
            except sd.PortAudioError:
                pass
        self._output(offset, counting_in,
                     render_pattern(rate, self.bpm, self.beats, self.division, self.accents, self.volume))

    def _output(self, offset, counting_in, pattern):
        self.stop()
        self.counting_in = counting_in
        self.audio_error = False
        self.audio_start = None
        self.pattern = pattern
        self.cursor = int(offset * self.pattern.frames)
        if not isinstance(pattern, LoopPattern):
            self.cursor %= self.pattern.frames
        self.visual_start = monotonic()
        if platform == 'android':
            try:
                self.track = android_loop(self.pattern, self.cursor)
                self.visual_start = monotonic()
            except Exception:
                self.audio_error = True
        else:
            try:
                self.stream = sd.RawOutputStream(samplerate=pattern.rate, channels=1, dtype='int16',
                                                 latency='low', callback=self.fill_audio)
                self.stream.start()
            except sd.PortAudioError:
                self.stop()
                self.pattern = pattern
                self.audio_error = True
        self._offset = offset
        self.running = True

    def fill_audio(self, out, frames, timing, _status):
        if self.audio_start is None:
            self.audio_start = timing.outputBufferDacTime
        pattern = self.pattern
        if isinstance(pattern, LoopPattern):
            count = min(frames, max(0, pattern.frames - self.cursor))
            out[:2*count] = bytes(pattern.pcm[2*self.cursor:2*(self.cursor+count)])
            if count < frames:
                out[2*count:] = bytes(2*(frames-count))
            self.cursor += count
            return
        written = 0
        while written < frames:
            count = min(frames - written, pattern.frames - self.cursor)
            out[2 * written:2 * (written + count)] = pattern.pcm[2 * self.cursor:2 * (self.cursor + count)]
            self.cursor = (self.cursor + count) % pattern.frames
            written += count

    def _measures(self):
        # Use the audible playhead, not the write cursor (which leads by the device latency).
        if not self.running or (self.stream and self.audio_start is None):
            return self._offset
        if self.track is not None and isinstance(self.pattern, LoopPattern):
            return self._offset + self.track.getPlaybackHeadPosition() / self.pattern.frames
        elapsed = self.stream.time - self.audio_start if self.stream else monotonic() - self.visual_start
        return self._offset + max(0., elapsed) * self.pattern.rate / self.pattern.frames

    def elapsed_beats(self):
        """Fractional beats since the count-in for a fixed-tempo pattern."""
        if not self.running or isinstance(self.pattern, LoopPattern):
            return None
        return (self._measures()-int(self.counting_in))*self.beats

    def position(self):
        if not (self.running or self.paused):
            return None
        frame = int(self._measures() * self.pattern.frames)
        if isinstance(self.pattern, LoopPattern):
            self.loop_point, position = self.pattern.at(frame)
            if self.loop_point is None:
                self.stop()
                self.loop_finished = True
            return position
        measure, offset = divmod(frame, self.pattern.frames)
        step = next(i for i in range(len(self.pattern.steps) - 1, -1, -1) if self.pattern.steps[i] <= offset)
        beat, subdivision = divmod(step, self.division)
        measure += 0 if self.counting_in else 1
        return measure, beat, subdivision

    def stop(self):
        self.running = False
        self.paused = False
        self._offset = 0.
        if self.track is not None:
            self.track.release()
            self.track = None
        if self.stream is not None:
            self.stream.close()
            self.stream = None
        self.pattern = self.loop_point = None
        self.loop_finished = False
