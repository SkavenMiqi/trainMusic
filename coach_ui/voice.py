"""One-shot speech jobs. Audio never passes through the coach model client."""
from threading import Event, Thread, Timer


_INIT = """
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech
$culture = [Globalization.CultureInfo]::GetCultureInfo('zh-CN')
"""
_SYNTH = """
$speaker = [System.Speech.Synthesis.SpeechSynthesizer]::new()
$voice = $speaker.GetInstalledVoices($culture) | Where-Object Enabled | Select-Object -First 1
if (!$voice) { throw 'no zh-CN voice' }
$speaker.SelectVoice($voice.VoiceInfo.Name)
"""
_SPEAK = _INIT + _SYNTH + """
try { $speaker.Speak([Console]::In.ReadToEnd()) } finally { $speaker.Dispose() }
"""
_RECOGNIZE = _INIT + """
$engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new($culture)
try {
    $builder = [System.Speech.Recognition.GrammarBuilder]::new()
    $builder.Culture = $culture
    $phrases = [string[]]@('这个指法怎么练','讲解当前页面','训练有什么要点和步骤',
        '这个和弦怎么按','这一步怎么练','左手怎么按','右手怎么拨','怎么消除杂音',
        '有哪些常见错误','怎么自检','从头讲一遍','下一步怎么做','这次练什么')
    $builder.Append([System.Speech.Recognition.Choices]::new($phrases))
    $engine.LoadGrammar([System.Speech.Recognition.Grammar]::new($builder))
    $engine.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
    $engine.EndSilenceTimeout = [TimeSpan]::FromMilliseconds(950)
    $engine.SetInputToDefaultAudioDevice()
    [Console]::WriteLine('READY')
    $result = $engine.Recognize([TimeSpan]::FromSeconds(8))
    if ($result) { [Console]::WriteLine($result.Text) }
} finally { $engine.Dispose() }
"""


class WindowsSpeech:
    """Use the installed Chinese speech pack. A cancelled job owns no later UI updates."""

    def __init__(self):
        self.cancelled = Event()
        self.process = None

    def cancel(self):
        self.cancelled.set()
        self._terminate()

    def _terminate(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()

    def start(self, done, *, read='', ready=None):
        Thread(target=self._run, args=(done, read, ready), daemon=True).start()

    def _run(self, done, read, ready):
        import subprocess
        message = ''
        error = '请检查系统中文朗读语音和扬声器。' if read else '请检查麦克风权限和 Windows 中文语音包。'
        watchdog = Timer(300 if read else 25, self._terminate)
        try:
            # Only constant scripts are executed. The answer is plain UTF-8 on stdin.
            with subprocess.Popen(
                    ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
                     _SPEAK if read else _RECOGNIZE],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW) as process:
                self.process = process
                if self.cancelled.is_set():
                    self._terminate()
                    return
                watchdog.start()
                if read:
                    process.communicate(read.encode('utf-8'))
                else:
                    if process.stdout.readline().strip() == b'READY' and ready:
                        ready()
                    message = process.stdout.read().decode('utf-8').strip()
                if process.wait() == 0:
                    error = '' if message or read else '没听清，请再试一次或打字提问。'
        except (OSError, UnicodeError, subprocess.SubprocessError):
            pass
        finally:
            watchdog.cancel()
            self.process = None
        if not self.cancelled.is_set():
            done(message, error)


class AndroidSpeech:
    """Use Android's installed speech input activity, preferring offline recognition."""
    request_code = 7281

    def start(self, done):
        self.done = done
        self.binding = None
        try:
            from android import activity
            from jnius import autoclass
            intent = autoclass('android.content.Intent')('android.speech.action.RECOGNIZE_SPEECH')
            intent.putExtra('android.speech.extra.LANGUAGE_MODEL', 'free_form')
            intent.putExtra('android.speech.extra.LANGUAGE', 'zh-CN')
            intent.putExtra('android.speech.extra.PREFER_OFFLINE', True)
            intent.putExtra('android.speech.extra.PROMPT', '请说出关于当前页面的问题')
            self.binding = self._result
            activity.bind(on_activity_result=self.binding)
            host = autoclass('org.kivy.android.PythonActivity').mActivity
            host.startActivityForResult(intent, self.request_code)
        except Exception:
            self.cancel()
            done('', '系统语音输入不可用，请检查语音服务或改用键盘。')

    def _result(self, code, status, intent):
        if code != self.request_code:
            return
        self.cancel()
        results = intent.getStringArrayListExtra('android.speech.extra.RESULTS') if status == -1 and intent else None
        words = str(results.get(0)).strip() if results and results.size() else ''
        self.done(words, '' if words else '未收到语音，请重试或打字提问。')

    def cancel(self):
        if self.binding:
            from android import activity
            activity.unbind(on_activity_result=self.binding)
            self.binding = None
