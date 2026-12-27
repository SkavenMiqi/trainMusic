from datetime import date
import os
from pathlib import Path

from kivy.animation import Animation
from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from kivy.core.text import LabelBase
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

from . import fx, theme
from .appearance import state as appearance
from .legacy_settings import AISettingsPopup
from .legacy_widgets import Bubble, surface
from .markdown_view import MarkdownView
from .marquee import MarqueeButton, MarqueeLabel
from .time_display import local_time, timestamp
from .output_modes import DEFAULT_MODE
from kivy.properties import NumericProperty


def register_fonts():
    # Optional local overrides. System font files are not redistributed.
    fonts = Path(__file__).parent / 'assets' / 'fonts'
    windows = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    text = next((path for path in (
        fonts / 'roboto_regular.ttf',
        windows / 'Deng.ttf', windows / 'msyh.ttc', windows / 'simhei.ttf',
        Path('/system/fonts/NotoSansCJK-Regular.ttc'),
        Path('/system/fonts/DroidSansFallback.ttf'),
        Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'),
        Path('/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc'),
        Path('/System/Library/Fonts/PingFang.ttc'),
    ) if path.is_file()), None)
    if text:
        LabelBase.register('Roboto', fn_regular=str(text))
    symbols = next((path for path in (
        fonts / 'symbols.ttf', windows / 'seguisym.ttf',
        Path('/system/fonts/NotoSansSymbols2-Regular.ttf'),
        Path('/system/fonts/NotoSansSymbols-Regular-Subsetted.ttf'),
        Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'),
        Path('/System/Library/Fonts/Apple Symbols.ttf'),
    ) if path.is_file()), text)
    if symbols:
        LabelBase.register('Symbols', fn_regular=str(symbols))
    else:
        from kivy.resources import resource_find
        LabelBase.register('Symbols', fn_regular=resource_find('data/fonts/Roboto-Regular.ttf'))


def button(text, callback, accent=False, **kwargs):
    item = Button(text=text, background_normal='', background_color=theme.VFD_CYAN if accent else theme.PANEL,
                  color=(.02, .03, .03, 1) if accent else theme.TEXT_PRIMARY, font_size=dp(14), **kwargs)
    item.bind(on_release=lambda *_: callback())
    return item


def label(text, **kwargs):
    item = Label(text=text, color=theme.TEXT_PRIMARY, font_size=dp(14), halign='left', valign='middle', **kwargs)
    item.bind(size=lambda w, s: setattr(w, 'text_size', (s[0], None)))
    return item


def field(text='', **kwargs):
    return TextInput(text=text, foreground_color=theme.TEXT_PRIMARY, background_color=theme.PANEL,
                     cursor_color=theme.VFD_CYAN, padding=[dp(10), dp(10)], font_size=dp(15), **kwargs)


