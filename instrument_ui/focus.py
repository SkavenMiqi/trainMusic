"""Window-filling practice view with the same audio clock as the home task."""
from dataclasses import replace
import json
from pathlib import Path

from kivy.core.window import Keyboard, Window
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.utils import platform

from practice_loops import Clip, LoopPlan
from practice_recordings import RATE
from . import theme
from .controls import InstrumentPanel, MechanicalButton
from .exercise_swap_ui import BeatLights
from .guitar_diagram import GuitarDiagram


def _label(text='', size=14, color=theme.TEXT_PRIMARY, **kwargs):
    widget = Label(text=text, color=color, font_size=dp(size), halign='center',
                   valign='middle', shorten=True, max_lines=1, **kwargs)
    widget.bind(size=widget.setter('text_size'))
    return widget


def _button(text, callback, color=theme.TEXT_PRIMARY, **kwargs):
    widget = MechanicalButton(text=text, font_size=dp(14), bold=True,
                              color=color, glow_color=color, **kwargs)
    widget.bind(on_release=lambda *_: callback())
    return widget


def _row(height, *items):
    row = BoxLayout(size_hint_y=None, height=dp(height), spacing=dp(6))
    for item in items:
        row.add_widget(item)
    return row


def _orientation(focus):
    # Other screens are designed for portrait. Allow rotation only while reading the tab.
    if platform == 'android':
        from android.runnable import run_on_ui_thread

        @run_on_ui_thread
        def apply():
            from jnius import autoclass
            info = autoclass('android.content.pm.ActivityInfo')
            activity = autoclass('org.kivy.android.PythonActivity').mActivity
            activity.setRequestedOrientation(info.SCREEN_ORIENTATION_USER if focus
                                             else info.SCREEN_ORIENTATION_PORTRAIT)
        apply()


