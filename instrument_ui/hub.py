"""Practice center, skill reviews and weekly reports."""

from dataclasses import replace
from datetime import date, timedelta
import json
from threading import Thread
from time import monotonic

from kivy.clock import Clock
from kivy.metrics import dp

from ai_coach import request_coach
from curriculum import EXERCISES
from guitar_guides import CHORDS
from lesson_tabs import lesson_tab
from practice_loops import Clip, LoopPlan
from weekly_report import NODES, AREAS, summarize_week
from .focus import _button, _label
from .guitar_diagram import GuitarDiagram
from .lab import ListeningLab
from .songs import Songs, integer
from .studio import StudioDialog, TakeBrowser, CYAN, ORANGE, paragraph, picker, entry


class PracticeCenter(StudioDialog):
    def __init__(self, app):
        super().__init__('练习中心', 476)
        self.app = app
        self.body.add_widget(paragraph('听音与动作', CYAN, 15))
        self.line(
            _button('单音与节奏', lambda: self.lab('单音'), CYAN),
            _button('推弦与揉弦', lambda: self.lab('全音推弦')),
        )
        self.line(
            _button('止音检测', lambda: self.lab('止音')),
            _button('速度突破', lambda: SpeedSession(app).open()),
        )
        self.body.add_widget(paragraph('曲目与能力', CYAN, 15))
        self.line(
            _button('我的曲目', lambda: Songs(app).open(), ORANGE, kind='command'),
            _button('录音回听', lambda: TakeBrowser(app).open()),
        )
        self.line(
            _button('技能树', lambda: SkillTree(app).open()),
            _button('一分钟换和弦', lambda: ChordMinute(app).open()),
        )
        self.line(_button('本周复盘与下周计划', lambda: WeeklyReport(app).open(), CYAN))
        self.body.add_widget(paragraph('数据管理', CYAN, 15))
        self.line(_button('备份与恢复', self.backup))
        self.status.text = '所有练习可离线使用。实测需要主动开启麦克风。'

    def lab(self, mode):
        ListeningLab(self.app, mode=mode).open(animation=False)

    def backup(self):
        from .migration import Migration

        Migration(self.app).open(animation=False)


class Intervals(LoopPlan):
    def beats(self):
        for point in super().beats():
            if point.kind == 'play' and point.iteration % 2:
                yield replace(point, bpm=self.fast)
            else:
                yield point


class SpeedSession(StudioDialog):
    def __init__(self, app):
        super().__init__('速度突破  /  短冲刺', 620)
        self.app = app
        app.active_tool = self
        self.metro = app.metronome
        self.metro.stop()
        self.before = (self.metro.bpm, self.metro.signature, self.metro.division, self.metro.accents[:])
        self.mode = picker(['交替拨弦', '相邻跨弦', '击勾弦'], 0)
        self.line(self.mode)
        self.body.add_widget(
            paragraph('奇数轮短冲刺，偶数轮慢练纠错。共 3 组，每轮一小节，轮间休息 2 拍。', CYAN)
        )
        self.fast, self.slow = entry('80', numeric=True), entry('55', numeric=True)
        self.line(_label('冲刺', 12), self.fast, _label('慢练', 12), self.slow)
        self.sheet = GuitarDiagram(
            'picking', lesson=lesson_tab(1, 'picking'), expanded=True, size_hint_y=None, height=dp(164)
        )
        self.body.add_widget(self.sheet)
        self.mode.bind(text=self.preview)
        self.line(_button('动作示范', self.demonstrate), _button('开始训练', self.start, ORANGE))
        self.line(_button('停止', self.pause_media), _button('记录冲刺', self.save, CYAN))
        self.event = Clock.schedule_interval(self.tick, 0.04)
        self.last = None
        self.preview()

    def preview(self, *_):
        self.stage = (1, 3, 4)[self.mode.values.index(self.mode.text)]
        self.sheet.lesson = lesson_tab(self.stage, 'picking')
        self.sheet.active = None
        self.sheet.draw()
        self.status.text = '只记录实际完成的冲刺速度，稳定速度仍按同速两轮自检计算。'

    def demonstrate(self):
        self.pause_media()
        self.app.open_drill((5, 27, 14)[self.mode.values.index(self.mode.text)])

    def start(self):
        try:
            slow, fast = integer(self.slow), integer(self.fast)
            if not 30 <= slow < fast <= 300:
                raise ValueError('速度应在 30–300 之间，冲刺需高于慢练。')
        except ValueError as error:
            self.status.text = str(error)
            return
        self.last = None
        plan = Intervals(Clip(self.stage, 'picking', 1, 4), slow, 6, 2)
        plan.fast = fast
        self.metro.start_loop(plan)
        self.mode.disabled = self.fast.disabled = self.slow.disabled = True

    def tick(self, _):
        if not self.mode.disabled:
            return
        m = self.metro
        pos = m.position()
        point = m.loop_point
        if m.loop_finished:
            self.last = (self.mode.text, integer(self.fast), integer(self.slow))
            self.pause_media()
            self.status.text = '已播完 3 组。实际完成后可记录冲刺。'
        elif point:
            phase = {'count': '预备', 'rest': '休息', 'play': '冲刺' if point.iteration % 2 else '慢练'}[
                point.kind
            ]
            self.status.text = f'{phase}  ·  {point.iteration}/6  ·  {point.bpm} BPM'
            active = self.sheet.lesson.position(*pos) if pos else None
            if self.sheet.active != active:
                self.sheet.active = active
                self.sheet.draw()

    def save(self):
        if not self.last:
            self.status.text = '先完成一组训练。'
            return
        name, fast, slow = self.last
        self.app.journal.log('冲刺', name, fast, 'BPM', f'慢练 {slow} BPM，3 组')
        self.status.text = '本次冲刺已存入周报。'
        self.last = None

    def pause_media(self):
        self.metro.stop()
        self.metro.bpm, self.metro.signature, self.metro.division, self.metro.accents = self.before
        self.mode.disabled = self.fast.disabled = self.slow.disabled = False

    def on_dismiss(self):
        self.event.cancel()
        self.pause_media()
        self.app.active_tool = None


