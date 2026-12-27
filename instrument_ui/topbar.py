from datetime import datetime, timedelta
from kivy.app import App

from kivy.uix.boxlayout import BoxLayout
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.widget import Widget
from kivy.clock import Clock
from kivy.graphics import Color, Rectangle, Line, Triangle
from kivy.metrics import dp
from . import theme
from coach_ui.topbar import CoachKey, OutputControl
from daily_plan import minutes_for
from . import fx
from . import sounds


class CountdownButton(Button):
    """The whole time display is a single pause/resume target."""

    def __init__(self, **kwargs):
        super().__init__(background_normal='', background_color=(0, 0, 0, 0),
                         font_size=dp(14), bold=True, **kwargs)
        self.running = self.complete = False
        self.caption = Label(font_size=dp(10), color=theme.TEXT_SECONDARY, size_hint=(None, None))
        self.add_widget(self.caption)
        self.bind(pos=self._draw, size=self._draw, state=self._draw)
        self.bind(on_release=self.activate)

    def activate(self, *_):
        sounds.play_click()
        app = App.get_running_app()
        if self.complete:
            app.open_tasks()
        else:
            app.toggle_timer()

    def update_time(self, seconds, state, accent, running, complete):
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        self.text = (f'{hours}:' if hours else '') + f'{minutes:02d}:{seconds:02d}'
        self.color = accent
        self.caption.text = state
        self.running, self.complete = running, complete
        self._draw()

    def _draw(self, *_):
        self.caption.size = dp(25), self.height
        self.caption.pos = self.x + dp(16), self.y
        self.padding = dp(39), 0, dp(14), 0
        self.font_size = min(dp(15), max(dp(10), (self.width-dp(56)) / (len(self.text)*.61)))
        self.canvas.after.remove_group('transport')
        x, y = self.x+dp(8), self.y+self.height/2
        r = dp(5)
        with self.canvas.after:
            Color(*(theme.TEXT_PRIMARY if self.state == 'down' else self.color), group='transport')
            Line(circle=(x, y, r), width=dp(.75), group='transport')
            Line(points=(x, y+r*.63, x, y, x+r*.45, y-r*.24), width=dp(.7), group='transport')
            x = self.right - dp(9)
            if self.complete:
                Line(points=(x-r, y, x-r*.3, y-r*.6, x+r, y+r*.65), width=dp(1), group='transport')
            elif self.running:
                for dx in (-dp(2), dp(2)):
                    Line(points=(x+dx, y-r*.7, x+dx, y+r*.7), width=dp(1), group='transport')
            else:
                Triangle(points=(x-r*.6, y-r*.86, x-r*.6, y+r*.86, x+r*.8, y), group='transport')


class SystemBus(BoxLayout):
    """Session transport above the page coach and its reply length control."""

    def __init__(self, **kwargs):
        super().__init__(orientation='vertical', size_hint=(None, None),
                         size=(dp(158), dp(44)), padding=(dp(5), dp(1)), spacing=dp(1), **kwargs)
        fx.surface(self, 'glass', theme.VFD_BLUE, cut=4)
        self.timer = CountdownButton()
        self.add_widget(self.timer)
        strip = BoxLayout(spacing=dp(5))
        self.coach_key = CoachKey()
        strip.add_widget(self.coach_key)
        self.output = OutputControl(App.get_running_app().coach_view)
        strip.add_widget(self.output)
        self.add_widget(strip)
        self._refresh_time()

    def _refresh_time(self, *_):
        app = App.get_running_app()
        session = app.timer_session
        if not session:
            self.timer.update_time(minutes_for(app.next_mode()) * 60, '计划', theme.VFD_CYAN, False, False)
            return
        elapsed = app.store.round_elapsed(session)
        if app.plan and all(item['completed'] for item in app.plan):
            self.timer.update_time(elapsed, '用时', theme.LED_GREEN, False, True)
            return
        remaining = app.daily_plan.total * 60 - elapsed
        running = session['active_since'] is not None
        state = '超时' if remaining < 0 else '剩余' if running else '暂停'
        accent = theme.VFD_BLUE if not running else theme.LED_RED if remaining < 0 else theme.VFD_ORANGE
        self.timer.update_time(abs(remaining), state, accent, running, False)


