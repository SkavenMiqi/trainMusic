"""Local, opt-in WAV takes and practice reminders. No network or scoring."""
from dataclasses import asdict, dataclass
from datetime import datetime
import json
from pathlib import Path
from shutil import copyfileobj
from threading import Event, Thread
from uuid import uuid4
import wave

from practice_loops import Clip, LoopPlan

RATE = 48000
MAX_SECONDS = 360


def input_device(platform):
    if platform == 'android':
        return 'Android 系统默认麦克风'
    try:
        import sounddevice as sd
        return sd.query_devices(kind='input')['name']
    except Exception:
        return '未找到可用输入设备'


def _desktop_input(stop, emit):
    import sounddevice as sd
    with sd.RawInputStream(samplerate=RATE, channels=1, dtype='int16', blocksize=2048) as stream:
        while not stop.is_set():
            data, overflow = stream.read(2048)
            if overflow:
                raise OSError('input overflow')
            emit(bytes(data))


def _plan(data):
    return LoopPlan(**{**data, 'clip': Clip(**data['clip'])})


@dataclass(frozen=True)
class Take:
    path: Path
    plan: LoopPlan
    created: str
    seconds: float
    device: str

    @property
    def speed(self):
        end = self.plan.final_bpm
        return str(self.plan.bpm) if end == self.plan.bpm else f'{self.plan.bpm}→{end}'

    @property
    def caption(self):
        return f'{self.created[5:]}  ·  {self.speed} BPM  ·  {self.seconds:.1f} 秒'

    def comparable(self, other):
        a, b = self.plan, other.plan
        return (a.clip == b.clip and a.bpm == b.bpm and a.final_bpm == b.final_bpm
                and (a.bpm == a.final_bpm or a.step == b.step))


class Capture:
    def __init__(self, root, platform, plan):
        self.path = root / (uuid4().hex + '.wav')
        self.device = input_device(platform)
        self.platform, self.plan = platform, plan
        self.created = datetime.now().isoformat(sep=' ', timespec='seconds')
        self.stop, self.ready, self.done = Event(), Event(), Event()
        self.error = ''
        self.frames = 0
        self.discard = False
        self.thread = Thread(target=self._record, daemon=True)

    def start(self):
        self.thread.start()

    def _record(self):
        try:
            with wave.open(str(self.path), 'wb') as file:
                file.setparams((1, 2, RATE, 0, 'NONE', ''))

                def write(data):
                    count = min(len(data)//2, MAX_SECONDS*RATE - self.frames)
                    if count > 0:
                        file.writeframesraw(data[:count*2])
                        self.frames += count
                        self.ready.set()
                    if self.frames >= MAX_SECONDS*RATE:
                        self.stop.set()

                if self.platform == 'android':
                    from tuner import android_capture
                    android_capture(self.stop, write, raw=True)
                else:
                    _desktop_input(self.stop, write)
                if not self.frames:
                    self.error = '没有收到声音数据，请检查输入设备。'
        except Exception:
            self.error = '录音中断，请检查麦克风、系统权限和设备占用。'
        finally:
            self.done.set()
            if self.discard or self.error:
                self.path.unlink(missing_ok=True)

    def close(self, discard=False):
        self.discard = discard
        self.stop.set()
        self.thread.join(timeout=1)
        if self.done.is_set() and discard:
            self.path.unlink(missing_ok=True)

    def result(self):
        if self.done.is_set() and not (self.error or self.discard):
            return Take(self.path, self.plan, self.created, self.frames / RATE, self.device)


def _save_json(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    tmp.replace(path)


class RecordingLibrary:
    def __init__(self, user_data):
        self.root = Path(user_data) / 'recordings'

    def capture(self, platform, plan):
        self.root.mkdir(parents=True, exist_ok=True)
        return Capture(self.root, platform, plan)

    def save(self, take):
        if take.path.parent != self.root or not take.path.is_file():
            raise OSError('Missing recording')
        _save_json(take.path.with_suffix('.json'),
                   dict(plan=asdict(take.plan), created=take.created, seconds=take.seconds, device=take.device))

    def takes(self, clip=None):
        result = []
        for meta in self.root.glob('*.json'):
            path = meta.with_suffix('.wav')
            if not path.is_file():
                continue
            try:
                data = json.loads(meta.read_text(encoding='utf-8'))
                plan = _plan(data['plan'])
                if clip is None or plan.clip == clip:
                    result.append(Take(path, plan, str(data['created']), float(data['seconds']), data['device']))
            except (OSError, ValueError, IndexError, TypeError, KeyError):
                continue
        return sorted(result, key=lambda t: (t.created, t.path.stat().st_mtime_ns), reverse=True)

    def delete(self, take):
        if take.path.parent != self.root or take.path.suffix != '.wav':
            raise ValueError('录音目录不匹配。')
        take.path.unlink(missing_ok=True)
        take.path.with_suffix('.json').unlink(missing_ok=True)

    def export(self, take, directory):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / export_name(take)
        with take.path.open('rb') as source, path.open('xb') as out:
            copyfileobj(source, out)
        return path

    def _marker(self, clip):
        return self.root / f'next-{clip.stage}-{clip.key}.json'

    def remember(self, plan, note):
        self.root.mkdir(parents=True, exist_ok=True)
        _save_json(self._marker(plan.clip), dict(plan=asdict(plan), note=note.strip()))

    def reminder(self, clip):
        try:
            data = json.loads(self._marker(clip).read_text(encoding='utf-8'))
            plan = _plan(data['plan'])
            if plan.clip.stage == clip.stage and plan.clip.key == clip.key:
                return plan, str(data['note'])
        except (OSError, ValueError, IndexError, TypeError, KeyError):
            return None

    def forget(self, clip):
        self._marker(clip).unlink(missing_ok=True)


def export_name(take):
    date = take.created.replace(' ', '_').replace(':', '')
    return f'TrainMusic_{date}_{take.plan.bpm}bpm_{uuid4().hex[:6]}.wav'


def export_android(take, complete):
    """Use the system document picker so no shared-storage permission is needed."""
    from android import activity
    from jnius import autoclass
    host = autoclass('org.kivy.android.PythonActivity').mActivity
    Intent = autoclass('android.content.Intent')
    request = 5041

    def receive(code, result, data):
        if code != request:
            return
        activity.unbind(on_activity_result=receive)
        if result != -1 or data is None:
            complete('已取消导出')
            return
        try:
            stream = host.getContentResolver().openOutputStream(data.getData())
            try:
                with take.path.open('rb') as source:
                    while block := source.read(65536):
                        stream.write(bytearray(block))
            finally:
                stream.close()
            complete('已导出 WAV 录音')
        except Exception:
            complete('无法导出，请检查保存位置。')

    intent = Intent(Intent.ACTION_CREATE_DOCUMENT)
    intent.addCategory(Intent.CATEGORY_OPENABLE)
    intent.setType('audio/wav')
    intent.putExtra(Intent.EXTRA_TITLE, export_name(take))
    activity.bind(on_activity_result=receive)
    try:
        host.startActivityForResult(intent, request)
    except Exception:
        activity.unbind(on_activity_result=receive)
        complete('无法打开保存位置。')
