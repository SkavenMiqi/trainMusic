"""Controls for a finite practice loop and private A/B listening."""
from dataclasses import replace
from pathlib import Path

from kivy.clock import Clock
from kivy.core.audio import SoundLoader
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.utils import platform

from practice_loops import LoopPlan, beat_name
from practice_recordings import export_android, input_device
from skill_progress import Skill, tempo_offer
from . import theme
from .controls import InstrumentPanel
from .focus import _button, _label, _row


CYAN, ORANGE = theme.VFD_CYAN, theme.VFD_ORANGE


def paragraph(text, color=theme.TEXT_SECONDARY, size=13):
    line = Label(text=text, font_size=dp(size), color=color, halign='left', valign='middle',
                 size_hint_y=None, height=dp(23))
    line.bind(width=lambda w, value: setattr(w, 'text_size', (max(dp(10), value), None)),
              texture_size=lambda w, value: setattr(w, 'height', max(dp(23), value[1]+dp(5))))
    return line


def entry(text='', hint='', numeric=False):
    return TextInput(text=text, hint_text=hint, multiline=False, font_size=dp(14), padding=dp(9),
                     input_filter='int' if numeric else None, background_normal='',
                     background_active='', background_color=theme.DISPLAY_GLASS,
                     foreground_color=CYAN, disabled_foreground_color=CYAN, cursor_color=CYAN)


def picker(values, index):
    return Spinner(text=values[index], values=values, font_size=dp(13),
                   background_normal='', background_color=theme.PANEL_RAISED, color=CYAN)


class StudioDialog(ModalView):
    def __init__(self, title, height=620):
        super().__init__(size_hint=(.94, .94), size_hint_max=(dp(540), dp(height)),
                         auto_dismiss=False, background='', background_color=(0, 0, 0, 0))
        self.panel = InstrumentPanel(spacing=dp(7), padding=dp(13))
        self.add_widget(self.panel)
        self.panel.add_widget(_row(38, _label(title, 16, CYAN, bold=True),
                                   _button('关闭', self.dismiss, size_hint_x=None, width=dp(66))))
        self.scroll = ScrollView(do_scroll_x=False, bar_width=dp(3))
        self.body = BoxLayout(orientation='vertical', size_hint_y=None, spacing=dp(7),
                              padding=(0, 0, dp(6), 0))
        self.body.bind(minimum_height=self.body.setter('height'))
        self.scroll.add_widget(self.body)
        self.panel.add_widget(self.scroll)
        self.status = paragraph('', ORANGE, 12)
        self.panel.add_widget(self.status)

    def line(self, *items):
        self.body.add_widget(_row(38, *items))

    def actions(self, *items):
        self.panel.add_widget(_row(42, *items))


