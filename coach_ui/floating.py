"""Page-specific, read-only practice assistant."""
import re
from threading import Thread

from kivy.clock import Clock
from kivy.core.window import Window
from kivy.core.text import Label as CoreLabel
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.utils import platform

from instrument_ui import theme
from instrument_ui.controls import InstrumentPanel, MechanicalButton, SmokedDisplay
from page_coach import PageGuide, ask_model, main_page
from .legacy_settings import AISettingsPopup
from .topbar import OutputControl
from .voice import AndroidSpeech, WindowsSpeech


CYAN, AMBER = theme.VFD_CYAN, theme.VFD_ORANGE


def _key(text, callback, color=theme.TEXT_PRIMARY):
    key = MechanicalButton(text=text, font_size=dp(13), color=color, glow_color=color)
    key.bind(on_release=lambda *_: callback())
    return key


def _row(*items):
    box = BoxLayout(size_hint_y=None, height=dp(38), spacing=dp(5))
    for item in items:
        box.add_widget(item)
    return box


def _line(text, color, size):
    label = Label(text=text, color=color, font_size=dp(size), halign='left', valign='middle',
                  shorten=True, shorten_from='right')
    label.bind(size=label.setter('text_size'))
    return label


class PageCoach:
    def __init__(self, app):
        self.app, self.panel = app, None

    def toggle(self, *_):
        if self.app.listening:
            self.app.listening.stop()
        source = next((w for w in Window.children if isinstance(w, ModalView)), None)
        if self.panel:
            if source is self.panel:
                self.panel.dismiss()
            else:
                source.dismiss()
            return
        if source is None:
            page = main_page(self.app)
        elif hasattr(source, 'coach_page'):
            page = source.coach_page()
        elif isinstance(source, AISettingsPopup):
            page = PageGuide('AI 设置', '选择服务商，再选择或填写模型。', (
                '填好接口信息后测试连接，保存设置。', '右上角的页面问答无需打开控制权限。', '请勿把密钥发到对话里。'))
        elif hasattr(source, 'date_str'):
            page = PageGuide('练习记录', source.date_str, ('查看当日完成项目和练习速度。', '比较达标轮次，找出还需慢练的动作。'))
        elif self.app.page == 'today' and self.app.plan and all(i['completed'] for i in self.app.plan):
            page = main_page(self.app)
        else:
            page = PageGuide('吉他助教', '当前是对话菜单。', ('选择需要的操作，或关闭菜单返回对话。',))
        player = getattr(source, 'coach_player', None)
        resume = player and player.playing
        if resume:
            player.toggle()
        self.panel = CoachPanel(self.app, page, isinstance(source, AISettingsPopup))

        def release(panel):
            panel.cancel_audio()
            self.panel = None
            if resume and source in Window.children and not self.app.coach_closed:
                player.toggle()

        self.panel.bind(on_dismiss=release)
        self.panel.open()

    def close(self):
        if self.panel:
            self.panel.dismiss(animation=False)


