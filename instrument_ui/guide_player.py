"""Offline electric guitar demonstrations with a shared play/step control."""
from pathlib import Path

from kivy.clock import Clock
from kivy.graphics.texture import Texture
from kivy.metrics import dp
from kivy.properties import StringProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.image import Image
from kivy.uix.label import Label

from guitar_guides import GUIDES
from . import theme
from .controls import MechanicalButton, SmokedDisplay
from .guitar_diagram import GuitarDiagram, SCALE_PATH

try:
    from PIL import Image as GifImage
except ImportError:  # Older desktop installations can still use all the diagrams.
    GifImage = None


DEMO_DIR = Path(__file__).resolve().parents[1] / 'assets' / 'guitar' / 'demos'
DEMOS = {
    'rhythm': ('palm_mute', 'mute'),
    'chords': ('chords',),
    'fretboard': ('scale',),
    'drill-6': ('mute',),
    'drill-8': ('palm_mute',),
    'drill-13': ('scale',),
    'drill-14': ('hammer', 'pull'),
    'drill-17': ('vibrato',),
    'drill-22': ('sweep',),
    'drill-23': ('harmonic',),
    'drill-24': ('mute', 'palm_mute'),
    'drill-26': ('mute',),
    'drill-28': ('chords',),
}

# One entry per source file. A lesson may link to more than one demonstration.
GALLERY = (
    ('palm_mute', 8, '掌根闷音'),
    ('mute', 24, '双手制音'),
    ('hammer', 14, '击弦'),
    ('pull', 14, '勾弦'),
    ('vibrato', 17, '揉弦'),
    ('sweep', 22, '扫拨琶音'),
    ('harmonic', 23, '人工泛音'),
    ('chords', 28, 'C G D 换位'),
    ('scale', 13, '五声音阶把位'),
)


def available(clip):
    return GifImage is not None and (DEMO_DIR / f'{clip}.gif').is_file()


def demo_thumbnail(clip):
    # Only decode the first frame for the grid. No running animation timers.
    with GifImage.open(DEMO_DIR / f'{clip}.gif') as gif:
        texture = Texture.create(size=gif.size, colorfmt='rgba')
        texture.flip_vertical()
        texture.blit_buffer(gif.convert('RGBA').tobytes(), colorfmt='rgba', bufferfmt='ubyte')
    return Image(texture=texture, fit_mode='contain')


_CLIPS = {
    'lesson': ('今日谱', ''),
    'diagram': ('步骤图', ''),
    'palm_mute': ('闷音实拍', '掌根轻搭琴桥附近，听短而有音高的声音'),
    'mute': ('止音实拍', '观察手指触弦、止住余音的时机'),
    'hammer': ('击弦实拍', '只拨第一音，另一指快速击下'),
    'pull': ('勾弦实拍', '保留低品指，高品指轻勾后离弦'),
    'vibrato': ('揉弦实拍', '先稳住原音，再小幅推回'),
    'sweep': ('扫拨实拍', '拨片连续过弦，每次只让一个音响'),
    'harmonic': ('泛音实拍', '拨片刚离弦，拇指侧面轻擦同一根弦'),
    'chords': ('换和弦', 'Z 食指 · M 中指 · R 无名指 · K 小指'),
    'scale': ('指板全图', '红色 6 是小调主音，数字表示相对大调音级'),
}
_BEND = ('第 3 弦 7 品  ·  听 D', '第 3 弦 9 品  ·  记住目标音 E',
         '回到 7 品  ·  相邻手指一起支撑', '留在 7 品  ·  推到 E 的音高', '先止音，再把弦放回原位')