class ChordMinute(StudioDialog):
    def __init__(self, app):
        super().__init__('一分钟和弦转换', 414)
        self.app = app
        names = list(CHORDS)
        self.a = picker(names, names.index('Em'))
        self.b = picker(names, names.index('Am'))
        self.line(self.a, _label('⇄', 16), self.b)
        self.body.add_widget(
            paragraph('仅统计按时换好、发声干净的转换。可边练边点计数，也可结束后填写有效次数。')
        )
        self.count = entry('0', numeric=True)
        self.line(self.count, _button('有效 +1', self.add, CYAN))
        self.line(_button('开始 60 秒', self.start, ORANGE), _button('保存结果', self.save, CYAN))
        self.end = None
        self.event = Clock.schedule_interval(self.tick, 0.2)

    def start(self):
        if self.a.text == self.b.text:
            self.status.text = '请选择两个不同的和弦。'
            return
        self.end = monotonic() + 60
        self.a.disabled = self.b.disabled = True
        self.count.text = '0'
        self.tick(0)

    def add(self):
        if self.end and monotonic() < self.end:
            self.count.text = str(int(self.count.text[:4] or '0') + 1)

    def tick(self, _):
        if self.end:
            left = self.end - monotonic()
            self.status.text = f'剩余 {int(left) + 1} 秒' if left > 0 else '时间到，请核对有效转换次数。'

    def save(self):
        if (
            not self.end
            or monotonic() < self.end
            or not self.count.text.isdecimal()
            or len(self.count.text) > 3
        ):
            self.status.text = '请完成一分钟计时并填写有效次数。'
            return
        self.app.journal.log(
            '和弦', self.a.text + ' ↔ ' + self.b.text, int(self.count.text), '次/分', '有效转换'
        )
        self.end = None
        self.a.disabled = self.b.disabled = False
        self.status.text = '已记录本组和弦成绩。'

    def on_dismiss(self):
        self.event.cancel()


class SkillTree(StudioDialog):
    def __init__(self, app):
        super().__init__('技能树  /  五阶段', 704)
        self.app = app
        self.refresh()

    def refresh(self):
        self.body.clear_widgets()
        due = 0
        for stage, name, area, drill, check in NODES:
            skill = self.app.journal.get('skill', name)
            if skill and skill['due'] <= self.app.day:
                due += 1
            state = (
                ('复习到期' if skill['due'] <= self.app.day else '复习 ' + skill['due'][5:])
                if skill
                else '待练'
            )
            self.body.add_widget(paragraph(f'{stage:02d}   {name}   ·   {state}', CYAN, 14))
            self.body.add_widget(paragraph(check, size=12))
            self.line(
                _button('示范', lambda d=drill: self.app.open_drill(d)),
                _button(
                    '练习', lambda a=area: self.app.open_exercise(next(e for e in EXERCISES if e.key == a))
                ),
                _button('巩固', lambda n=name: self.mark(n, False)),
                _button('通过', lambda n=name: self.mark(n, True), ORANGE),
            )
        self.status.text = f'到期 {due} 项  ·  巩固后隔天复习，通过后逐步延长。'

    def mark(self, name, passed):
        self.app.journal.skill(name, passed, date.fromisoformat(self.app.day))
        self.refresh()


