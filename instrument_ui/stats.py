"""Fitness statistics geometry displaying practice time, progress and review."""
from datetime import date, timedelta

from kivy.core.text import Label as CoreLabel
from kivy.graphics import Color, Rectangle, Line
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView

from . import theme, fx
from .calendar_widget import CalendarHeatmap
from .card import CardHolder
from coach_ui.appearance import state as appearance


class _ModeKey(Button):
    def __init__(self, text, active=False, **kwargs):
        super().__init__(text=text, size_hint=(1, None), height=dp(30), background_normal='',
                         background_color=(0, 0, 0, 0), font_size=dp(theme.FONT_LABEL), bold=active, **kwargs)
        self._active = active
        self.bind(pos=self._draw, size=self._draw)
        appearance.bind(enhanced=self._draw)

    def set_active(self, active):
        self._active = self.bold = active
        self._draw()

    def _draw(self, *_):
        self.canvas.before.clear()
        with self.canvas.before:
            Color(*(theme.VFD_ORANGE if self._active else theme.METAL_DARK))
            Rectangle(pos=self.pos, size=self.size)
            Color(*(theme.METAL_LIGHT if self._active else theme.BORDER))
            Line(rectangle=(*self.pos, *self.size), width=dp(1))
            Color(*theme.GLASS_HIGHLIGHT)
            Line(points=[self.x + dp(1), self.top - dp(1), self.right - dp(1), self.top - dp(1)], width=dp(1))
        self.color = theme.CHASSIS if self._active else theme.TEXT_SECONDARY


class StatsPanel(BoxLayout):
    def __init__(self, app, **kwargs):
        super().__init__(orientation='vertical', spacing=dp(theme.CARD_SPACING),
                         padding=[dp(theme.PAGE_MARGIN)] * 4, **kwargs)
        self.app = app
        self._view_mode = 'week'
        self._metric_mode = 'minutes'
        fx.chassis(self)
        self._content = BoxLayout(orientation='vertical', spacing=dp(10), size_hint_y=None)
        self._content.bind(minimum_height=self._content.setter('height'))
        self.scroll = ScrollView(do_scroll_x=False)
        self.scroll.add_widget(self._content)
        self.add_widget(self.scroll)
        self._summary = Label(color=theme.VFD_ORANGE, font_size=dp(13), size_hint_y=None,
                              height=dp(44), halign='left', valign='middle')
        self._summary.bind(size=self._summary.setter('text_size'))
        self._content.add_widget(self._summary)
        fx.surface(self._summary, 'glass', theme.VFD_CYAN, cut=4)
        switcher = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
        self._section_keys = {}
        for name, caption in [('trend', '练习趋势'), ('calendar', '日期日历')]:
            key = _ModeKey(caption, active=name == 'trend')
            key.bind(on_release=lambda _, name=name: self._show_section(name))
            self._section_keys[name] = key
            switcher.add_widget(key)
        self._content.add_widget(switcher)
        self._section = BoxLayout(orientation='vertical', size_hint_y=None)
        self._section.bind(minimum_height=self._section.setter('height'))
        self._content.add_widget(self._section)
        self._calendar = CalendarHeatmap(app)
        self._calendar_card = CardHolder(self._calendar, padding=8, style='glass', accent=theme.VFD_CYAN,
                                         size_hint_y=None, height=dp(312))
        self._trend = BoxLayout(orientation='vertical', spacing=dp(6), size_hint_y=None)
        self._trend.bind(minimum_height=self._trend.setter('height'))
        toggle = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
        self._view_pills, self._metric_pills = {}, {}
        for mode, caption in [('week', '本周'), ('month', '本月'), ('last_month', '上月')]:
            key = _ModeKey(caption, active=mode == self._view_mode)
            key.bind(on_release=lambda _, mode=mode: self._set_view(mode))
            self._view_pills[mode] = key
            toggle.add_widget(key)
        for metric, caption in [('minutes', '分钟'), ('done', '完成项')]:
            key = _ModeKey(caption, active=metric == self._metric_mode)
            key.bind(on_release=lambda _, metric=metric: self._set_metric(metric))
            self._metric_pills[metric] = key
            toggle.add_widget(key)
        self._trend.add_widget(toggle)
        self._chart_label = Label(color=theme.TEXT_MUTED, font_size=dp(theme.FONT_CAPTION),
                                  size_hint_y=None, height=dp(18))
        self._trend.add_widget(self._chart_label)
        self._chart = ChartWidget(height=dp(220))
        self._trend.add_widget(self._chart)
        self._review = BoxLayout(orientation='vertical', size_hint_y=None, spacing=dp(theme.CARD_SPACING))
        self._review.bind(minimum_height=self._review.setter('height'))
        self._content.add_widget(self._review)
        self._show_section('trend')

    def _show_section(self, name):
        section = self._trend if name == 'trend' else self._calendar_card
        if section.parent is not self._section:
            self._section.clear_widgets()
            self._section.add_widget(section)
        for key, button in self._section_keys.items():
            button.set_active(key == name)
        if name == 'trend':
            self.refresh_chart()
        else:
            self._calendar.refresh()

    def refresh(self):
        self.app.save_weekly_review()
        self.app.review_editor = None
        self._review.clear_widgets()
        self.app.history_page(self._review)
        stats = self.app.store.statistics(self.app.day)
        self._summary.text = f'连续练习 {stats["streak"]} 天  /  本周 {stats["week_days"]} 天  /  {stats["week_seconds"] // 60} 分钟'
        if self._calendar_card.parent is self._section:
            self._calendar.refresh()
        else:
            self.refresh_chart()

    def refresh_chart(self):
        today = date.fromisoformat(self.app.day)
        if self._view_mode == 'week':
            start = today - timedelta(days=today.weekday())
            count = 7
            labels = list('一二三四五六日')
        else:
            start = today.replace(day=1)
            if self._view_mode == 'last_month':
                start = (start - timedelta(days=1)).replace(day=1)
            end = (start + timedelta(days=32)).replace(day=1)
            count = (end - start).days
            labels = [str(i + 1) for i in range(count)]
        entries = {entry['day']: entry for entry in self.app.entries}
        values = []
        for index in range(count):
            entry = entries.get((start + timedelta(days=index)).isoformat())
            values.append(round(self.app.store.elapsed(entry) / 60, 1) if entry and self._metric_mode == 'minutes'
                          else entry['done'] if entry else 0)
        unit = '分钟' if self._metric_mode == 'minutes' else '完成项'
        self._chart.draw(values, labels, unit)
        self._chart_label.text = f'每日练习趋势 ({unit})'

    def _set_view(self, mode):
        self._view_mode = mode
        for name, key in self._view_pills.items():
            key.set_active(name == mode)
        self.refresh_chart()

    def _set_metric(self, mode):
        self._metric_mode = mode
        for name, key in self._metric_pills.items():
            key.set_active(name == mode)
        self.refresh_chart()