_CHORD_GROUPS = (('Em', 'Am'), ('G', 'D', 'C'), ('E5', 'G5', 'A5', 'C5'))
_POWER_ROOTS = {'drill-20': (3, 5, 8, 3), 'drill-21': (3, 5, 7, 3)}
# Held shapes of the bundled 132-frame chords.gif. The other frames are transitions.
_LANDINGS = ((0, 'G'), (31, 'C'), (66, 'D'), (101, 'C'))
_STEPS = {
    'drill-14': ('3 弦 5 品  ·  拨一次', '击到 7 品  ·  不拨弦', '勾回 5 品  ·  保留食指', '轻触止音'),
    'drill-15': ('3 弦 5 品  ·  拨一次', '滑到 7 品  ·  持续按弦', '滑回 5 品  ·  不重新拨弦', '轻触止音'),
    'drill-16': _BEND,
    'drill-17': ('第 3 弦 14 品  ·  稳住 A', '小幅推弦', '规律回落', '停在原音 A'),
    'drill-22': ('3 弦 5 品 C  ·  靠向 2 弦', '2 弦 5 品 E  ·  止住 3 弦',
                 '1 弦 5 品 A  ·  止住 2 弦', '全部止音'),
    'drill-23': ('3 弦 5 品  ·  下拨', '拇指随即擦弦离开', '轻揉泛音', '止音'),
    'drill-24': ('3 弦 5 品  ·  下拨', '松压止音  ·  食指腹贴住细弦',
                 '再次下拨  ·  掌侧管住粗弦', '松压止音  ·  听邻弦'),
    'drill-26': ('清音  ·  6 弦 5 品', '止音  ·  听余响', '轻失真  ·  6 弦 5 品', '止音  ·  听闲弦'),
    'drill-27': ('4 弦 5 品  ·  下拨', '4 弦 7 品  ·  上拨', '3 弦 5 品  ·  下拨，止住 4 弦', '3 弦 7 品  ·  上拨'),
    'drill-29': ('6 弦 5 品  ·  A2', '4 弦 7 品  ·  A3', '1 弦 5 品  ·  A4', '4 弦 7 品  ·  A3'),
    'drill-30': ('前段第 3 拍  ·  6 弦 3 品', '前段第 4 拍  ·  6 弦 5 品', '后段第 1 拍  ·  A5', '后段第 2 拍  ·  止音'),
}


def _cue(key, index):
    if key == 'fretboard':
        string, fret, note = SCALE_PATH[index]
        return f'{string} 弦 {fret} 品  ·  {note}  ·  {"根音" if note == "A" else "边弹边唱"}'
    if key in _STEPS:
        return _STEPS[key][index]
    value = GUIDES[key].strings[index]
    if key in ('setup', 'drill-0', 'drill-1'):
        return f'单拨第 {6 - index} 弦  ·  {value}  ·  其余弦止音'
    if key in ('picking', 'drill-2', 'drill-3'):
        finger = ('食指', '中指', '无名指', '小指')[int(value) - 1]
        return f'{finger}按 {value} 品  ·  {"上拨 U" if index % 2 else "下拨 D"}'
    if key in ('song', 'drill-18'):
        if value == '–':
            return '第 2 拍  ·  止音'
        fret = f'{value} 品' if value != '0' else '空弦'
        return f'第 {index // 4 + 1} 小节  ·  第 {index % 4 + 1} 拍  ·  6 弦{fret}'
    if key in ('rhythm', 'drill-7'):
        beat = f'{index // 2 + 1} {"和" if index % 2 else "拍"}'
        motion = '上' if index % 2 else '下'
        return f'{beat}  ·  ' + (f'止音，向{motion}空挥' if value == '–' else f'{motion}拨')
    if key in ('drill-4', 'drill-5', 'drill-6', 'drill-8'):
        return {'D': '下拨', 'U': '上拨', '–': '止音', 'PM': '掌根闷音', 'O': '开放音'}[value]
    if key in ('drill-9', 'drill-10'):
        return '重拍' if index % 3 == 0 else '轻拍'
    if key in ('drill-11', 'drill-12'):
        return f'第 {6 if key == "drill-11" else 5} 弦  ·  {value[1:]} 品  ·  {value[0]}'
    if key == 'drill-25':
        return '下拨  ·  3 弦往 2 弦方向' if value == 'D' else '上拨  ·  3 弦往 4 弦方向'
    return '休止' if value == '–' else f'第 {index + 1} 步  ·  {value}'


def _button(text, handler, kind='inset'):
    key = MechanicalButton(text=text, kind=kind, color=theme.TEXT_PRIMARY,
                           font_size=dp(12), glow_color=theme.VFD_CYAN)
    key.bind(on_release=lambda *_: handler())
    return key


