"""Pick a duration, preview daily practice, and edit per-duration templates."""
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView

from daily_plan import mode_for, minutes_for
from coach_ui.topbar import CoachKey
from . import theme
from .controls import InstrumentPanel
from .duration_panel import DurationPanel


def _confirm_button(caption, action, height):
    key = Button(text=caption, size_hint_y=None, height=dp(height), background_normal='',
                 background_color=theme.VFD_ORANGE, color=theme.CHASSIS, font_size=dp(14), bold=True)
    key.bind(on_release=lambda *_: action())
    return key


class HomePlanner(DurationPanel):
    """One-step start using the saved order for the selected duration."""

    def __init__(self, app):
        self.app = app
        self.mode = app.next_mode()
        super().__init__(self.mode, compact=True)
        self.add_widget(_confirm_button('开始练习', lambda: app.deploy(self.mode), 36))
        self.slider.bind(value=self._change)
        self._preview()

    def _change(self, _, minutes):
        self.mode = self.app.preferred_mode = mode_for(int(minutes))
        self._preview()
        if getattr(self.app, 'shell', None):
            self.app.shell._refresh_rotation_badge()
            self.app.shell._topbar._system_bus._refresh_time()

    def _preview(self):
        store = self.app.store
        self.update(store.preview(self.app.day, self.mode), store.sequence(self.mode))


class PlanPopup(ModalView):
    def __init__(self, app, mode='standard', *, edit_templates=False, sequential=False, button=None, **kwargs):
        super().__init__(size_hint=(1, 1), background='', background_color=theme.OVERLAY, **kwargs)
        # Full-window dialogs live outside the main layout.
        layout = app.shell.safe_area.layout
        self.padding = list(layout.padding)
        layout.bind(padding=self._apply_insets)
        self.bind(on_dismiss=lambda *_: layout.unbind(padding=self._apply_insets))
        self.app = app
        self.mode = mode
        self.edit_templates = edit_templates
        self.sequential = sequential
        self.button = button
        self._drafts = {}
        self._edited = set()
        card = InstrumentPanel(padding=dp(12), spacing=dp(6), size_hint=(.94, .95),
                               size_hint_max=(dp(590), dp(715)))
        self.add_widget(card)
        header = BoxLayout(size_hint_y=None, height=dp(34))
        if edit_templates:
            title = 'PROGRAM BANK / 修改模板'
            self._hint = '用箭头排序，保存后按时长分别记住顺序。'
        elif sequential:
            title = 'PROGRAM LOAD / 顺序部署'
            self._hint = '按此时长的模板顺序练习。'
        else:
            title = 'PROGRAM LOAD / 手选部署'
            self._hint = '用箭头调整今天的练习顺序。'
        if app.timer_session and not edit_templates:
            self._hint = ('新一轮从 0/6 开始，保留今日记录和笔记。'
                          if app.plan and all(item['completed'] for item in app.plan)
                          else '重新分配时间，保留完成状态、计时和笔记。')
        self.title = Label(text=title, color=theme.VFD_ORANGE, font_size=dp(14), bold=True,
                           halign='left', valign='middle')
        self.title.bind(size=self.title.setter('text_size'))
        header.add_widget(self.title)
        header.add_widget(CoachKey())
        close = Button(text='[font=Symbols]✕[/font]', markup=True, size_hint_x=None, width=dp(36),
                       background_color=(0, 0, 0, 0), color=theme.TEXT_MUTED, font_size=dp(18))
        close.bind(on_release=lambda *_: self.dismiss())
        header.add_widget(close)
        card.add_widget(header)

        self.preview = DurationPanel(mode, move=None if sequential else self.move)
        self.slider = self.preview.slider
        self.slider.bind(value=lambda _, minutes: self.select_mode(mode_for(int(minutes))))
        card.add_widget(self.preview)
        self.feedback = Label(color=theme.VFD_CYAN, font_size=dp(12), size_hint_y=None, height=dp(26))
        card.add_widget(self.feedback)
        card.add_widget(_confirm_button('保存模板' if edit_templates else 'EXECUTE / 确认部署', self.confirm, 42))
        self.select_mode(mode)

    def _apply_insets(self, _, padding):
        self.padding = list(padding)

    def coach_page(self):
        from page_coach import plan_page
        return plan_page(self.title.text.split('/')[-1].strip(), self._plan, self._selected, self._hint)

    def select_mode(self, mode):
        minutes = minutes_for(mode)
        if self.slider.value != minutes:
            self.slider.value = minutes  # The bound callback updates the preview.
            return
        self.mode = mode
        session = self.app.timer_session
        use_day = not (self.edit_templates or self.sequential) and session and session['mode'] == mode
        if mode not in self._drafts:
            self._drafts[mode] = list(self.app.store.sequence(self.app.day if use_day else mode))
        self._selected = self._drafts[mode]
        self._plan = self.app.store.preview(self.app.day, mode)
        self.refresh()

    def refresh(self):
        self.feedback.text = self._hint
        self.preview.update(self._plan, self._selected)

    def move(self, index, direction):
        target = index + direction
        if not self.sequential and 0 <= index < len(self._selected) and 0 <= target < len(self._selected):
            self._selected[index], self._selected[target] = self._selected[target], self._selected[index]
            self._edited.add(self.mode)
            self.refresh()

    def confirm(self):
        if self.edit_templates:
            for mode in self._edited:
                self.app.store.save_template(mode, [exercise.key for exercise in self._drafts[mode]])
            self._edited.clear()
            self.feedback.text = '模板已保存，下次部署时生效。'
        else:
            self.dismiss()
            self.app.deploy(self.mode, [exercise.key for exercise in self._selected], self.button)