class LoopEditor(StudioDialog):
    def __init__(self, focus):
        super().__init__('难点循环  /  A–B')
        self.focus = focus
        self.library = focus.app.recordings
        self.profiles = focus.app.store.skill_progress(focus.key)
        whole = focus.whole
        self.beats = [beat_name(i) for i in range(1, whole.last+1)]
        self.a = picker(self.beats, 0)
        self.b = picker(self.beats, -1)
        self.body.add_widget(paragraph(whole.name + '  ·  A、B 两拍都包含在内', CYAN))
        self.body.add_widget(_row(22, _label('A  起点', 13), _label('B  终点', 13)))
        self.line(self.a, self.b)
        self.bpm = entry(numeric=True)
        self.repeats = picker([f'{n} 轮' for n in range(1, 9)], 3)
        self.rest = picker(['不休息'] + [f'{n} 拍' for n in range(1, 5)], 0)
        self.body.add_widget(_row(22, _label('起速 BPM', 12), _label('循环次数', 12), _label('轮间休息', 12)))
        self.line(self.bpm, self.repeats, self.rest)
        self.steps = [0, 1, 2, 3, 5, 10, -1, -2, -3, -5, -10]
        self.step = picker(['固定速度'] + [f'每轮 {n:+d}' for n in self.steps[1:]], 0)
        self.count = picker(['无预备拍', '预备 4 拍'], 1)
        self.connect = picker(['结束停止', '接回整句'], 0)
        self.line(self.step, self.count, self.connect)
        self.preview = paragraph('', CYAN)
        self.body.add_widget(self.preview)
        self.offer = _button('', self.use_suggestion, CYAN, size_hint_y=None)
        self.body.add_widget(self.offer)
        self.body.add_widget(paragraph('每轮变速只看播放次数，不记成绩。自检建议需要手动采用。接回整句时恢复原速。', size=12))
        self.body.add_widget(paragraph('留给下次的卡点', ORANGE))
        self.note = entry(hint='例如  第四拍放松左手，提前准备换弦')
        self.line(self.note)
        self.load_key = _button('载入卡点', self.load, CYAN)
        self.clear_key = _button('移除', self.remove)
        self.line(_button('加入下次', self.remember, ORANGE), self.load_key, self.clear_key)
        self.reminder = paragraph('', size=12)
        self.body.add_widget(self.reminder)
        self.refresh_reminder()
        self.actions(_button('应用选段', lambda: self.apply(False), CYAN),
                     _button('开始循环', lambda: self.apply(True), ORANGE, kind='command'))
        self.populate(focus.loop or LoopPlan(whole, focus.app.metronome.bpm))
        for control in (self.a, self.b, self.bpm, self.repeats, self.rest, self.step, self.count, self.connect):
            control.bind(text=self.update)
        self.update()

    def populate(self, plan):
        self.a.text, self.b.text = self.beats[plan.clip.first-1], self.beats[plan.clip.last-1]
        self.bpm.text = str(plan.bpm)
        for control, index in ((self.repeats, plan.repeats-1), (self.rest, plan.rest),
                               (self.step, self.steps.index(plan.step)), (self.count, int(plan.count_in)),
                               (self.connect, int(plan.connect))):
            control.text = control.values[index]

    def selection(self):
        clip = replace(self.focus.whole, first=self.beats.index(self.a.text)+1, last=self.beats.index(self.b.text)+1)
        if not self.bpm.text or len(self.bpm.text) > 3:
            raise ValueError('请输入 30–300 的起始速度。')
        return LoopPlan(clip, int(self.bpm.text), self.repeats.values.index(self.repeats.text)+1,
                        self.rest.values.index(self.rest.text), self.steps[self.step.values.index(self.step.text)],
                        self.count.text == self.count.values[1], self.connect.text == self.connect.values[1])

    def update(self, *_):
        self.offer.disabled, self.offer.height, self.offer.opacity = True, 0, 0
        try:
            plan = self.selection()
            seconds = sum(60 / p.bpm for p in plan.beats())
            key = plan.clip.key
            profile = self.profiles.get(Skill.make(key, plan.clip.stage, **plan.clip.practice_context()).id)
            self.suggestion = tempo_offer(key, profile)
            if self.suggestion and self.suggestion != plan.bpm:
                self.offer.disabled, self.offer.height, self.offer.opacity = False, dp(36), 1
                self.offer.text = f'采用自检建议  ·  起速 {self.suggestion} BPM'
            speed = str(plan.bpm) if plan.bpm == plan.final_bpm else f'{plan.bpm} → {plan.final_bpm}'
            self.preview.text = (f'{plan.clip.last - plan.clip.first + 1} 拍 × {plan.repeats} 轮  ·  '
                                 f'{speed} BPM  ·  约 {seconds:.1f} 秒')
            self.status.text = ''
            return plan
        except ValueError as error:
            self.preview.text = ''
            self.status.text = str(error)

    def use_suggestion(self):
        self.bpm.text = str(self.suggestion)

    def refresh_reminder(self):
        saved = self.focus.saved_marker = self.library.reminder(self.focus.whole)
        self.load_key.disabled = self.clear_key.disabled = not saved
        if saved:
            plan, note = saved
            self.reminder.text = f'已留存  ·  {plan.clip.label}  ·  {plan.bpm} BPM\n{note}'
        else:
            self.reminder.text = '每课保留一个卡点，下次打开这课时提醒你。'

    def remember(self):
        plan = self.update()
        if not plan:
            return
        if len(self.note.text) > 140:
            self.status.text = '卡点说明请控制在 140 字内。'
            return
        try:
            self.library.remember(plan, self.note.text)
            self.refresh_reminder()
            self.status.text = '已加入本课下次练习。'
        except OSError:
            self.status.text = '无法保存，请检查存储空间。'

    def load(self):
        plan, self.note.text = self.focus.saved_marker
        self.populate(plan)
        self.status.text = '已载入卡点，确认后开始循环。'

    def remove(self):
        try:
            self.library.forget(self.focus.whole)
            self.refresh_reminder()
            self.status.text = '已移除本课提醒。'
        except OSError:
            self.status.text = '无法移除提醒。'

    def apply(self, play):
        plan = self.update()
        if plan:
            self.dismiss(animation=False)
            self.focus.apply_loop(plan, play)


