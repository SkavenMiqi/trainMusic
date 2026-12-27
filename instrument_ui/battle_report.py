from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.metrics import dp
from kivy.graphics import Color, Rectangle, Line
from . import theme
from . import sounds


def show_battle_report(app):
    attempts = app.store.round_attempts(app.day)
    minutes, seconds = divmod(app.store.round_elapsed(app.timer_session), 60)
    lines = ['[color=#ff4b3e][b]MISSION COMPLETE / 今日练习完成[/b][/color]',
             f'完成 {len(app.plan)} 项  ·  计划 {app.daily_plan.total} 分钟  ·  用时 {minutes:02d}:{seconds:02d}',
             f'本轮自检 {len(attempts)} 次  ·  达标 {sum(row["clean"] for row in attempts)} 次',
             '点击「今日任务」写下笔记，回顾今天的练习。']
    content = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(16))
    with content.canvas.before:
        Color(*theme.CHASSIS)
        report_bg = Rectangle(pos=content.pos, size=content.size)
        Color(*theme.METAL_LIGHT)
        report_border = Line(rectangle=(content.x, content.y, content.width, content.height), width=dp(1))
    content.bind(
        pos=lambda _, p: (setattr(report_bg, "pos", p),
                          setattr(report_border, "rectangle", (p[0], p[1], content.width, content.height))),
        size=lambda _, s: (setattr(report_bg, "size", s),
                           setattr(report_border, "rectangle", (content.x, content.y, s[0], s[1]))),
    )
    report = Label(text="\n".join(lines), markup=True, color=theme.TEXT_PRIMARY,
                   font_size=dp(13), halign="center", valign="middle")
    report.bind(size=report.setter("text_size"))
    content.add_widget(report)
    close_btn = Button(text="ACKNOWLEDGE / 继续", size_hint_y=None, height=dp(42),
                       background_normal="", background_color=theme.VFD_ORANGE,
                       color=(0.05,0.05,0.08,1), font_size=dp(13), bold=True)
    popup = Popup(title="", content=content, size_hint=(0.82, 0.55), background="",
                  background_color=(0, 0, 0, 0), separator_color=(0,0,0,0),
                  title_color=theme.TEXT_PRIMARY)
    close_btn.bind(on_release=popup.dismiss)
    content.add_widget(close_btn)
    sounds.play_explosion()
    popup.open()