class FocusView(ModalView):
    def __init__(self, app, key, lesson):
        super().__init__(background='', background_color=theme.CHASSIS, auto_dismiss=False)
        self.app, self.key = app, key
        self.whole = Clip.whole(app.daily_plan.stage, key)
        self.loop = self.child_dialog = None
        self.finished = self.record_started = False
        self.grade_message = ''
        self.saved_marker = app.recordings.reminder(self.whole)
        self.bindings_path = Path(app.user_data_dir) / 'focus-keys.json'
        self.shortcuts = read_shortcuts(self.bindings_path)
        self.keys_dialog = None
        self.held = set()
        self.panel = InstrumentPanel()
        self.add_widget(self.panel)
        title = _label(app.daily_plan.lesson(key).title, 17, bold=True)
        self.header = _row(44, _button('按键', self.open_keys, size_hint_x=None, width=dp(62)),
                           title, _button('返回', self.leave, theme.VFD_BLUE, size_hint_x=None, width=dp(62)))
        self.panel.add_widget(self.header)
        self.phase = _label(color=theme.VFD_ORANGE, size_hint_y=None, height=dp(28))
        self.panel.add_widget(self.phase)
        self.loop_key = _button('选段循环', self.open_loop, theme.VFD_CYAN)
        self.whole_key = _button('回整句', self.return_whole)
        self.record_key = _button('录音回听', self.record_action, theme.VFD_ORANGE)
        self.grade_key = _button('自检', self.grade)
        self.lab_key = _button('测单音', self.open_lab, theme.VFD_CYAN)
        self.tools = _row(40, self.loop_key, self.whole_key, self.record_key, self.lab_key, self.grade_key)
        self.panel.add_widget(self.tools)
        self.sheet = GuitarDiagram(key, lesson=lesson, expanded=True)
        self.panel.add_widget(self.sheet)
        self.cue = _label(color=theme.VFD_CYAN, bold=True, size_hint_y=None)
        self.panel.add_widget(self.cue)
        self.lights = BeatLights()
        self.lights.size_hint_y = None
        self.panel.add_widget(self.lights)
        self.tempo = _label(size=20, color=theme.VFD_CYAN, bold=True)
        self.slower = _button('- 1', lambda: self.adjust(-1), size_hint_x=None)
        self.faster = _button('+ 1', lambda: self.adjust(1), size_hint_x=None)
        self.speed = _row(50, self.slower, self.tempo, self.faster)
        self.play = _button('', self.toggle, theme.VFD_ORANGE, kind='command')
        self.timer = _button('', app.toggle_timer, theme.VFD_BLUE, kind='system')
        self.transport = _row(50, self.play, self.timer)
        self.controls = BoxLayout(size_hint_y=None, spacing=dp(8))
        self.controls.add_widget(self.speed)
        self.controls.add_widget(self.transport)
        self.panel.add_widget(self.controls)
        self.panel.bind(size=self.fit)
        self.fit()
        layout = app.shell.safe_area.layout
        layout.bind(padding=self.insets)
        self.insets(layout, layout.padding)

    def insets(self, _, padding):
        self.padding = list(padding)

    def fit(self, *_):
        narrow = self.panel.width < dp(520)
        short = self.panel.height < dp(440)
        self.panel.padding = dp(6 if short else 12)
        self.panel.spacing = dp(2 if short else 6)
        self.phase.height = dp(21 if short else 30)
        self.tools.height = dp(34 if short else 40)
        for control in self.tools.children:
            control.font_size = dp(12 if narrow else 14)
        self.cue.height = dp(27 if short else 46)
        self.cue.font_size = min(dp(16 if short else 21), self.panel.width / 22)
        self.lights.height = dp(12 if short else 22)
        self.controls.orientation = 'vertical' if narrow else 'horizontal'
        self.controls.height = dp(108 if narrow else 50)
        self.slower.width = self.faster.width = dp(55 if narrow else 48)
        self.play.font_size = dp(16 if narrow or self.panel.width >= dp(650) else 14)

    def update(self, position, index):
        m = self.app.metronome
        if self.app.recorder:
            self.poll_capture()
        if self.loop and m.loop_finished:
            m.loop_finished = False
            self.finished = True
            if self.app.recorder:
                self.finish_capture()
            elif self.loop.connect:
                self.return_whole(play=True)
                return
        point = m.loop_point
        recording = self.app.recorder is not None
        self.record_key.text = '停止录音' if recording else '录音回听'
        self.loop_key.text = '循环设置' if self.loop else '选段循环'
        self.lab_key.disabled = self.loop_key.disabled = self.grade_key.disabled = self.play.disabled = recording
        self.whole_key.disabled = recording or not self.loop
        tab = self.sheet.lesson
        compatible = m.signature == '4/4' and m.division == tab.division
        if self.loop and not (m.running or m.paused):
            index = ((self.loop.clip.last if self.finished else self.loop.clip.first)-1) * tab.division
        if self.sheet.active != index:
            self.sheet.active = index
            self.sheet.draw()
        self.lights.update(m, position)
        bpm = point.bpm if point else self.loop.bpm if self.loop else m.bpm
        self.tempo.text = f'{bpm} BPM'
        locked = recording or bool(self.loop and (m.running or m.paused))
        self.slower.disabled = locked or min(bpm, self.loop.final_bpm if self.loop else bpm) <= 30
        self.faster.disabled = locked or max(bpm, self.loop.final_bpm if self.loop else bpm) >= 300
        self.timer.text = '暂停计时' if self.app.timer_session['active_since'] is not None else '继续计时'
        self.play.text = '暂停跟拍' if m.running else '继续跟拍' if m.paused else '开始跟拍'
        if self.finished:
            self.cue.text = f'已播放 {self.loop.repeats} 轮  ·  结果请自检'
            self.play.text = '再次循环'
        elif point and point.kind == 'rest':
            self.cue.text = f'轮间休息  ·  还剩 {self.loop.rest - point.beat} 拍'
        elif not compatible:
            self.play.text = '暂停节拍' if m.running else '切换跟谱'
            self.cue.text = f'当前 {m.signature} × {m.division}　谱例 4/4 × {tab.division}'
        elif position and position[0] == 0:
            self.cue.text = f'预备拍　{position[1]+1} / 4'
        else:
            self.cue.text = tab.caption(index or 0)
        phase = self.app.shell._warmup._phase_label.text
        status = '无音频输出' if m.running and m.audio_error else '跟拍已暂停' if m.paused else '4/4 拍'
        self.phase.text = f'{phase}    ·    {status if compatible else "自由节拍"}'
        if self.loop:
            progress = f'第 {point.iteration}/{self.loop.repeats} 轮' if point else f'{self.loop.repeats} 轮'
            self.phase.text = f'{self.loop.clip.label}  ·  {progress}'
            if m.audio_error and m.running:
                self.phase.text += '  ·  无音频输出'
        elif self.saved_marker and not m.running:
            self.phase.text = '已有卡点  ·  点「选段循环」可载入'
        if self.grade_message and not m.running:
            self.phase.text = self.grade_message
        if recording:
            capture = self.app.recorder
            minutes, seconds = divmod(capture.frames // RATE, 60)
            self.phase.text = f'● 录音 {minutes:02d}:{seconds:02d}  ·  {capture.device}' if self.record_started else '正在打开麦克风…'

    def show_child(self, dialog):
        self.child_dialog = dialog
        dialog.bind(on_dismiss=lambda *_: setattr(self, 'child_dialog', None))
        dialog.open(animation=False)

    def open_loop(self):
        from .studio import LoopEditor
        self.show_child(LoopEditor(self))

    def open_lab(self):
        from .lab import ListeningLab
        self.show_child(ListeningLab(self.app, self))

    def grade(self):
        from .studio import Assessment
        self.show_child(Assessment(self))

    def apply_loop(self, plan, play=False):
        m = self.app.metronome
        m.stop()
        m.set_signature('4/4')
        m.division = self.whole.division
        self.loop, self.finished = plan, False
        self.grade_message = ''
        self.sheet.selection = (plan.clip.first, plan.clip.last) if plan else None
        self.sheet.draw()
        if play:
            self.toggle()
        else:
            self.app.refresh_metronome()

    def return_whole(self, play=None):
        self.apply_loop(None, self.app.metronome.running if play is None else play)

    def recording_plan(self):
        m = self.app.metronome
        return self.loop or LoopPlan(self.whole, m.bpm, repeats=1, count_in=m.count_in)

    def record_action(self, message=''):
        if self.app.recorder:
            self.finish_capture()
            return
        from .studio import TakeBrowser
        self.show_child(TakeBrowser(self.app, self, message))

    def begin_capture(self):
        app = self.app
        if app.recorder or app.draft or app.focus_view is not self:
            return
        if app.tuner or app.page_coach.panel:
            self.record_action('请先关闭调音器或语音提问。')
            return
        if app.listening:
            app.listening.stop()
        app.metronome.stop()
        self.record_started = False
        try:
            app.recorder = app.recordings.capture(platform, self.recording_plan())
            app.recorder.start()
        except (OSError, RuntimeError):
            app.recorder = None
            self.record_action('无法启动录音，请检查设备和存储空间。')

    def poll_capture(self):
        capture = self.app.recorder
        if capture.done.is_set():
            self.finish_capture()
        elif self.record_started and not (self.app.metronome.running or self.app.metronome.loop_finished):
            self.finish_capture()
        elif not self.record_started and capture.ready.is_set() and not capture.stop.is_set():
            self.record_started = True
            self.start_playback()

    def finish_capture(self, review=True):
        capture = self.app.recorder
        if not capture:
            return
        point = self.app.metronome.loop_point
        if point and point.iteration < capture.plan.repeats:
            capture.plan = replace(capture.plan, repeats=point.iteration)
        self.app.metronome.stop()
        capture.close()
        if not capture.done.is_set():
            return
        self.app.recorder = None
        self.app.draft = capture.result()
        if review:
            self.record_action(capture.error or '录音已停止，试听后请保存或丢弃。')

    def start_playback(self):
        self.grade_message = ''
        self.finished = False
        if self.loop:
            self.app.metronome.start_loop(self.loop)
        else:
            self.app.start_exercise_beat(self.key, self.app.metronome.bpm)

    def toggle(self):
        if self.app.recorder:
            return
        self.grade_message = ''
        if self.app.metronome.running:
            self.app.toggle_metronome()
        elif self.loop and self.app.metronome.paused:
            self.app.metronome.resume()
        else:
            self.start_playback()

    def adjust(self, delta):
        if self.app.recorder or (self.slower if delta < 0 else self.faster).disabled:
            return
        if self.loop:
            self.loop = replace(self.loop, bpm=self.loop.bpm + delta)
            self.finished = False
        else:
            self.app.shell._warmup.set_bpm(self.app.metronome.bpm + delta)
        self.app.refresh_metronome()

    def leave(self):
        if self.app.recorder:
            self.finish_capture()
            return
        self.dismiss(animation=False)

    def on_open(self):
        Window.bind(on_key_up=self.release_key, focus=self.clear_keys)
        _orientation(True)

    def on_dismiss(self):
        if self.app.recorder:
            self.finish_capture(review=False)
        if self.loop:
            self.app.metronome.stop()
        if self.child_dialog:
            self.child_dialog.dismiss(animation=False)
        Window.unbind(on_key_up=self.release_key, focus=self.clear_keys)
        if self.keys_dialog:
            self.keys_dialog.dismiss(animation=False)
        self.app.shell.safe_area.layout.unbind(padding=self.insets)
        self.app.focus_view = None
        _orientation(False)

    def open_keys(self):
        if not self.keys_dialog:
            self.keys_dialog = KeyBindings(self)
            self.keys_dialog.open(animation=False)

    def release_key(self, window, key, *_):
        self.held.discard(key)

    def clear_keys(self, *_):
        self.held.clear()

    def _handle_keyboard(self, window, key, scancode=None, text=None, modifiers=None):
        if window.children[0] is not self or _modified(modifiers):
            return False
        action = DEFAULT_KEYS.get(key) or self.shortcuts.get(key)
        if not action:
            return False
        if action == 'play':
            if key in self.held:
                return True
            self.held.add(key)
        {'play': self.toggle, 'back': self.leave, 'slower': lambda: self.adjust(-1),
         'faster': lambda: self.adjust(1)}[action]()
        return True


DEFAULT_KEYS = {32: 'play', 27: 'back', 276: 'slower', 274: 'slower', 275: 'faster', 273: 'faster'}
KEY_NAMES = {code: name.upper() for name, code in Keyboard.keycodes.items()
             if code not in DEFAULT_KEYS and (len(name) == 1 or name in
                 ('enter', 'pageup', 'pagedown', 'home', 'end', 'insert', 'tab') or
                 (name.startswith('f') and name[1:].isdigit()))}
COMMANDS = {'play': '跟拍 · 空格', 'slower': '减速 · 左 / 下', 'faster': '加速 · 右 / 上', 'back': '返回 · Esc'}


def _modified(modifiers):
    return bool({'ctrl', 'alt', 'meta', 'super'} & set(modifiers or ()))


def read_shortcuts(path):
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(saved, dict):
            return {code: action for action, code in saved.items()
                    if action in COMMANDS and type(code) is int and code in KEY_NAMES}
    except (OSError, ValueError):
        pass
    return {}


class KeyBindings(ModalView):
    """Learn an extra keyboard or pedal shortcut without changing system defaults."""
    def __init__(self, focus):
        super().__init__(background='', background_color=(0, 0, 0, 0), auto_dismiss=False)
        self.owner = focus
        self.pending = None
        self.mapping = {action: code for code, action in focus.shortcuts.items()}
        self.keys = {}
        box = InstrumentPanel(size_hint=(.95, .98), size_hint_max=(dp(410), dp(336)),
                              padding=dp(10), spacing=dp(5))
        self.add_widget(box)
        self.message = _label('点右侧按键，再按键盘或踩脚踏开关', 13, theme.VFD_CYAN)
        box.add_widget(self.message)
        for action, caption in COMMANDS.items():
            self.keys[action] = _button('', lambda a=action: self.choose(a))
            line = _row(44, _label(caption), self.keys[action])
            line.size_hint_y = 1
            box.add_widget(line)
        box.add_widget(_row(44, _button('重置', self.reset), _button('取消', self.dismiss),
                            _button('保存', self.save, theme.VFD_ORANGE)))
        self.choose(None)

    def choose(self, action):
        self.pending = action
        for name, btn in self.keys.items():
            btn.text = '等待输入…' if name == action else KEY_NAMES.get(self.mapping.get(name), '添加按键')
            btn.latched = name == action

    def reset(self):
        self.mapping.clear()
        self.choose(None)
        self.message.text = '保存后仅保留默认按键'

    def _handle_keyboard(self, window, key, scancode=None, text=None, modifiers=None):
        if key == 27:
            self.dismiss(animation=False)
        elif self.pending:
            if key not in KEY_NAMES or _modified(modifiers):
                self.message.text = '请换用未占用的单键，例如 PageUp'
            elif key in self.mapping.values() and self.mapping.get(self.pending) != key:
                self.message.text = '此键已分配给其他操作，请换一个键'
            else:
                self.mapping[self.pending] = key
                self.choose(None)
                self.message.text = '已分配，点保存生效'
        return True

    def save(self):
        try:
            self.owner.bindings_path.write_text(json.dumps(self.mapping), encoding='utf-8')
        except OSError:
            self.message.text = '无法保存按键，请检查目录权限'
            return
        self.owner.shortcuts = {code: action for action, code in self.mapping.items()}
        self.dismiss(animation=False)

    def on_dismiss(self):
        self.owner.keys_dialog = None