class Assessment(StudioDialog):
    def __init__(self, focus):
        super().__init__('本轮自检', 385)
        self.focus = focus
        plan = focus.recording_plan()
        point = focus.app.metronome.loop_point
        self.clip = plan.clip
        self.partial = self.clip != focus.whole
        bpm = point.bpm if point else plan.final_bpm if focus.finished else plan.bpm
        if focus.app.metronome.running:
            focus.app.metronome.pause()
        self.body.add_widget(paragraph(f'{self.clip.name}  ·  {self.clip.label}', CYAN))
        self.body.add_widget(paragraph('只评选段。按拍弹完、换弦干净、没有停顿。' if self.partial else
                                       focus.app.daily_plan.lesson(focus.key).check))
        self.bpm = entry(str(bpm), numeric=True)
        self.line(_label('实际练习 BPM', 13), self.bpm)
        self.note = entry(hint='本轮笔记（选填）')
        self.line(self.note)
        self.status.text = '片段独立计分，不影响整句稳定速度。' if self.partial else '仅记录本轮，不结束任务。'
        self.actions(_button('仍需巩固', lambda: self.save(False), ORANGE),
                     _button('达到标准', lambda: self.save(True), CYAN))

    def save(self, clean):
        app, clip = self.focus.app, self.clip
        if not self.bpm.text or len(self.bpm.text) > 3:
            self.status.text = '请输入 30–300 的 BPM。'
            return
        try:
            skill = app.store.record_attempt(app.day, clip.key, int(self.bpm.text), clean, self.note.text,
                                             **clip.practice_context())
        except ValueError as error:
            self.status.text = str(error)
            return
        profile = app.store.skill_progress(clip.key)[skill.id]
        suggestion = tempo_offer(clip.key, profile)
        result = '达标' if clean else '待巩固'
        self.focus.grade_message = f'自检已保存  ·  {result}  ·  {self.bpm.text} BPM'
        if suggestion:
            self.focus.grade_message = f'已保存  ·  建议 {suggestion} BPM，可在循环中采用'
        self.dismiss(animation=False)


