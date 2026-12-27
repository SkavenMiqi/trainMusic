"""Offline reference feedback. A user gesture is required before opening the input."""

from dataclasses import replace
from pathlib import Path
from statistics import median
from threading import Thread
from time import monotonic
import wave

from kivy.clock import Clock
from kivy.core.audio import SoundLoader
from kivy.graphics import Color, Line, Rectangle
from kivy.metrics import dp
from kivy.uix.widget import Widget
from kivy.utils import platform

from lab_audio import Calibration, Probe, RATE, pulse_track, routes
from lesson_tabs import lesson_tab
from performance import analyze, bend, calibrate, curve, db, release, targets, vibrato
from practice_loops import Clip, LoopPlan
from tuner import note_name
from . import theme
from .focus import _button
from .guitar_diagram import GuitarDiagram
from .studio import StudioDialog, CYAN, ORANGE, paragraph, picker

MODES = {
    '单音': (2, '预备四拍后，按谱独立拨响每个音。仅分析标准调弦的清音单音。'),
    '全音推弦': (16, '原音保持约 0.3 秒，推高两个半音并保持，再回到原音。'),
    '半音推弦': (16, '原音保持约 0.3 秒，推高一个半音并保持，再回到原音。'),
    '揉弦': (17, '先稳住原音，再均匀揉弦 3 秒。'),
    '止音': (24, '第一拍拨响，第二拍止音。检测第二拍是否仍有余音。'),
}


class Trace(Widget):
    def __init__(self, values, goal):
        super().__init__(size_hint_y=None, height=dp(108))
        self.values, self.goal = values, goal
        self.bind(pos=self.draw, size=self.draw)

    def draw(self, *_):
        self.canvas.clear()
        span = max(65, self.goal + 35, max(abs(x) for x in self.values if x is not None))

        def y(v):
            return self.y + self.height * (0.12 + 0.76 * v / span if self.goal else 0.5 + 0.43 * v / span)

        with self.canvas:
            Color(*theme.DISPLAY_GLASS)
            Rectangle(pos=self.pos, size=self.size)
            Color(*ORANGE)
            Line(points=(self.x, y(self.goal), self.right, y(self.goal)), dash_length=5, dash_offset=4)
            Color(*CYAN)
            chain = []
            for i, v in enumerate(self.values + [None]):
                if v is None:
                    if len(chain) > 2:
                        Line(points=chain, width=dp(1.1))
                    chain = []
                else:
                    chain.extend((self.x + i * self.width / len(self.values), y(v)))