class ChartWidget(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(size_hint=(1, None), **kwargs)
        self._data, self._labels = [], []
        self.bind(pos=self._draw, size=self._draw)
        appearance.bind(enhanced=self._draw)
        fx.surface(self, 'glass', theme.VFD_CYAN, cut=0)

    def draw(self, values, labels, ylabel):
        self._data, self._labels, self._ylabel = values, labels, ylabel
        self._draw()

    def _draw(self, *_):
        self.canvas.after.clear()
        if not self._data or self.width < dp(60) or self.height < dp(44):
            return
        margin_left, margin_bottom, margin_top = dp(42), dp(24), dp(20)
        chart_w = self.width - margin_left - dp(10)
        chart_h = self.height - margin_bottom - margin_top
        bar_count = len(self._data)
        step = chart_w / bar_count
        bar_w = max(dp(3), step * .62)
        max_val = max(self._data) or 1
        baseline_y = self.y + margin_bottom
        with self.canvas.after:
            Color(*theme.BORDER_DIM)
            Line(points=[self.x + margin_left, baseline_y,
                         self.x + margin_left + chart_w, baseline_y], width=1)
            for grid_i in range(1, 5):
                gy = baseline_y + chart_h * grid_i / 5
                Line(points=[self.x + margin_left, gy, self.x + margin_left + chart_w, gy], width=dp(.5))
            for i, value in enumerate(self._data):
                bar_h = value / max_val * chart_h
                bx = self.x + margin_left + i * step + step * .2
                segment_h, segment_gap = dp(5), dp(2)
                count = max(1, int(bar_h / (segment_h + segment_gap))) if value else 0
                for segment in range(count):
                    fx.draw_segment_glow(self.canvas.after, bx, baseline_y + segment * (segment_h + segment_gap),
                                         bar_w, segment_h, theme.VFD_CYAN, glow=segment == count - 1)
                if value > 0 and (bar_count <= 14 or i % max(1, bar_count // 10) == 0):
                    self._label(str(int(value)), bx + bar_w / 2, baseline_y + bar_h + dp(2), theme.VFD_CYAN, 11)
            for i, text in enumerate(self._labels):
                if bar_count <= 14 or i % max(1, bar_count // 10) == 0:
                    x = self.x + margin_left + i * step + step * .2 + bar_w / 2
                    self._label(text, x, baseline_y - dp(14), theme.TEXT_MUTED, 10)

    def _label(self, text, x, y, color, size):
        caption = CoreLabel(text=text, font_size=dp(size), color=color, font_name='Roboto')
        caption.refresh()
        texture = caption.texture
        with self.canvas.after:
            Color(*color)
            Rectangle(texture=texture, pos=(x - texture.width / 2, y), size=texture.size)