class WeeklyReport(StudioDialog):
    def __init__(self, app):
        super().__init__('能力周报', 690)
        self.app = app
        self.monday = app.review_week
        self.refresh()

    def refresh(self):
        self.body.clear_widgets()
        self.scroll.scroll_y = 1
        r = self.report = summarize_week(self.app.store, self.app.journal, self.monday)
        self.line(
            _button('上一周', lambda: self.change(-7)),
            _label(r.start[5:] + ' – ' + r.end[5:], 12),
            _button('下一周', lambda: self.change(7)),
        )
        self.body.add_widget(
            paragraph(
                f'{r.payload["训练分钟"]} 分钟  ·  {r.payload["自检次数"]} 次自检  ·  {r.payload["达标次数"]} 次达标',
                CYAN,
            )
        )
        for name, text in (
            ('进步', r.gain),
            ('卡点', r.weakness),
            ('下周建议', f'优先练{AREAS[r.focus]}。先慢练不稳的拍点，再接回整句。'),
        ):
            self.body.add_widget(paragraph(name, ORANGE, 15))
            self.body.add_widget(paragraph(text))
        self.line(_button('原始记录', self.evidence), _button('预览下轮计划', self.propose, CYAN))
        self.line(_button('可选 AI 解读与记忆', lambda: CoachPreview(self.app, self.report).open()))
        self.body.add_widget(paragraph('分项指标  /  各项最近一次', CYAN, 14))
        for metric in r.metrics or ['暂无分项数据。完成一分钟和弦转换、实测或曲目练习后可在此查看。']:
            self.body.add_widget(paragraph(metric))
        self.status.text = '统计在本机完成，实测参考和自检分别标注。'

    def change(self, days):
        self.monday += timedelta(days=days)
        self.refresh()

    def evidence(self):
        view = StudioDialog('原始记录')
        for row in self.report.records or ['本周没有记录。']:
            view.body.add_widget(paragraph(row))
        view.open()

    def propose(self):
        app = self.app
        dialog = StudioDialog('预览下一轮  /  30 分钟', 500)
        choice = picker(list(AREAS.values()), list(AREAS).index(self.report.focus))
        dialog.line(choice)
        preview = paragraph('', CYAN)
        dialog.body.add_widget(preview)

        def selected():
            return next(k for k, v in AREAS.items() if v == choice.text)

        def refresh(*_):
            plan = app.store.preview(app.day, 'm30', focus_choice=selected())
            preview.text = '\n'.join(
                f'{plan.lesson(k).title}  ·  {n} 分钟' for k, n in plan.minutes.items()
            )

        def save():
            app.pending_plan = app.journal.save('proposal', id='next', focus=selected())
            self.status.text = '已保存下轮建议，可在开始前调整。'
            dialog.dismiss()
            if not app.plan:
                app.preferred_mode = None
                app.shell._warmup.refresh()

        choice.bind(text=refresh)
        refresh()
        dialog.status.text = '现有计划保持不变。开始新一轮时可更换重点。'
        dialog.actions(_button('不采用', dialog.dismiss), _button('下轮采用', save, ORANGE))
        dialog.open()


class CoachPreview(StudioDialog):
    def __init__(self, app, report):
        super().__init__('可选 AI 解读', 650)
        self.app, self.report = app, report
        self.answer = paragraph('', CYAN)
        self.body.add_widget(
            paragraph(
                '点发送后，仅将下面的指令和汇总发送给已配置的模型。录音、曲名、笔记与聊天记录均排除。'
            )
        )
        self.payload = paragraph('')
        self.body.add_widget(self.payload)
        self.send_key = _button('确认发送', self.send, ORANGE)
        self.line(self.send_key, _button('清除周报记忆', self.clear))
        self.body.add_widget(self.answer)
        self.refresh()

    def refresh(self):
        previous = self.app.journal.get('memory', 'week')
        data = {'本周': self.report.payload}
        if previous:
            data['上次同意发送的周报'] = previous['metrics']
        self.payload.text = (
            '根据汇总给出一个进步点、一个卡点、一条练习建议。证据不足时请明确说明。\n'
            + json.dumps(data, ensure_ascii=False, indent=2)
        )
        config = self.app.coach_config
        self.status.text = (
            f'目标  ·  {config.model}  ·  {config.base}'
            if config.is_configured
            else '未配置在线服务。本地周报可正常使用。'
        )

    def clear(self):
        self.app.journal.remove('memory', 'week')
        self.refresh()
        self.answer.text = '已清除上次发送的汇总。'

    def send(self):
        config = self.app.coach_config
        if not config.is_configured:
            self.status.text = '请先在助教设置中配置模型。'
            return
        self.send_key.disabled = True
        self.answer.text = '正在请求解读…'
        message = self.payload.text
        self.app.journal.save('memory', id='week', metrics=self.report.payload)

        def run():
            try:
                text = request_coach(config, [dict(role='user', content=message)])['content']
            except Exception:
                text = '在线解读不可用，请查看本地周报。'

            def finish(_):
                self.send_key.disabled = False
                self.answer.text = text or '模型没有返回内容。'
                self.scroll.scroll_y = 0

            Clock.schedule_once(finish)

        Thread(target=run, daemon=True).start()
