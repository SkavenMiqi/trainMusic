from array import array
from math import log2, sqrt
from statistics import median
from threading import Event, Thread


TUNINGS = {'标准 EADGBE': (40, 45, 50, 55, 59, 64),
           'Drop D': (38, 45, 50, 55, 59, 64),
           '降半音': (39, 44, 49, 54, 58, 63)}
NOTES = ('C', 'C♯', 'D', 'E♭', 'E', 'F', 'F♯', 'G', 'A♭', 'A', 'B♭', 'B')
RATE = 8000


def note_name(midi):
    return f'{NOTES[midi % 12]}{midi // 12 - 1}'


def frequency(midi):
    return 440 * 2 ** ((midi - 69) / 12)


def cents(hz, target):
    return 1200 * log2(hz / frequency(target))


def detect_pitch(samples, rate=RATE):
    """YIN: find the first strong period, then refine it between sample offsets."""
    limit = rate // 60
    count = len(samples) - limit
    if count < limit or sqrt(sum(x * x for x in samples) / len(samples)) < 120:
        return None
    comparison = samples[:count]
    values = [1.0]
    running = 0.0
    for lag in range(1, limit + 1):
        distance = sum((a - b) ** 2 for a, b in zip(comparison, samples[lag:lag + count]))
        running += distance
        values.append(distance * lag / running if running else 1.0)
    low = max(2, rate // 500)
    for lag in range(low, limit - 1):
        if values[lag] < .17 and values[lag] <= values[lag - 1] and values[lag] <= values[lag + 1]:
            a, b, c = values[lag - 1:lag + 2]
            curvature = a - 2 * b + c
            return rate / (lag + .5 * (a - c) / curvature if curvature else lag)
    return None


def downsample(samples, factor):
    return [sum(samples[i:i + factor]) // factor for i in range(0, len(samples) - factor + 1, factor)]


def android_capture(stop, emit, *, raw=False):
    from jnius import autoclass

    record = autoclass('android.media.AudioRecord')
    byte_buffer = autoclass('java.nio.ByteBuffer')
    order = autoclass('java.nio.ByteOrder')
    sample_rate = 48000
    minimum = record.getMinBufferSize(sample_rate, 16, 2)
    audio = record(1, sample_rate, 16, 2, max(8192, minimum))
    try:
        if audio.getState() != 1:
            raise RuntimeError('AudioRecord not initialized')
        audio.startRecording()
        if audio.getRecordingState() != 3:
            raise RuntimeError('AudioRecord did not start')
        needed = 3072
        buffer = byte_buffer.allocateDirect(needed * 2)
        buffer.order(order.nativeOrder())
        pending = []
        while not stop.is_set():
            size = audio.read(buffer, needed * 2)
            if size < 0:
                raise RuntimeError('AudioRecord read failed')
            if raw:
                emit(array('h', (buffer.getShort(i) for i in range(0, size, 2))).tobytes())
                continue
            pending.extend(buffer.getShort(i) for i in range(0, size, 2))
            if len(pending) >= needed:
                emit(downsample(pending[:needed], 6))
                pending = pending[needed:]
    finally:
        try:
            if audio.getRecordingState() == 3:
                audio.stop()
        finally:
            audio.release()


def desktop_capture(stop, emit):
    import sounddevice as sd

    with sd.RawInputStream(samplerate=48000, channels=1, dtype='int16', blocksize=3072) as stream:
        while not stop.is_set():
            data, _ = stream.read(3072)
            samples = array('h')
            samples.frombytes(bytes(data))
            emit(downsample(samples, 6))


class MicrophoneTuner:
    def __init__(self, platform, publish):
        self.platform = platform
        self.publish = publish
        self.stop = Event()

    def start(self):
        self.thread = Thread(target=self.capture, daemon=True)
        self.thread.start()

    def capture(self):
        recent = []

        def emit(samples):
            if self.stop.is_set():
                return
            hz = detect_pitch(samples)
            if hz is None:
                recent.clear()
            else:
                if recent and abs(log2(hz / recent[-1])) > .075:
                    recent.clear()
                recent.append(hz)
                del recent[:-3]
            self.publish(median(recent) if recent else None, None)

        try:
            (android_capture if self.platform == 'android' else desktop_capture)(self.stop, emit)
        except Exception:
            if not self.stop.is_set():
                self.publish(None, '无法打开麦克风。请检查录音权限和输入设备。')

    def close(self):
        self.stop.set()
        if hasattr(self, 'thread'):
            self.thread.join(timeout=1)