class CoachPanel(ModalView):
    def __init__(self, app, page, in_settings):
        super().__init__(size_hint=(.94, .84), size_hint_max=(dp(540), dp(710)),
                         background='', background_color=(0, 0, 0, 0))
        self.app, self.page = app, page
        self.history = []
        self.audio = None
        self.busy = self.voice_reply = False
        self.online = app.coach_config.is_configured and not in_settings
        root = InstrumentPanel(padding=dp(12), spacing=dp(7), accent=CYAN)
        self.add_widget(root)
        title = _line('AI  /  随练助教', CYAN, 16)
        title.size_hint_x = 1.6
        settings = _key('AI 设置', self.settings)
        settings.disabled = in_settings
        self.settings_key = settings
        root.add_widget(_row(title, settings, _key('关闭', self.dismiss)))
        caption = _line(page.title, AMBER, 16)
        self.output_control = OutputControl(app.coach_view, size_hint_x=None, width=dp(104))
        topic = _row(caption, self.output_control)
        topic.height = dp(28)
        root.add_widget(topic)
        glass = SmokedDisplay(padding=dp(10))
        self.scroll = ScrollView(do_scroll_x=False)
        self.output = Label(size_hint_y=None, font_size=dp(15), line_height=1.18,
                            halign='left', valign='top', color=theme.TEXT_PRIMARY)
        self.font = CoreLabel(font_name=self.output.font_name, font_size=self.output.font_size)
        self.output.bind(width=self.wrap,
                         texture_size=lambda w, v: setattr(w, 'height', v[1]+dp(5)))
        self.scroll.add_widget(self.output)
        glass.add_widget(self.scroll)
        root.add_widget(glass)
        self.read = _key('朗读', self.speak, CYAN)
        actions = [_key('讲解本页', lambda: self.ask('请按步骤讲解本页的训练要点。')),
                   _key('常见错误', lambda: self.ask('有哪些常见错误？怎么纠正？'))]
        if platform == 'win':
            actions.append(self.read)
        root.add_widget(_row(*actions))
        self.status = _line('', theme.TEXT_SECONDARY, 11)
        options = _row(self.status)
        options.height = dp(32)
        if platform == 'win':
            self.hands_free = _key('自动朗读', self.toggle_read, CYAN)
            self.hands_free.size_hint_x, self.hands_free.width = None, dp(83)
            options.add_widget(self.hands_free)
        root.add_widget(options)
        self.input = TextInput(multiline=False, write_tab=False, hint_text='问问这一步怎么练…',
                               font_size=dp(15), size_hint_y=None, height=dp(42), padding=dp(9),
                               background_color=theme.DISPLAY_GLASS, foreground_color=theme.TEXT_PRIMARY,
                               cursor_color=CYAN, hint_text_color=theme.TEXT_SECONDARY)
        self.input.bind(on_text_validate=lambda *_: self.ask())
        root.add_widget(self.input)
        self.mode = _key('', self.switch, CYAN)
        self.mic = _key('语音提问', self.listen, AMBER)
        self.mic.kind = 'command'
        self.send = _key('发送', self.ask, CYAN)
        root.add_widget(_row(self.mode, self.mic, self.send))
        self.local_question = ''
        self.show_answer(page.explain(mode=app.coach_view.output_mode))
        app.coach_view.bind(output_mode=self.change_detail)
        self.bind(on_dismiss=lambda *_: app.coach_view.unbind(output_mode=self.change_detail))
        self.refresh()

    def change_detail(self, _, mode):
        if self.local_question is not None and not self.busy:
            self.show_answer(self.page.explain(self.local_question, mode), self.local_question, read=False)
        elif not self.busy:
            self.status.text = '新档位将在下次提问时生效'

    def refresh(self):
        self.mode.text = 'AI 问答' if self.online else '本地讲解'
        self.status.text = ('问题和页面说明将发给所选模型' if self.online else '本地课程 · 点 AI 设置接入模型')
        if platform == 'android':
            self.status.text += ' · 系统语音可能联网'

    def settings(self):
        if self.busy or self.app.coach_busy or self.settings_key.disabled:
            self.status.text = '请先返回 AI 设置或等待回答完成。'
            return
        self.cancel_audio()
        popup = AISettingsPopup(self.app)
        def saved(*_):
            self.online = self.app.coach_config.is_configured
            self.history.clear()
            self.refresh()
        popup.bind(on_dismiss=saved)
        popup.open()

    def switch(self):
        if self.busy:
            return
        self.cancel_audio()
        if not self.app.coach_config.is_configured or self.settings_key.disabled:
            self.settings()
            return
        self.online = not self.online
        self.refresh()

    def show_answer(self, answer, question='', *, read=True):
        self.answer = answer
        self.body = (f'问  ·  {question}\n\n' if question else '') + answer
        self.wrap()
        self.scroll.scroll_y = 1
        if read and self.voice_reply and question:
            self.speak()

    def toggle_read(self):
        self.voice_reply = not self.voice_reply
        self.hands_free.latched = self.voice_reply
        self.hands_free.text = '朗读已开' if self.voice_reply else '自动朗读'
        if not self.voice_reply and self.read.text == '停止朗读':
            self.cancel_audio()

    def wrap(self, *_):
        width = self.output.width - dp(7)
        if width < dp(60):
            return
        lines = []
        for para in self.body.split('\n'):
            line = ''
            for word in re.findall(r'\d+ (?:BPM|分钟|弦|品)|[a-zA-Z0-9]{1,10}|.[。，、！？）]*', para):
                if self.font.get_extents(line + word)[0] > width:
                    lines.append(line.rstrip())
                    line = ''
                line += word if line else word.lstrip()
            lines.append(line)
        self.output.text_size = (width, None)
        self.output.text = '\n'.join(lines)

    def ask(self, prompt=None):
        question = (prompt or self.input.text).strip()
        if self.busy or not question:
            return
        self.cancel_audio()
        if prompt is None:
            self.input.text = ''
        self.refresh()
        mode = self.app.coach_view.output_mode
        if not self.online:
            self.local_question = question
            self.show_answer(self.page.explain(question, mode), question)
            return
        self.busy = self.send.disabled = self.mic.disabled = self.read.disabled = True
        self.status.text = '正在结合当前页面回答…'
        config = self.app.coach_config

        def finish(answer):
            if self.app.page_coach.panel is not self:
                return
            self.busy = self.send.disabled = self.mic.disabled = self.read.disabled = False
            self.refresh()
            if answer:
                self.local_question = None
                self.history.extend([dict(role='user', content=question), dict(role='assistant', content=answer)])
                self.history = self.history[-6:]
            else:
                self.status.text = '模型连接失败，以下为本地讲解。'
                self.local_question = question
                answer = self.page.explain(question, self.app.coach_view.output_mode)
            self.show_answer(answer, question)

        def request():
            try:
                answer = ask_model(config, self.page, question, self.history, mode)
            except (ValueError, OSError):
                answer = None
            Clock.schedule_once(lambda _: finish(answer))

        Thread(target=request, daemon=True).start()

    def cancel_audio(self):
        if self.audio:
            self.audio.cancel()
            self.audio = None
        self.mic.text, self.read.text = '语音提问', '朗读'
        self.refresh()

    def speak(self):
        if self.app.recorder:
            self.status.text = '请先停止练习录音。'
            return
        if self.app.tuner:
            self.status.text = '请先停止麦克风调音。'
            return
        if self.audio:
            self.cancel_audio()
            return
        self.read.text = '停止朗读'
        self.status.text = '正在朗读…'
        self.start_audio(self.answer)

    def listen(self):
        if self.audio:
            self.cancel_audio()
            return
        if self.app.recorder:
            self.status.text = '请先停止练习录音。'
            return
        if self.app.tuner:
            self.status.text = '调音器正在用麦克风，请先停止调音。'
            return
        if platform not in ('win', 'android'):
            self.status.text = '请使用系统键盘语音输入。'
            return
        self.mic.text = '取消语音'
        self.status.text = '正在准备麦克风…'
        self.start_audio()

    def start_audio(self, read=''):
        job = AndroidSpeech() if platform == 'android' else WindowsSpeech()
        self.audio = job

        def ready(_):
            if self.audio is job:
                self.status.text = '请说话，停顿后自动识别…'

        def finish(words, error):
            if self.audio is not job:
                return
            self.audio = None
            self.cancel_audio()
            if error:
                self.status.text = error
            elif words:
                if self.online or self.input.text:
                    self.input.text += words
                    self.status.text = '请确认识别文字，点发送提问。'
                else:
                    self.ask(words)

        def callback(words, error):
            Clock.schedule_once(lambda _: finish(words, error))

        if platform == 'android':
            job.start(callback)
        else:
            job.start(callback, read=read, ready=lambda: Clock.schedule_once(ready))
