from kivy.uix.floatlayout import FloatLayout
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.screenmanager import ScreenManager, Screen, SlideTransition
from kivy.animation import Animation
from kivy.clock import Clock
from kivy.metrics import dp
from kivy.graphics import Color, Line, Rectangle
from pathlib import Path
import configparser

from . import theme
from .topbar import TopBar
from .safe_area import SafeArea
from .archive import ArchivePanel
from .stats import StatsPanel
from .deploy_key import NukeButton
from .deployment_cover import DeploymentCover
from .nuke_effects import shake_widget, flash_screen, explode_particles
from .plan_popup import PlanPopup
from daily_plan import minutes_for
from .warmup_widget import WarmupWidget
from .task_card import TaskCard
from .card import CardHolder
from .controls import StatusLamp, MechanicalButton
from . import fx
from coach_ui.appearance import state as appearance
from .rotary import PAGE_ICONS, RotaryEncoder


class MainLayout(FloatLayout):
    def __init__(self, app, **kwargs):
        super().__init__(**kwargs)
        self.app = app
        self._chassis_surface = fx.chassis(self)

    def init_ui(self):
        from .skin import load_skin
        load_skin()
        self.sm = ScreenManager(transition=SlideTransition(duration=0.18))
        screens = [
            ("today", "TRAINING\n今日训练", self._build_home),
            ("archive", "ARCHIVE\n资料馆", self._build_library),
            ("course", "PROGRAM\n五阶段路线", self.app.course_page),
            ("history", "STATISTICS\n练习复盘", self._build_stats),
            ("ai", "AI ASSISTANT\n吉他助教", lambda: self.app.coach_view),
        ]
        self._screen_order = [name for name, _, _ in screens]
        self._screen_titles = {name: title for name, title, _ in screens}
        for name, _, builder in screens:
            s = Screen(name=name)
            s.add_widget(builder())
            self.sm.add_widget(s)

        self._page_selector = RotaryEncoder(self._preview_page, self._turn_page, value=1,
                                            minimum=1, maximum=len(screens), select_on_tap=True,
                                            icons=tuple(PAGE_ICONS[name] for name in ('home', 'archive', 'body', 'stats', 'ai')))
        self._topbar = TopBar(self._screen_titles[self.sm.current], self._page_selector)
        self._nav = BoxLayout(spacing=dp(3), padding=[dp(4), dp(3)])
        self._nav_keys = {}
        for name, text in zip(self._screen_order, ('训练', '资料馆', '路线', '复盘', '助教')):
            key = Button(text=text, bold=True, font_size=dp(13), background_normal='')
            key.bind(on_release=lambda _, target=name: self.app.show(target))
            self._nav.add_widget(key)
            self._nav_keys[name] = key
        self._highlight_page(self.sm.current)
        layout = BoxLayout(orientation='vertical')
        layout.add_widget(self._topbar)
        layout.add_widget(self.sm)
        self._topbar.bind(width=self._place_navigation)
        self._place_navigation(self._topbar, self._topbar.width)
        self.add_widget(layout)
        self.safe_area = SafeArea(layout)
        self._boot_overlay = BootOverlay()
        self.add_widget(self._boot_overlay)
        Clock.schedule_once(lambda _dt: self._boot_overlay.finish(), 0.82)
        # 切到资料馆时才刷新当前分类，避免训练操作重建大网格。
        self.sm.bind(current=self._on_screen_changed)

    def _place_navigation(self, bar, width):
        wide = width >= dp(700)
        parent = bar if wide else bar.parent
        if self._nav.parent is parent:
            return
        if self._nav.parent:
            self._nav.parent.remove_widget(self._nav)
        self._page_selector.size_hint_x = None if wide else 1
        self._page_selector.width = dp(68)
        self._nav.size_hint_y = 1 if wide else None
        self._nav.height = dp(44)
        # Before the timer on desktop, just below the dial on a phone.
        parent.add_widget(self._nav, index=1)

    def _highlight_page(self, name):
        for page, key in self._nav_keys.items():
            active = page == name
            key.background_color = theme.VFD_CYAN if active else theme.PANEL_RAISED
            key.color = theme.CHASSIS if active else theme.TEXT_SECONDARY

    def _on_screen_changed(self, _sm, name):
        self._highlight_page(name)
        self._page_selector.value = self._screen_order.index(name) + 1
        self._page_selector.ticks = 0
        self._page_selector._draw()
        self._topbar.set_title(self._screen_titles[name])

    def select(self, name):
        if self.sm.current != name:
            if self.sm.transition.is_active:
                self.sm.transition.stop()
            self.sm.transition.direction = 'left' if self._screen_order.index(name) > self._screen_order.index(self.sm.current) else 'right'
            self.sm.current = name
        if name == 'archive':
            self._library_panels[self._library_view.current]._refresh()
        elif name == 'history':
            self._stats_panel.refresh()
        elif name == 'ai':
            self.app.coach_view.refresh()
        elif name == 'today':
            self._warmup.refresh()
            self._task_card.refresh()
            self._refresh_rotation_badge()
        self._topbar._system_bus._refresh_time()
        self._topbar._channel_display._refresh_date()

    def _build_stats(self):
        self._stats_panel = StatsPanel(self.app)
        return self._stats_panel

    def _preview_page(self, ticks):
        name = self._screen_order[self._page_selector.value - 1 + int(ticks)]
        self._highlight_page(name)
        self._topbar.set_title(self._screen_titles[name])

    def _turn_page(self, ticks):
        if not ticks:
            return
        self.app.show(self._screen_order[self._page_selector.value - 1 + int(ticks)])

    def _build_home(self):
        root = BoxLayout(orientation="vertical",
                         padding=[dp(theme.PAGE_MARGIN), dp(theme.PAGE_MARGIN),
                                  dp(theme.PAGE_MARGIN), dp(theme.PAGE_MARGIN)],
                         spacing=dp(theme.CARD_SPACING))

        status = BoxLayout(size_hint_y=None, height=dp(30), spacing=dp(8),
                           padding=[dp(7), 0])
        with status.canvas.before:
            Color(*theme.DISPLAY_GLASS)
            self._home_status_bg = Rectangle(pos=status.pos, size=status.size)
            Color(*theme.VFD_BLUE_DIM)
            self._home_status_line = Line(rectangle=(*status.pos, *status.size), width=dp(0.8))
        status.bind(pos=self._redraw_home_status, size=self._redraw_home_status)
        fx.surface(status, 'glass', theme.VFD_BLUE, cut=4)
        status.add_widget(StatusLamp(color=theme.VFD_BLUE, breathe=True,
                                     pos_hint={"center_y": 0.5}))
        status_text = Label(text="[color=33ccff]ONLINE[/color]   /   今日训练控制台",
                            markup=True, color=theme.TEXT_SECONDARY,
                            font_size=dp(theme.FONT_CAPTION), halign="left", valign="middle")
        status_text.bind(size=status_text.setter("text_size"))
        status.add_widget(status_text)
        self.center_key = MechanicalButton(text='练习中心', color=theme.VFD_CYAN, kind='system',
                                           size_hint_x=None,width=dp(94),font_size=dp(13))
        self.center_key.bind(on_release=lambda *_:self.app.open_center())
        status.add_widget(self.center_key)
        root.add_widget(status)

        top_row = BoxLayout(orientation="horizontal", spacing=dp(theme.CARD_SPACING))
        nuke_box = BoxLayout(orientation="vertical", spacing=dp(4))
        nuke_box.add_widget(Label(text='[color=ffae66]练习计划[/color]', markup=True,
                                  color=theme.TEXT_SECONDARY, font_size=dp(11), bold=True,
                                  size_hint_y=None, height=dp(23)))
        controls = BoxLayout(orientation='vertical', spacing=dp(4))
        self._deployment_cover = DeploymentCover(controls, locked=any(not item['completed'] for item in self.app.plan))
        nuke_box.add_widget(self._deployment_cover)
        for caption, accent, symbol, action in [('按模板练', theme.VFD_BLUE, 'next', self._deploy_next),
                                                ('自选顺序', theme.LED_RED, 'deploy', self._do_nuke),
                                                ('编辑模板', theme.VFD_ORANGE, 'create', self._edit_templates)]:
            button = NukeButton(text=caption, color=accent, accent=accent, symbol=symbol)
            button.bind(on_release=lambda btn, callback=action: self._run_deployment_control(btn, callback))
            controls.add_widget(button)
            if symbol == 'next':
                self._rotation_badge = Label(color=accent, font_size=dp(11), bold=True,
                                             size_hint=(None, None), size=(dp(51), dp(16)))
                fx.surface(self._rotation_badge, 'glass', accent, cut=3)
                button.add_widget(self._rotation_badge)

                def position_badge(widget, *_):
                    self._rotation_badge.right = widget.right - dp(5)
                    self._rotation_badge.top = widget.top - dp(4)

                button.bind(pos=position_badge, size=position_badge)
                position_badge(button)
                self._refresh_rotation_badge()
        nuke_holder = CardHolder(nuke_box, padding=7, bg=theme.PANEL, accent=theme.VFD_ORANGE)
        nuke_holder.size_hint_x = 0.32
        top_row.add_widget(nuke_holder)

        self._warmup = WarmupWidget(self.app, size_hint=(1, 1))
        warmup_holder = CardHolder(self._warmup, padding=9, bg=theme.PANEL, accent=theme.VFD_ORANGE)
        warmup_holder.size_hint_x = 0.68
        top_row.add_widget(warmup_holder)
        root.add_widget(top_row)

        self._task_card = TaskCard(self.app)
        root.add_widget(self._task_card)

        def apply_home_theme(*_):
            status.height = dp(30 if appearance.enhanced else 24)
            status.spacing = dp(8 if appearance.enhanced else 6)
            status_text.text = ("[color=33ccff]ONLINE[/color]   /   今日训练控制台"
                                if appearance.enhanced else
                                "[color=33ccff]SYSTEM ONLINE[/color]   今日训练控制台")

        appearance.bind(enhanced=apply_home_theme)
        apply_home_theme()
        return root

    def _redraw_home_status(self, widget, *_):
        self._home_status_bg.pos = widget.pos
        self._home_status_bg.size = widget.size
        self._home_status_line.rectangle = (*widget.pos, *widget.size)

    def _build_library(self):
        from kivy.uix.screenmanager import NoTransition
        self._library_view = ScreenManager(transition=NoTransition())
        self._library_panels = {
            'guides': ArchivePanel(self.app),
            'chords': ArchivePanel(self.app, chords=True),
        }
        keys = BoxLayout(size_hint_y=None, height=dp(36), padding=[dp(8), 0], spacing=dp(6))
        buttons = {}
        for name, caption in [('guides', '基本功 · 技巧'), ('chords', '和弦指法库')]:
            screen = Screen(name=name)
            screen.add_widget(self._library_panels[name])
            self._library_view.add_widget(screen)
            button = Button(text=caption, background_normal='', color=theme.TEXT_PRIMARY, font_size=dp(13))
            button.bind(on_release=lambda _, selected=name: setattr(self._library_view, 'current', selected))
            buttons[name] = button
            keys.add_widget(button)

        def update_tabs(_, selected):
            for name, button in buttons.items():
                button.background_color = theme.VFD_BLUE_DIM if name == selected else theme.PANEL_RAISED
            if self.sm.current == 'archive':
                self._library_panels[selected]._refresh()

        self._library_view.bind(current=update_tabs)
        update_tabs(self._library_view, self._library_view.current)
        root = BoxLayout(orientation='vertical')
        root.add_widget(keys)
        root.add_widget(self._library_view)
        return root


    def _run_deployment_control(self, button, action):
        if not self._deployment_cover.locked:
            action(button)

    def _refresh_rotation_badge(self):
        self._rotation_badge.text = f'{minutes_for(self.app.next_mode())} 分钟'

    def _deploy_next(self, button):
        PlanPopup(self.app, self.app.next_mode(), sequential=True, button=button).open()

    def _do_nuke(self, button):
        self.app.open_deploy(button=button)

    def _edit_templates(self, button):
        popup = PlanPopup(self.app, self.app.next_mode(), edit_templates=True)
        if not self.app.plan:
            popup.bind(on_dismiss=lambda *_: self._warmup.refresh())
        popup.open()

    def deployed(self, button):
        self._deployment_cover.lock()
        shake_widget(self.sm)
        flash_screen(self)
        button = button or self._deployment_cover
        win_x, win_y = button.to_window(*button.center)
        explode_particles(self, *self.to_widget(win_x, win_y))


