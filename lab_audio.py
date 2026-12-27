"""Synchronized one-shot input/output. No device opens until the user presses Start."""

from array import array
from dataclasses import dataclass
import json
from pathlib import Path
from threading import Event, Thread
from time import monotonic
from types import SimpleNamespace

from metronome import render_pattern
from practice_loops import LoopPattern
from tuner import downsample

RATE = 48000


@dataclass(frozen=True)
class Route:
    name: str
    devices: tuple | None
    output: str
    api: str

    @property
    def id(self):
        return f'{self.api}|{self.devices}|{self.name}|{self.output}'


def routes(platform):
    if platform == 'android':
        return [Route('系统麦克风', None, '系统音频输出', 'Android')]
    try:
        import sounddevice as sd

        devices, hosts = sd.query_devices(), sd.query_hostapis()
        primary = sd.default.device[0]
        items = []
        for i, device in enumerate(devices):
            if not device['max_input_channels']:
                continue
            api = hosts[device['hostapi']]
            out = api['default_output_device']
            if out < 0:
                continue
            items.append(Route(device['name'], (i, out), devices[out]['name'], api['name']))
        return sorted(items, key=lambda r: r.devices[0] != primary)
    except Exception:
        return []


class Calibration:
    def __init__(self, root):
        self.path = Path(root) / 'input-calibration.json'

    def read(self, route):
        try:
            data = json.loads(self.path.read_text(encoding='utf8'))
            if (
                route
                and data['route'] == route.id
                and 0 <= data['delay'] < 400
                and 0 <= data['noise'] <= 450
            ):
                return data
        except (ValueError, TypeError, KeyError, OSError):
            pass

    def save(self, route, values):
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(dict(values, route=route.id)), encoding='utf8')
        tmp.replace(self.path)


def pulse_track(mode, plan=None):
    if mode == '校准':
        return render_pattern(RATE, 120, 6, 1, [2, 2, 1, 1, 1, 2], 0.42).pcm
    if mode == '单音':
        return bytes(LoopPattern(plan, RATE, [1, 0, 0, 0], 0.33, render_pattern).pcm) + bytes(RATE)
    # Four count-in beats, then an unaccompanied four-second recording.
    return render_pattern(RATE, 60, 8, 1, [1, 0, 0, 0, 2, 2, 2, 2], 0.32).pcm + bytes(RATE)


class Probe:
    def __init__(self, route, pcm):
        self.route, self.pcm = route, pcm
        self.data = bytearray(len(pcm))
        self.cancelled, self.done = Event(), Event()
        self.frames = self.level = 0
        self.error = ''
        self.origin = None
        self.thread = Thread(target=self.run, daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.cancelled.set()
        self.thread.join(timeout=1.5)

    def push(self, block):
        block = bytes(block)
        offset = self.frames * 2
        end = min(len(self.data), offset + len(block))
        self.data[offset:end] = block[: end - offset]
        self.frames = end // 2
        self.level = max(map(abs, array('h', block)), default=0)

    def desktop(self):
        import sounddevice as sd

        def callback(indata, out, frames, clock, status):
            if self.origin is None:
                self.origin = monotonic() + max(0, clock.outputBufferDacTime - clock.currentTime)
            if status.input_overflow or status.output_underflow:
                self.error = '音频流有丢帧，请关闭其他音频程序再试。'
            start = self.frames * 2
            out[:] = self.pcm[start : start + frames * 2].ljust(frames * 2, b'\0')
            self.push(indata)
            if self.cancelled.is_set() or 2 * self.frames >= len(self.data):
                raise sd.CallbackStop

        with sd.RawStream(
            device=self.route.devices,
            samplerate=RATE,
            blocksize=960,
            channels=1,
            dtype='int16',
            callback=callback,
        ) as stream:
            while stream.active and not self.cancelled.wait(0.02):
                if self.frames == len(self.data) // 2:
                    break

    def android(self):
        from metronome import android_loop
        from tuner import android_capture

        pattern = SimpleNamespace(pcm=self.pcm, rate=RATE, frames=len(self.pcm) // 2, once=True)
        track = None
        stop = Event()

        def emit(block):
            nonlocal track
            if not track:
                track = android_loop(pattern)
                self.origin = monotonic()
                return
            self.push(block)
            if self.cancelled.is_set() or self.frames * 2 >= len(self.data):
                stop.set()

        try:
            android_capture(stop, emit, raw=True)
        finally:
            if track:
                track.release()

    def run(self):
        try:
            self.desktop() if self.route.devices else self.android()
            if self.frames * 2 != len(self.data):
                self.error = '音频输入中断，请重新选择设备并校准。'
        except Exception:
            self.error = '无法同时打开输入和输出。请检查权限、设备连接和 48 kHz 支持。'
        finally:
            self.done.set()

    def samples(self):
        return downsample(array('h', self.data), 6)