class ChannelDisplay(BoxLayout):
    """Framed active-page display balancing the SystemBus module."""

    def __init__(self, title_text, **kwargs):
        super().__init__(orientation="vertical", padding=[dp(5), dp(3)],
                         spacing=dp(2), size_hint_x=None, width=dp(158), **kwargs)
        with self.canvas.before:
            Color(*theme.DISPLAY_GLASS)
            self._bg = Rectangle(pos=self.pos, size=self.size)
            Color(*theme.METAL)
            self._border = Line(rectangle=(*self.pos, *self.size), width=dp(0.8))
            Color(*theme.VFD_ORANGE_DIM)
            self._channel = Rectangle(pos=self.pos, size=(dp(2), self.height))
            Color(*theme.GLASS_HIGHLIGHT)
            self._highlight = Rectangle(pos=self.pos, size=(self.width, dp(1)))
        self.bind(pos=self._draw_frame, size=self._draw_frame)
        fx.surface(self, 'glass', theme.VFD_ORANGE, cut=4)

        top = BoxLayout(size_hint_y=None, height=dp(10), spacing=dp(4))
        channel_label = Label(text="CHANNEL", color=theme.VFD_ORANGE, shorten=True,
                              font_size=dp(8), halign="left", valign="middle")
        channel_label.bind(size=channel_label.setter("text_size"))
        channel_label.bind(width=lambda label, w: setattr(label, 'text', 'CH' if w < dp(45) else 'CHANNEL'))
        top.add_widget(channel_label)
        self._date_label = Label(text="", color=theme.VFD_BLUE, font_size=dp(8),
                                 size_hint_x=None, width=dp(58), halign="right", valign="middle")
        self._date_label.bind(size=self._date_label.setter("text_size"))
        top.add_widget(self._date_label)
        self.add_widget(top)

        self._page = Label(markup=True,
                     color=theme.TEXT_PRIMARY, font_size=dp(9),
                     size_hint_y=None, height=dp(11), halign="left", valign="middle")
        self._page.bind(size=self._page.setter("text_size"))
        self._page.shorten = True
        self.add_widget(self._page)
        self.set_title(title_text)
        self._schedule = MiniSchedule(size_hint_y=None, height=dp(11))
        self.add_widget(self._schedule)
        self._date_timer = Clock.schedule_interval(self._refresh_date, 60)
        self._refresh_date()

    def _refresh_date(self, *_):
        self._date_label.text = datetime.now().strftime("%Y.%m.%d")
        self._schedule.refresh()
        return True

    def set_title(self, title_text):
        english, _, chinese = title_text.partition('\n')
        self._page.text = f'[b]{chinese or english} / {english}[/b]'

    def _draw_frame(self, *_):
        self._bg.pos = self.pos
        self._bg.size = self.size
        self._border.rectangle = (*self.pos, *self.size)
        self._channel.pos = (self.x + dp(2), self.y + dp(3))
        self._channel.size = (dp(2), max(0, self.height - dp(6)))
        self._highlight.pos = (self.x + dp(2), self.top - dp(2))
        self._highlight.size = (max(0, self.width - dp(4)), dp(1))

    def on_parent(self, _widget, parent):
        if parent is None and self._date_timer is not None:
            self._date_timer.cancel()
            self._date_timer = None


class MiniSchedule(Widget):
    """Seven-slot rectangular week schedule: history cyan, today orange."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._active_dates = {}
        with self.canvas:
            self._slots = []
            for _ in range(7):
                color = Color(*theme.METAL_DARK)
                rect = Rectangle(pos=self.pos, size=(0, 0))
                self._slots.append((color, rect))
        self.bind(pos=self._draw, size=self._draw)
        self.refresh()

    def refresh(self):
        self._active_dates = {row['day'] for row in App.get_running_app().entries}
        self._draw()

    def _draw(self, *_):
        today = datetime.now().date()
        week_start = today - timedelta(days=today.weekday())
        gap = dp(3)
        slot_w = max(dp(3), (self.width - gap * 6) / 7)
        x = self.x
        for index, (color, rect) in enumerate(self._slots):
            day = week_start + timedelta(days=index)
            if day == today:
                color.rgba = theme.VFD_ORANGE
            elif day.isoformat() in self._active_dates:
                color.rgba = theme.VFD_CYAN
            elif day > today:
                color.rgba = theme.DISPLAY_OFF
            else:
                color.rgba = theme.METAL_DARK
            rect.pos = (x, self.y + dp(2))
            rect.size = (slot_w, max(dp(2), self.height - dp(4)))
            x += slot_w + gap


class TopBar(BoxLayout):
    def __init__(self, title_text, page_selector, **kwargs):
        super().__init__(size_hint_y=None, height=dp(54), padding=[dp(8), dp(4)], spacing=dp(3), **kwargs)
        with self.canvas.before:
            Color(*theme.CHASSIS)
            self._rect = Rectangle(size=self.size, pos=self.pos)
            Color(*theme.METAL_DARK)
            self._metal = Rectangle(size=self.size, pos=self.pos)
            Color(*theme.HAIRLINE)
            self._line = Rectangle(pos=(self.x, self.y), size=(self.width, dp(1)))
        self.bind(size=self._update_rect, pos=self._update_rect)
        fx.surface(self, 'panel', theme.VFD_BLUE, cut=0)
        self._channel_display = ChannelDisplay(title_text)
        self._channel_display.size_hint_y = None
        self._channel_display.height = dp(44)
        self._left_mount = AnchorLayout(size_hint_x=None, anchor_x='left')
        self._left_mount.add_widget(self._channel_display)
        self.add_widget(self._left_mount)
        self.add_widget(page_selector)
        self._system_bus = SystemBus()
        self._right_mount = AnchorLayout(size_hint_x=None, anchor_x='right')
        self._right_mount.add_widget(self._system_bus)
        self.add_widget(self._right_mount)
        self.bind(width=self._resize_modules)
        self._resize_modules()

    def _resize_modules(self, *_):
        available = max(0, self.width - dp(22))
        module_width = min(dp(158), max(0, (available - dp(80)) / 2))
        self._left_mount.width = self._right_mount.width = module_width
        self._channel_display.width = module_width
        self._system_bus.width = module_width

    def set_title(self, title_text):
        self._channel_display.set_title(title_text)

    def _update_rect(self, *args):
        self._rect.size = self.size
        self._rect.pos = self.pos
        self._metal.pos = (self.x + dp(2), self.y + dp(2))
        self._metal.size = (max(0, self.width - dp(4)), max(0, self.height - dp(4)))
        self._line.pos = (self.x, self.y)
        self._line.size = (self.width, dp(1))