class GuidePlayer(BoxLayout):
    """A silent visual demonstration. Close with stop() when the dialog dismisses."""

    chord = StringProperty('Em')

    def __init__(self, key, *, lesson=None, metro=None, clip=None, **kwargs):
        super().__init__(orientation='vertical', size_hint_y=None, spacing=dp(5), **kwargs)
        self.key = key
        self.listening = None
        self.lesson, self.metro = lesson, metro
        self.modes = ('diagram',) + tuple(mode for mode in DEMOS.get(key, ()) if available(mode))
        if lesson:
            self.modes = ('lesson',) + self.modes
            self.sheet = GuitarDiagram(key, lesson=lesson)
        self._event = self._gif = None
        self._group = GUIDES[key].strings if key == 'drill-28' else _CHORD_GROUPS[0]
        self._tabs = {}
        if len(self.modes) > 1:
            tabs = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(5))
            for mode in self.modes:
                tab = _button(_CLIPS[mode][0], lambda mode=mode: self.select_mode(mode))
                tabs.add_widget(tab)
                self._tabs[mode] = tab
            self.add_widget(tabs)
        self._stage = SmokedDisplay(padding=dp(3), size_hint_y=None, height=dp(172))
        self.add_widget(self._stage)
        self.diagram = GuitarDiagram('chords' if key in _POWER_ROOTS or key == 'drill-28' else key)
        self._image = Image(fit_mode='contain')
        self._caption = Label(color=theme.VFD_CYAN, font_size=dp(12), size_hint_y=None,
                              height=dp(22), halign='center', valign='middle')
        self._caption.bind(size=self._caption.setter('text_size'))
        self.add_widget(self._caption)
        controls = BoxLayout(size_hint_y=None, height=dp(36), spacing=dp(5))
        self._play = _button('暂停', self.toggle, 'system')
        self._readout = Label(color=theme.VFD_ORANGE, font_size=dp(12),
                              size_hint_x=None, width=dp(57))
        controls.add_widget(_button('上一步', lambda: self.step(-1)))
        controls.add_widget(self._play)
        controls.add_widget(_button('下一步', self.step))
        controls.add_widget(self._readout)
        self.add_widget(controls)
        self._credit = Label(color=theme.TEXT_SECONDARY, font_size=dp(10), size_hint_y=None,
                             height=dp(16))
        self.add_widget(self._credit)
        self.bind(minimum_height=self.setter('height'))
        default = self.modes[1] if key.startswith('drill-') and self._tabs else self.modes[0]
        self.select_mode(clip if clip in self.modes else default)

    @property
    def playing(self):
        return self._event is not None

    def coach_cues(self):
        current = _CLIPS[self.mode][0] + ' · ' + self._caption.text
        index = (self.index + 1) % self.count
        if self.mode == 'lesson':
            return current, self.lesson.caption(index if self.sheet.active is not None else 0)
        if self.mode != 'diagram':
            return current, ''
        if self.key in ('chords', 'drill-28'):
            return current, f'{self._group[index // 4]} 第 {index % 4 + 1} 拍'
        return current, _cue(self.key, index)

    def nearest_chord(self):
        def distance(landing):
            delta = abs(landing[0] - self.index)
            return min(delta, self.count - delta)
        return min(_LANDINGS, key=distance)

    def _pause(self):
        if self.listening:
            self.listening.stop()
        if self._event is not None:
            self._event.cancel()
            self._event = None
        self._play.text = '播放'

    def stop(self):
        self._pause()
        if self._gif is not None:
            self._gif.close()
            self._gif = None
            self._image.texture = None

    def select_mode(self, mode, *, autoplay=True):
        if mode not in self.modes:
            raise ValueError(f'演示不可用：{mode}')
        self.stop()
        self._stage.clear_widgets()
        self.mode, self.index = mode, 0
        if mode == 'lesson':
            self.count = len(self.lesson.columns)
            self._stage.add_widget(self.sheet)
            self._credit.text = '上方为 1 弦 · 数字为品位 · x 止音 · ~ 延音'
        elif mode == 'diagram':
            self.count = {'fretboard': len(SCALE_PATH), 'drill-16': len(_BEND),
                          'chords': len(self._group) * 4}.get(self.diagram.key, len(GUIDES[self.key].strings))
            self._stage.add_widget(self.diagram)
            self._credit.text = '慢速示意  /  实练请以节拍器为准'
        else:
            try:
                self._gif = GifImage.open(DEMO_DIR / f'{mode}.gif')
                self.count = self._gif.n_frames
            except (OSError, ValueError):
                self._tabs[mode].disabled = True
                self.select_mode('diagram', autoplay=autoplay)
                return
            texture = Texture.create(size=self._gif.size, colorfmt='rgba')
            texture.flip_vertical()
            self._image.texture = texture
            self._stage.add_widget(self._image)
            self._credit.text = ('Mjchael · CC BY-SA 2.5' if mode in ('chords', 'scale')
                                 else 'Punkettaro · CC BY-SA 3.0') + ' · Wikimedia Commons'
        for name, tab in self._tabs.items():
            tab.latched = name == mode
            tab.kind = 'system' if tab.latched else 'inset'
            tab.color = theme.VFD_CYAN if tab.latched else theme.TEXT_SECONDARY
        self._show(autoplay)

    def choose_chord(self, name):
        self._group = next(group for group in _CHORD_GROUPS if name in group)
        self.select_mode('diagram', autoplay=False)
        self.index = self._group.index(name) * 4
        self._show(False)

    def toggle(self):
        if self.listening:
            self.listening.stop()
        if self.playing:
            self._pause()
        else:
            self._show(True)

    def step(self, delta=1):
        self._pause()
        self.index = (self.index + delta) % self.count
        self._show(False)

    def _advance(self, _dt):
        self._event = None
        if not self._following():
            self.index = (self.index + 1) % self.count
        self._show(True)

    def _following(self):
        m = self.metro
        return (self.mode == 'lesson' and m and (m.running or m.paused) and m.signature == '4/4'
                and m.division == self.lesson.division)

    def _show(self, autoplay):
        if self.mode == 'lesson':
            synced = autoplay and self._following()
            if synced:
                pos = self.metro.position()
                target = self.lesson.position(*pos) if pos else None
                self.index = target if target is not None else 0
            else:
                target = self.index
            if self.sheet.active != target:
                self.sheet.active = target
                self.sheet.draw()
            self._caption.text = self.lesson.caption(target) if target is not None else '预备拍'
            delay = 1/30 if synced else 1 / self.lesson.division
        elif self._gif is not None:
            # Keep only one GPU texture, even for long animations. Pillow handles
            # partial-frame disposal and rewinds on backwards seeks.
            self._gif.seek(self.index)
            pixels = self._gif.convert('RGBA').tobytes()
            self._image.texture.blit_buffer(pixels, colorfmt='rgba', bufferfmt='ubyte')
            self._image.canvas.ask_update()
            self._caption.text = _CLIPS[self.mode][1]
            delay = (self._gif.info.get('duration') or 100) / 1000
        else:
            delay = self._show_diagram()
        self._readout.text = f'{self.index + 1}/{self.count}'
        if autoplay:
            self._play.text = '暂停图解' if self.mode == 'lesson' else '暂停'
            self._event = Clock.schedule_once(self._advance, delay)

    def _show_diagram(self):
        key, i = self.key, self.index
        self.diagram.active = i
        if key in ('chords', 'drill-28'):
            self.chord = self._group[i // 4]
            self.diagram.chord = self.chord
            coming = self._group[(i // 4 + 1) % len(self._group)]
            action = f'止音，准备 {coming}' if i % 4 == 3 else f'下一组 {coming}'
            self._caption.text = f'{self.chord}  ·  第 {i % 4 + 1} 拍  ·  {action}'
        elif key in _POWER_ROOTS:
            root = _POWER_ROOTS[key][i]
            low = key == 'drill-20'
            self.diagram.chord = GUIDES[key].strings[i]
            self.diagram.position = dict(baseFret=root, barres=(),
                                         frets=(1, 3, 3, -1, -1, -1) if low else (-1, 1, 3, 3, -1, -1),
                                         fingers=(1, 3, 4, 0, 0, 0) if low else (0, 1, 3, 4, 0, 0))
            self._caption.text = f'根音在 {6 if low else 5} 弦 {root} 品  ·  只拨三根弦'
        else:
            self._caption.text = _cue(key, i)
        self.diagram.draw()
        return {'rhythm': .5, 'drill-4': 1/3, 'drill-5': .25, 'drill-7': .5,
                'drill-20': 2, 'drill-21': 2, 'setup': 1.6}.get(key, 1)