class ListeningLab(StudioDialog):
    def __init__(self, app, focus=None, mode='单音'):
        super().__init__('听音与技巧训练', 702)
        self.app, self.focus = app, focus
        self.mode, self.job, self.audio, self.analysis = mode, None, None, None
        self.closed, self.saved, self.blind = False, False, False
        self.cal = Calibration(app.user_data_dir)
        self.path = Path(app.user_data_dir) / 'lab-preview.wav'
        self.route = None
        self.app.lab = self
        self.plan = (
            replace(focus.recording_plan(), repeats=1, count_in=True, step=0, rest=0, connect=False)
            if focus
            else LoopPlan(Clip.whole(1, 'picking'), 60, 1)
        )
        if app.metronome.running:
            app.metronome.pause()
        self.menu()
        self.event = Clock.schedule_interval(self.poll, 0.04)

    def menu(self, *_):
        self.analysis = None
        self.stop_sound()
        self.body.clear_widgets()
        self.scroll.scroll_y = 1
        self.devices = routes(platform)
        self.route = next(
            (r for r in self.devices if r == self.route or self.cal.read(r)),
            self.devices[0] if self.devices else None,
        )
        self.body.add_widget(paragraph('01    输入与延迟校准', CYAN, 15))
        if self.devices:
            labels = [f'{i + 1}  {r.name[:17]}  ·  {r.api}' for i, r in enumerate(self.devices)]
            device = picker(labels, self.devices.index(self.route))
            device.bind(text=lambda _, v: self.select(self.devices[labels.index(v)]))
            self.line(device)
        self.info = paragraph('')
        self.body.add_widget(self.info)
        self.select(self.route)
        self.line(_button('刷新设备', self.menu), _button('开始校准', lambda: self.request('校准'), CYAN))
        self.body.add_widget(
            paragraph('校准时请安静，让麦克风听到三声节拍，或接入声卡回环。测评时避免外放串音。', size=12)
        )
        self.body.add_widget(paragraph('02    选择练习', CYAN, 15))
        selector = picker(list(MODES), list(MODES).index(self.mode))
        selector.bind(text=self.change)
        self.line(selector, _button('动作图解', lambda: self.app.open_drill(MODES[self.mode][0]), CYAN))
        self.description = paragraph('')
        self.body.add_widget(self.description)
        self.change(None, self.mode)
        self.body.add_widget(
            paragraph('未采集时可查看示范。测评结果仅作参考，原始音频只用于本次回听。', size=12)
        )
        self.line(_button('开始实测', lambda: self.request(self.mode), ORANGE, kind='command'))
        self.status.text = '仅点击校准或实测后使用麦克风。'

    def change(self, _, value):
        self.mode = value
        title = (
            self.plan.clip.name + '  ·  ' + self.plan.clip.label + f'  ·  {self.plan.bpm} BPM\n'
            if value == '单音'
            else ''
        )
        self.description.text = title + MODES[value][1]

    def select(self, route):
        self.route = route
        profile = self.cal.read(route)
        if not route:
            self.info.text = '未找到可用的输入与输出设备，仍可查看图解。'
        else:
            info = f'输出  ·  {route.output}\n'
            self.info.text = info + (
                f'底噪 {db(profile["noise"])} dBFS  ·  往返 {profile["delay"]} ms'
                if profile
                else '尚未校准或设备已变更，请重新校准。'
            )

    def request(self, mode):
        if self.job or self.closed:
            return
        if not self.route or self.route not in routes(platform):
            self.status.text = '输入设备已变更，请刷新后重新校准。'
            return
        if self.app.recorder or self.app.tuner or self.app.page_coach.panel:
            self.status.text = '请先结束录音、调音或语音提问。'
            return
        if mode != '校准' and not self.cal.read(self.route):
            self.status.text = '请先完成当前设备校准。'
            return
        if mode == '单音':
            try:
                targets(self.plan)
                if self.app.tuning != '标准 EADGBE':
                    raise ValueError('请先使用标准调弦。')
            except ValueError as error:
                self.status.text = str(error)
                return
        if platform == 'android':
            from android.permissions import Permission, check_permission, request_permissions

            if not check_permission(Permission.RECORD_AUDIO):
                request_permissions(
                    [Permission.RECORD_AUDIO],
                    lambda _, yes: Clock.schedule_once(
                        lambda dt: self.begin(mode) if yes and all(yes) else self.denied()
                    ),
                )
                return
        self.begin(mode)

    def denied(self):
        self.status.text = '没有麦克风权限，可以继续手动练习。'

    def begin(self, mode):
        if self.closed or self.job:
            return
        self.stop_sound()
        self.saved, self.analysis = False, None
        self.active = mode
        self.body.clear_widgets()
        self.scroll.scroll_y = 1
        self.body.add_widget(paragraph(mode + '  ·  ' + self.route.name, CYAN))
        self.body.add_widget(paragraph('请保持安静，等待三次节拍。' if mode == '校准' else MODES[mode][1]))
        self.guide = None
        if mode == '单音':
            clip = self.plan.clip
            self.guide = GuitarDiagram(
                clip.key,
                lesson=lesson_tab(clip.stage, clip.key),
                expanded=True,
                size_hint_y=None,
                height=dp(166),
            )
            self.guide.selection = clip.first, clip.last
            self.body.add_widget(self.guide)
        self.reading = paragraph('正在打开输入…', ORANGE, 16)
        self.body.add_widget(self.reading)
        self.line(_button('取消采集', self.cancel))
        self.status.text = '采集中  ·  关闭会立即停止'
        self.job = Probe(self.route, pulse_track(mode, self.plan))
        self.job.start()

    def cancel(self):
        if self.job:
            self.job.close()
            self.job = None
        if not self.closed:
            self.menu()

    def poll(self, _):
        job = self.job
        if not job:
            return
        if not job.done.is_set():
            if job.origin is not None:
                t = max(0, monotonic() - job.origin)
                if self.guide:
                    beat = t * self.plan.bpm / 60
                    i = (
                        int((beat - 4) * self.plan.clip.division)
                        + (self.plan.clip.first - 1) * self.plan.clip.division
                    )
                    i = i if beat >= 4 and i < self.plan.clip.last * self.plan.clip.division else None
                    if i != self.guide.active:
                        self.guide.active = i
                        self.guide.draw()
                    cue = f'预备 {int(beat) + 1}/4' if beat < 4 else '跟拍'
                elif self.active == '校准':
                    cue = '校准'
                elif t < 4:
                    cue = f'预备 {int(t) + 1}/4'
                elif self.active == '止音':
                    cue = '第一拍  拨弦' if t < 5 else '止音  保持安静'
                else:
                    cue = '现在弹奏'
                self.reading.text = f'{cue}  ·  {db(job.level)} dBFS  ·  {t:.1f} 秒'
            return
        self.job = None
        self.body.clear_widgets()
        self.status.text = '正在分析…'
        self.line(_button('返回设置', self.menu))
        if job.error:
            self.status.text = job.error
            return
        self.analysis = job

        def work():
            try:
                result = self.evaluate(job)
            except Exception as error:
                result = str(error) if isinstance(error, ValueError) else '无法分析，请重新校准。'
            Clock.schedule_once(lambda _: self.report(job, result))

        Thread(target=work, daemon=True).start()

    def evaluate(self, job):
        samples = job.samples()
        if self.active == '校准':
            return calibrate(samples)
        profile = self.cal.read(job.route)
        if not profile:
            raise ValueError('请重新校准。')
        if self.active == '单音':
            return analyze(samples, self.plan, profile)
        start = (4000 + profile['delay']) * 8
        sample = samples[start : start + 32000]
        if self.active == '止音':
            return release(sample, profile['noise'])
        midi, values = curve(sample, profile['noise'])
        goal = {'全音推弦': 200, '半音推弦': 100}.get(self.active, 0)
        return midi, values, goal, bend(values, goal) if goal else vibrato(values)

    def report(self, job, result):
        if self.closed or self.analysis is not job:
            return
        if self.active == '校准' and isinstance(result, dict):
            try:
                self.cal.save(job.route, result)
                self.menu()
                self.status.text = f'校准成功  ·  三次回声极差 {result["spread"]} ms'
            except OSError:
                self.status.text = '无法保存校准结果。'
            return
        self.body.clear_widgets()
        self.scroll.scroll_y = 1
        self.line(
            _button('返回设置', self.menu), _button('重新测量', lambda: self.request(self.active), CYAN)
        )
        self.status.text = '实测参考  ·  不自动记分'
        if self.active != '校准':
            self.line(_button('回听本次', self.replay, CYAN))
        if isinstance(result, str):
            self.body.add_widget(paragraph(result, ORANGE))
            return
        if self.active == '单音':
            good = sum(h.state == '正确' for h in result)
            timing = [abs(h.offset) for h in result if h.offset is not None]
            error = round(median(timing))
            self.body.add_widget(
                paragraph(f'音高命中 {good}/{len(result)}  ·  起音绝对偏差中位数 {error} ms', CYAN)
            )
            worst = max(result, key=lambda h: h.priority)
            if worst.priority:
                self.body.add_widget(paragraph('先练这里  ·  ' + worst.text, ORANGE))
                if self.focus:
                    self.line(_button('循环重练这一拍', lambda: self.retry(worst.target.beat), CYAN))
            for hit in result:
                self.body.add_widget(paragraph(hit.text))
            record = ('节奏', self.plan.clip.name, error, 'ms', '  /  '.join(h.text for h in result))
        elif self.active == '止音':
            txt = (
                '休止拍仍有余音' if result['audible'] else '未发现明显余音'
            ) + f'  ·  相对峰值 {result["remaining"]} dB'
            self.body.add_widget(paragraph(txt, CYAN))
            record = ('止音', '第二拍', result['remaining'], 'dB', txt)
        else:
            midi, values, goal, data = result
            if not self.blind:
                self.body.add_widget(Trace(values, goal))

            def toggle():
                self.blind = not self.blind
                self.report(job, result)

            self.line(_button('显示音高曲线' if self.blind else '隐藏提示听辨', toggle))
            if goal:
                arrival = (
                    str(data['arrival_ms']) + ' ms' if data['arrival_ms'] is not None else '未稳定到达'
                )
                txt = (
                    f'{note_name(midi)} → {note_name(midi + goal // 100)}  ·  {data["state"]}  ·  峰值 {data["peak"]} 音分\n'
                    f'到达 {arrival}  ·  保持 {data["hold_ms"]} ms  ·  结束 {data["end"]:+d} 音分'
                )
                record = ('推弦', self.active, data['hold_ms'], 'ms', txt)
            else:
                txt = f'宽度 {data["width"]} 音分  ·  {data["hz"]} 次/秒  ·  周期变异 {data["variation"]}%'
                record = ('揉弦', self.active, data['width'], '音分', txt)
            if not self.blind:
                self.body.add_widget(paragraph(txt, CYAN))
        if not self.saved:
            self.line(_button('加入本地周报', lambda: self.log(record), ORANGE))

    def log(self, record):
        if not self.saved:
            self.app.journal.log(*record, source='实测参考')
            self.saved = True
        self.status.text = '已记录参考指标，未改变技能等级。'

    def retry(self, beat):
        self.dismiss(animation=False)
        self.focus.apply_loop(
            replace(self.plan, clip=replace(self.plan.clip, first=beat, last=beat), repeats=4), True
        )

    def stop_sound(self):
        if self.audio:
            self.audio.stop()
            self.audio.unload()
            self.audio = None

    def replay(self):
        self.stop_sound()
        try:
            with wave.open(str(self.path), 'wb') as f:
                f.setparams((1, 2, RATE, 0, 'NONE', ''))
                f.writeframes(self.analysis.data)
            self.audio = SoundLoader.load(str(self.path))
            if self.audio:
                self.audio.play()
                return
        except (OSError, wave.Error):
            pass
        self.status.text = '无法回听，请检查可用空间和输出设备。'

    def on_dismiss(self):
        self.closed = True
        self.cancel()
        self.event.cancel()
        self.stop_sound()
        self.path.unlink(missing_ok=True)
        self.app.lab = None