class ChatView(BoxLayout):
    output_mode = NumericProperty(DEFAULT_MODE)

    def __init__(self, app, history):
        super().__init__(orientation='vertical')
        self.app, self.history = app, history
        self.chat_id = history.active()
        self.offset = 0
        self.follow = True
        surface(self, theme.CHASSIS)
        fx.chassis(self)

        top = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(4), padding=[dp(10), dp(3)])
        surface(top, theme.PANEL_RAISED, theme.METAL_LIGHT)
        fx.surface(top, 'panel', theme.VFD_BLUE, cut=5)
        self.status_dot = Label(text='●', font_size=dp(12), size_hint_x=None, width=dp(18))
        top.add_widget(self.status_dot)
        self.status = MarqueeButton(font_size=dp(11), color=theme.TEXT_MUTED)
        self.status.bind(on_release=lambda *_: self.open_settings())
        top.add_widget(self.status)
        menu = button('[font=Symbols]☰[/font]', self.open_history, markup=True, size_hint_x=None, width=dp(40))
        menu.font_size = dp(16)
        menu.background_color, menu.color = (0, 0, 0, 0), theme.DANGER
        top.add_widget(menu)
        top.add_widget(self.icon_button('⋮', self.conversation_menu))
        self.add_widget(top)

        self.scroll = ScrollView(do_scroll_x=False)
        self.scroll.bind(on_touch_down=self.reading_scroll)
        self.messages = BoxLayout(orientation='vertical', size_hint_y=None, spacing=dp(8), padding=[dp(12), dp(8)])
        self.messages.bind(minimum_height=self.messages.setter('height'))
        self.scroll.add_widget(self.messages)
        self.add_widget(self.scroll)
        self.progress_button = MarqueeButton(text='进度 0/6', size_hint_y=None, height=dp(25),
                                             font_size=dp(10), color=theme.VFD_CYAN, inset=dp(10))
        self.progress_button.bind(on_release=lambda *_: app.open_deploy())
        self.add_widget(self.progress_button)
        controls = BoxLayout(size_hint_y=None, height=dp(62), spacing=dp(6), padding=[dp(10), dp(7)])
        surface(controls, theme.PANEL, theme.METAL_LIGHT, top=True)
        fx.surface(controls, 'panel', theme.VFD_BLUE, cut=4)
        for glyph, action, color in (('+', self.open_shortcuts, theme.VFD_ORANGE),
                                     ('♪', app.open_metronome, theme.VFD_CYAN)):
            key = button(f'[font=Symbols]{glyph}[/font]', action, markup=True, size_hint_x=None, width=dp(36))
            key.background_color, key.color = theme.METAL_DARK, color
            controls.add_widget(key)
        self.input = TextInput(text=history.draft(self.chat_id), multiline=True, font_size=dp(14),
                               foreground_color=theme.TEXT_PRIMARY, background_normal='',
                               background_color=theme.DISPLAY_GLASS, cursor_color=theme.VFD_CYAN,
                               padding=[dp(10), dp(6)], hint_text='MESSAGE INPUT / 输入消息...',
                               hint_text_color=theme.TEXT_MUTED)
        controls.add_widget(self.input)
        self.send_button = button('[font=Symbols]↑[/font]', app.send_coach, markup=True, size_hint_x=None, width=dp(40))
        self.send_button.background_color, self.send_button.color = theme.VFD_BLUE, (.05, .05, .08, 1)
        controls.add_widget(self.send_button)
        self.add_widget(controls)
        self.bottom_event = Clock.create_trigger(self._scroll_bottom, .05)
        self.draft_event = Clock.create_trigger(lambda _: self.persist_draft(), .6)
        self.input.bind(text=lambda *_: self.draft_event())
        self.render()

    def icon_button(self, glyph, action):
        item = button(glyph, action, size_hint_x=None, width=dp(38))
        item.background_color, item.color, item.font_size = (0, 0, 0, 0), theme.VFD_BLUE, dp(18)
        return item

    def refresh(self):
        config = self.app.coach_config
        self.status.text = config.model if config.is_configured else '未配置模型 · 点击设置'
        self.status_dot.color = theme.VFD_CYAN if config.is_configured else theme.TEXT_MUTED
        self.send_button.disabled = self.app.coach_busy
        self.send_button.text = '…' if self.app.coach_busy else '[font=Symbols]↑[/font]'
        self.output_mode = self.history.output_mode(self.chat_id)
        self.refresh_progress()

    def refresh_progress(self):
        from curriculum import EXERCISES
        session, items = self.app.store.get_day(self.app.day)
        pending = next((item.name for item in self.app.store.sequence(self.app.day) if not items.get(item.key)), '')
        state = ('待部署' if not session else pending or '今日练习已完成')
        self.progress_button.text = f'进度 {sum(items.values())}/{len(items) or len(EXERCISES)} · {state}'

    def set_output_mode(self, mode):
        self.history.set_output_mode(self.chat_id, mode)
        self.output_mode = mode

    def persist_draft(self):
        self.history.save_draft(self.chat_id, self.input.text)

    def close(self):
        self.draft_event.cancel()
        self.bottom_event.cancel()
        self.persist_draft()

    def bubble(self, role, text):
        box = Bubble('user' if role == 'user' else 'ai', text)
        if role == 'assistant':
            box.remove_widget(box.content)
            box.add_widget(MarkdownView(text))
        elif role == 'tool':
            box.source_label.text = 'APP TOOL / 执行记录'
            box.source_label.color = theme.VFD_ORANGE
        self.messages.add_widget(box)
        return box

    def message_actions(self, box, node):
        actions = BoxLayout(size_hint_y=None, height=dp(27), spacing=dp(5))
        actions.add_widget(button('复制', lambda: Clipboard.copy(node['text']), size_hint_x=None, width=dp(46)))
        actions.add_widget(button('引用', lambda: self.quote(node['text']), size_hint_x=None, width=dp(46)))
        moment = label(timestamp(node['created']))
        moment.font_size, moment.color = dp(10), theme.TEXT_MUTED
        actions.add_widget(moment)
        box.add_widget(actions)

    def quote(self, text):
        quote = '\n'.join('> ' + line for line in text.splitlines())
        self.input.text = f'{quote}\n\n{self.input.text}'
        self.input.focus = True

    def render(self, focus_id=None):
        self.refresh()
        self.messages.clear_widgets()
        rows = self.history.messages(self.chat_id, offset=self.offset)
        if focus_id is not None and not any(row['id'] == focus_id for row in rows):
            full = self.history.messages(self.chat_id, -1)
            index = next((i for i, row in enumerate(full) if row['id'] == focus_id), len(full) - 1)
            self.offset = max(0, len(full) - index - 15)
            rows = self.history.messages(self.chat_id, offset=self.offset)
        if len(rows) == 30 and self.history.messages(self.chat_id, 1, self.offset + 30):
            self.messages.add_widget(button('‹ 查看更早消息', lambda: self.message_page(30),
                                            size_hint_y=None, height=dp(36)))
        if not rows:
            self.bubble('assistant', '今天想练点什么？\n\n可以查询练习进度，也可以让助教部署计划。首次使用请在设置中填写 API。')
            shortcuts = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(6), padding=[dp(12), dp(4)])
            for caption, prompt in self.shortcuts():
                key = button(caption, lambda text=prompt: self.fill_prompt(text))
                key.color = theme.VFD_BLUE
                shortcuts.add_widget(key)
            self.messages.add_widget(shortcuts)
        previous_day = None
        focused = None
        for node in rows:
            moment = local_time(node['created'])
            day = moment.strftime('%Y-%m-%d') if moment else '时间未知'
            if day != previous_day:
                marker = label(day, size_hint_y=None, height=dp(25))
                marker.halign, marker.font_size, marker.color = 'center', dp(10), theme.TEXT_MUTED
                self.messages.add_widget(marker)
                previous_day = day
            box = self.bubble(node['role'], node['text'])
            self.message_actions(box, node)
            if node['id'] == focus_id:
                focused = box
        if self.offset:
            self.messages.add_widget(button('查看更新消息 ›', lambda: self.message_page(-30),
                                            size_hint_y=None, height=dp(36)))
        if focused:
            Clock.schedule_once(lambda _: self.scroll.scroll_to(focused, animate=False), .05)
        elif self.follow:
            self.bottom_event()

    def message_page(self, change):
        self.offset = max(0, self.offset + change)
        self.follow = self.offset == 0
        self.render()
        if not self.follow:
            self.scroll.scroll_y = 1

    def _scroll_bottom(self, _):
        if self.follow:
            self.scroll.scroll_y = 0

    def reading_scroll(self, widget, touch):
        if widget.collide_point(*touch.pos):
            self.follow = False
            Clock.schedule_once(lambda _: setattr(self, 'follow', self.scroll.scroll_y < .015), .4)

    @staticmethod
    def shortcuts():
        return (('看进度', '我今天练到哪了？下一项是什么？'),
                ('部署速练', '帮我部署 15 分钟速练。'), ('调节拍器', '把节拍器设成 60 BPM 并播放。'))

    def fill_prompt(self, text):
        self.input.text = text
        self.input.focus = True

    def open_shortcuts(self):
        self.action_sheet('练习快捷操作', [(caption, lambda text=prompt: self.fill_prompt(text))
                                           for caption, prompt in self.shortcuts()])

    def open_settings(self):
        if not self.app.coach_busy:
            AISettingsPopup(self.app).open()

    def conversation_menu(self):
        self.action_sheet('对话操作', [('AI 与外观设置', self.open_settings), ('历史对话', self.open_history),
                                       ('新对话', self.new_chat), ('返回今日练习', lambda: self.app.show('today'))])

    def action_sheet(self, title, choices):
        body = BoxLayout(orientation='vertical', spacing=dp(6), padding=dp(8))
        popup = Popup(title=title, content=body, size_hint=(.9, None), height=dp(100 + 42 * len(choices)))
        for caption, action in choices:
            body.add_widget(button(caption, lambda action=action: (popup.dismiss(), action())))
        body.add_widget(button('关闭', popup.dismiss))
        popup.open()

    def new_chat(self):
        if not self.app.coach_busy:
            self.select_chat(self.history.create())

    def select_chat(self, chat_id, focus_id=None):
        self.persist_draft()
        self.draft_event.cancel()
        self.chat_id = chat_id
        self.history.activate(chat_id)
        self.input.text = self.history.draft(chat_id)
        self.offset = 0
        self.follow = True
        self.render(focus_id=focus_id)

    def open_history(self):
        if self.app.coach_busy:
            return
        body = BoxLayout(orientation='vertical', spacing=dp(6), padding=dp(12), size_hint_x=None, width=dp(340))
        surface(body, theme.CHASSIS)
        search = field(hint_text='搜索标题与全部消息', multiline=False, size_hint_y=None, height=dp(44))
        body.add_widget(search)
        body.add_widget(button('＋ 新对话', lambda: (popup.dismiss(), self.new_chat()), size_hint_y=None, height=dp(40)))
        scroll = ScrollView()
        listing = BoxLayout(orientation='vertical', size_hint_y=None, spacing=dp(6))
        listing.bind(minimum_height=listing.setter('height'))
        popup = ModalView(size_hint=(1, 1), background='', background_color=(0, 0, 0, .65))
        layout = BoxLayout()
        layout.add_widget(body)
        dismiss = button('', popup.dismiss)
        dismiss.background_color = (0, 0, 0, 0)
        layout.add_widget(dismiss)
        popup.add_widget(layout)
        popup.bind(width=lambda _, width: setattr(body, 'width', min(dp(340), width * .88)))
        body.width = min(dp(340), popup.width * .88)

        def populate(*_):
            listing.clear_widgets()
            group = None
            query = search.text.strip()
            for chat in self.history.search(query):
                cid, title = chat['id'], chat['title']
                updated = local_time(chat['updated'])
                day = updated.strftime('%Y-%m-%d') if updated else '时间未知'
                category = '置顶' if chat['pinned'] else ('今天' if day == date.today().isoformat() else day)
                if category != group:
                    listing.add_widget(label(category, size_hint_y=None, height=dp(26)))
                    group = category
                row = BoxLayout(orientation='vertical', size_hint_y=None, height=dp(66), spacing=dp(1), padding=[dp(4), dp(3)])

                def select(chat_id=cid):
                    match = self.history.matching_message(chat_id, query) if query else None
                    self.select_chat(chat_id, match['id'] if match else None)
                    popup.dismiss()

                title_row = BoxLayout(size_hint_y=None, height=dp(32))
                title_button = button(title, select)
                title_button.halign, title_button.shorten, title_button.shorten_from = 'left', True, 'right'
                title_button.bind(size=lambda w, s: setattr(w, 'text_size', (max(1, s[0] - dp(12)), s[1])))
                title_button.color = theme.VFD_CYAN if cid == self.chat_id else theme.TEXT_PRIMARY
                title_button.background_color = (0, 0, 0, 0)
                title_row.add_widget(title_button)

                def options(chat_id=cid, chat_title=title, pinned=chat['pinned']):
                    self.action_sheet('对话操作', [
                        ('取消置顶' if pinned else '置顶', lambda: (self.history.pin(chat_id), populate())),
                        ('重命名', lambda: self.rename(chat_id, chat_title, populate)),
                        ('删除对话', lambda: self.confirm_delete(chat_id, populate))])

                title_row.add_widget(self.icon_button('⋮', options))
                row.add_widget(title_row)
                stamp = label('更新于 ' + timestamp(chat['updated'], full=True), size_hint_y=None, height=dp(22))
                stamp.font_size, stamp.color = dp(10), theme.TEXT_MUTED
                row.add_widget(stamp)
                listing.add_widget(row)
        search.bind(text=populate)
        populate()
        scroll.add_widget(listing)
        body.add_widget(scroll)
        body.add_widget(button('关闭', popup.dismiss, size_hint_y=None, height=dp(44)))
        popup.open()
        body.opacity = 0
        Animation(opacity=1, duration=.15).start(body)

    def rename(self, chat, old, refresh):
        body = BoxLayout(orientation='vertical', spacing=dp(6))
        value = field(old, multiline=False)
        popup = Popup(title='重命名对话', content=body, size_hint=(.9, None), height=dp(155))
        body.add_widget(value)
        body.add_widget(button('保存', lambda: (self.history.rename(chat, value.text), refresh(), popup.dismiss()),
                               size_hint_y=None, height=dp(40)))
        popup.open()

    def confirm_delete(self, chat, refresh):
        def delete():
            if chat == self.chat_id:
                self.draft_event.cancel()
                self.history.delete(chat)
                self.chat_id = self.history.active()
                self.input.text = self.history.draft(self.chat_id)
                self.offset = 0
                self.render()
            else:
                self.history.delete(chat)
            refresh()

        self.action_sheet('确认删除该对话和全部消息？', [('确认删除', delete)])