def get_app_version():
    parser = configparser.ConfigParser()
    parser.read(Path(__file__).resolve().parents[1] / 'buildozer.spec', encoding='utf-8')
    return parser.get('app', 'version', fallback='1.0.0')


class BootOverlay(FloatLayout):
    """Short cold-start hardware check; it never delays real initialization."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.opacity = 1
        with self.canvas.before:
            Color(*theme.CHASSIS)
            self._background = Rectangle(pos=self.pos, size=self.size)
            Color(*theme.METAL)
            self._frame = Line(rectangle=(0, 0, 0, 0), width=dp(1))
        self.bind(pos=self._draw, size=self._draw)
        terminal = BoxLayout(orientation="vertical", size_hint=(0.78, None), height=dp(172),
                             pos_hint={"center_x": 0.5, "center_y": 0.5},
                             padding=[dp(16), dp(12)], spacing=dp(4))
        with terminal.canvas.before:
            Color(*theme.DISPLAY_GLASS)
            self._terminal_bg = Rectangle(pos=terminal.pos, size=terminal.size)
            Color(*theme.VFD_CYAN_DIM)
            self._terminal_line = Line(rectangle=(*terminal.pos, *terminal.size), width=dp(1))
        terminal.bind(pos=self._draw_terminal, size=self._draw_terminal)
        fx.surface(terminal, 'glass', theme.VFD_BLUE, cut=12)
        lines = (
            "[color=33ccff][b]TRAINMUSIC CONTROL TERMINAL[/b][/color]\n"
            "[color=666f70]SYSTEM CHECK / 系统自检[/color]\n\n"
            "DATABASE     [color=00ffcc]OK[/color]\n"
            "TRAINING     [color=ff5500]READY[/color]\n"
            "AI LINK      [color=33ccff]STANDBY[/color]\n\n"
            f"[color=666f70]VERSION {get_app_version()}[/color]"
        )
        label = Label(text=lines, markup=True, color=theme.TEXT_PRIMARY,
                      font_size=dp(theme.FONT_LABEL), halign="left", valign="middle")
        label.bind(size=label.setter("text_size"))
        terminal.add_widget(label)
        self.add_widget(terminal)

    def _draw(self, *_):
        self._background.pos = self.pos
        self._background.size = self.size
        self._frame.rectangle = (self.x + dp(8), self.y + dp(8),
                                 max(0, self.width - dp(16)), max(0, self.height - dp(16)))

    def _draw_terminal(self, widget, *_):
        self._terminal_bg.pos = widget.pos
        self._terminal_bg.size = widget.size
        self._terminal_line.rectangle = (*widget.pos, *widget.size)

    def finish(self):
        animation = Animation(opacity=0, duration=0.16)
        animation.bind(on_complete=lambda *_: self.parent and self.parent.remove_widget(self))
        animation.start(self)

    def on_touch_down(self, touch):
        return False

    def on_touch_move(self, touch):
        return False

    def on_touch_up(self, touch):
        return False