class TakeBrowser(StudioDialog):
    """Select a take and its closest match without merging grades or notes."""
    def __init__(self, app, focus=None, message=''):
        super().__init__('录音回听  /  A–B')
        self.app, self.focus, self.library = app, focus, app.recordings
        self.sound = self.playing = self.selected = self.other = None
        self.confirm = False
        app.take_browser = self
        if app.metronome.running:
            app.metronome.pause()
        if app.listening:
            app.listening.stop()
        self.refresh()
        if message:
            self.status.text = message

    def refresh(self, selected=None):
        self.stop_audio()
        self.confirm = False
        self.body.clear_widgets()
        self.scroll.scroll_y = 1
        draft = self.app.draft
        clip = self.focus.recording_plan().clip if self.focus else None
        if self.focus and not draft:
            plan = self.focus.recording_plan()
            self.body.add_widget(paragraph(f'{clip.name}  ·  {clip.label}  ·  {plan.bpm} BPM', CYAN))
            self.body.add_widget(paragraph(f'输入设备  ·  {input_device(platform)}', size=12))
            self.line(_button('开始录音并跟拍', self.request, ORANGE, kind='command'))
            self.body.add_widget(paragraph('建议戴耳机。录音最长 6 分钟，选段循环结束自动停录。仅保存在本机。', size=12))
        if draft:
            self.body.add_widget(paragraph('待保存录音  ·  退出应用会丢弃', ORANGE))
            self.line(_button('保存录音', self.save, CYAN), _button('丢弃草稿', self.remove_draft))
        takes = self.library.takes(draft.plan.clip if draft else clip)
        self.selected = selected or draft or (takes[0] if takes else None)
        a = self.selected
        if not a:
            self.body.add_widget(paragraph('还没有录音。进入「专注练习 → 录音回听」开始录制。'))
            self.status.text = ''
            return
        others = [t for t in takes if t.path != a.path and t.plan.clip == a.plan.clip]
        if draft and a != draft:
            others.insert(0, draft)
        self.other = next((t for t in others if a.comparable(t)), others[0] if others else None)
        self.body.add_widget(paragraph(f'{a.plan.clip.name}  ·  {a.plan.clip.label}', CYAN))
        self.body.add_widget(paragraph('A  ·  ' + a.caption, theme.TEXT_PRIMARY))
        if self.other:
            self.body.add_widget(paragraph('B  ·  ' + self.other.caption, theme.TEXT_PRIMARY))
        self.a_key = _button('试听 A', lambda: self.play(a), CYAN)
        self.b_key = _button('试听 B', lambda: self.play(self.other), CYAN)
        self.b_key.disabled = not self.other
        self.line(self.a_key, self.b_key, _button('停止', self.stop_audio))
        self.status.text = ('同片段、同速对比' if a.comparable(self.other) else '同片段，速度不同') if self.other else '再录一次同一段即可对比。'
        if a != draft:
            self.remove_key = _button('删除 A', self.remove)
            self.line(_button('导出 A 为 WAV', self.export, theme.VFD_BLUE), self.remove_key)
        if takes:
            self.body.add_widget(paragraph('选一条作为 A  ·  优先匹配同片段同速的 B', size=12))
        for take in ([draft] if draft else []) + takes:
            if not self.focus:
                self.body.add_widget(paragraph(f'{take.plan.clip.name}  ·  {take.plan.clip.label}', size=12))
            caption = ('草稿  ' if take == draft else '') + take.caption
            btn = _button(caption, lambda t=take: self.refresh(t), CYAN if take == a else theme.TEXT_PRIMARY)
            btn.font_size, btn.latched = dp(12), take == a
            self.line(btn)

    def request(self):
        if self.app.recorder or self.app.draft:
            return
        if platform == 'android':
            from android.permissions import Permission, check_permission, request_permissions
            if not check_permission(Permission.RECORD_AUDIO):
                def result(_permissions, grants):
                    Clock.schedule_once(lambda _: self.permission(bool(grants and all(grants))))
                request_permissions([Permission.RECORD_AUDIO], result)
                return
        self.permission(True)

    def permission(self, granted):
        if self.app.take_browser is not self:
            return
        if not granted:
            self.status.text = '没有麦克风权限，仍可跟拍和自检。'
            return
        self.dismiss(animation=False)
        self.focus.begin_capture()

    def stop_audio(self):
        if self.sound:
            self.sound.stop()
            self.sound.unload()
            self.sound = None
        self.playing = None
        if hasattr(self, 'a_key'):
            self.a_key.latched = self.b_key.latched = False

    def play(self, take):
        self.confirm = False
        self.stop_audio()
        try:
            sound = SoundLoader.load(str(take.path))
            if not sound:
                raise OSError
            self.sound, self.playing = sound, take
            button = self.a_key if self.selected == take else self.b_key
            button.latched = True
            def ended(*_):
                button.latched = False
                if self.sound is sound:
                    self.playing = None
                    self.status.text = '回听已停止。'
            sound.bind(on_stop=ended)
            sound.play()
            self.status.text = '正在回听 ' + ('A' if self.selected == take else 'B') + '  ·  ' + take.caption
        except Exception:
            self.stop_audio()
            self.status.text = '无法播放，请检查录音文件和输出设备。'

    def save(self):
        if self.app.draft:
            try:
                take = self.app.draft
                self.library.save(take)
                self.app.draft = None
                self.refresh(take)
                self.status.text = '录音已保存在本机。'
            except OSError:
                self.status.text = '无法保存，请检查存储空间。'

    def remove_draft(self):
        self.remove(draft=True)

    def remove(self, draft=False):
        take = self.app.draft if draft else self.selected
        if not take:
            return
        if self.confirm != take:
            self.confirm = take
            self.status.text = '再次点「丢弃草稿」确认。' if draft else '再次点「删除 A」确认。文字记录不会删除。'
            return
        self.stop_audio()
        try:
            self.library.delete(take)
            if draft:
                self.app.draft = None
            self.refresh()
            self.status.text = '录音已移除。'
        except OSError:
            self.status.text = '录音正被占用，请稍后再试。'

    def export(self):
        self.confirm = False
        try:
            if platform == 'android':
                export_android(self.selected, lambda message: Clock.schedule_once(
                    lambda _: setattr(self.status, 'text', message)))
            else:
                path = self.library.export(self.selected, Path.home() / 'Downloads' / 'TrainMusic')
                self.status.text = f'已导出到 {path.parent}'
        except OSError:
            self.status.text = '无法导出，请检查下载文件夹和存储空间。'

    def on_dismiss(self):
        self.stop_audio()
        self.app.take_browser = None
