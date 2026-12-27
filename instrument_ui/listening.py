"""Short A/B examples and chord voicings, played only on explicit request."""
from pathlib import Path
from time import monotonic

from kivy.clock import Clock
from kivy.core.audio import SoundLoader
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label

from guitar_audio import SAMPLES, OPEN, chord_notes, render_chord
from . import theme
from .controls import MechanicalButton


class ListeningBar(BoxLayout):
    def __init__(self, app, dialog, *, player=None, diagram=None, harmonic=False):
        super().__init__(orientation='vertical', spacing=dp(3), size_hint_y=None, height=dp(64))
        self.app, self.player, self.diagram = app, player, diagram
        self.sound = self.event = None
        self.harmonic = harmonic
        self.hint = '3 弦 5 品 · 普通音与移调泛音实录' if harmonic else '电吉他试听 · 按当前把位，跳过 X 弦'
        self.status = Label(text=self.hint, color=theme.VFD_CYAN, font_size=dp(12))
        self.add_widget(self.status)
        row = BoxLayout(size_hint_y=None, height=dp(36), spacing=dp(4))
        self.add_widget(row)
        names = ('普通音', '人工泛音', '对比听') if harmonic else ('逐弦听', '扫弦听')
        self.keys = []
        for index, name in enumerate(names):
            key = MechanicalButton(text=name, font_size=dp(13), color=theme.VFD_CYAN,
                                   kind='system', glow_color=theme.VFD_CYAN)
            key.bind(on_release=lambda _, i=index: self.play(i))
            row.add_widget(key)
            self.keys.append(key)
        stop = MechanicalButton(text='停止', font_size=dp(13), color=theme.TEXT_SECONDARY)
        stop.bind(on_release=self.stop)
        row.add_widget(stop)
        dialog.listening = self
        dialog.bind(on_dismiss=self.stop)
        if player:
            player.listening = self

    def selection(self):
        p = self.player
        if p and p.mode == 'lesson':
            column = p.lesson.columns[p.index // 4 * 4]
            if len(column.notes) > 1:
                return column.mark, tuple((s, OPEN[6-s]+f) for s, f in column.notes)
            return column.mark, chord_notes(column.mark)
        if p and p.mode == 'chords':
            frame, name = p.nearest_chord()
            p.step(frame - p.index)
            return name, chord_notes(name)
        diagram = p.diagram if p else self.diagram
        return diagram.chord, chord_notes(diagram.chord, diagram.position)

    def play(self, index):
        self.stop()
        if self.app.tuner:
            self.status.text = '请先停止麦克风调音'
            return
        if self.app.metronome.running:
            self.app.metronome.stop()
        if self.player and self.player.playing:
            self.player.toggle()
        try:
            if self.harmonic:
                path = SAMPLES / ('60.wav', 'pinch.wav', 'compare.wav')[index]
            else:
                name, notes = self.selection()
                path = Path(self.app.user_data_dir) / 'chord-preview.wav'
                gap, _ = render_chord(path, notes, index == 0)
            self.sound = SoundLoader.load(str(path))
            if not self.sound:
                raise RuntimeError('no audio provider')
            self.sound.volume = .72
            self.sound.play()
            start = monotonic()
            self.keys[index].latched = True
            self.app.listening = self
        except (OSError, RuntimeError, ValueError):
            self.stop()
            self.status.text = '试听失败，请检查音频文件和输出设备'
            return

        def tick(_):
            elapsed = monotonic() - start
            if self.sound.state != 'play' and elapsed > .1:
                self.stop()
                return False
            if self.harmonic:
                self.status.text = ('普通拨弦 · 听起音和延音' if index == 0 or index == 2 and elapsed < 2.28
                                    else '人工泛音 · 听突出高音和揉弦')
            elif index == 0:
                string, midi = notes[min(int(elapsed/gap), len(notes)-1)]
                fret = midi - OPEN[6-string]
                note = ('C','C#','D','D#','E','F','F#','G','G#','A','A#','B')[midi%12]
                self.status.text = f'{name} · 第 {string} 弦 · ' + (f'{fret} 品' if fret else '空弦') + f' · {note}{midi//12-1}'
                if self.diagram and self.diagram.heard != string:
                    self.diagram.heard = string
                    self.diagram.draw()
            else:
                self.status.text = f'{name} · 扫弦 · 从第 {notes[0][0]} 弦起拨'

        tick(0)
        self.event = Clock.schedule_interval(tick, .035)

    def stop(self, *_):
        if self.event:
            self.event.cancel()
            self.event = None
        if self.sound:
            self.sound.stop()
            self.sound.unload()
            self.sound = None
        if self.diagram and self.diagram.heard:
            self.diagram.heard = None
            self.diagram.draw()
        if self.app.listening is self:
            self.app.listening = None
        for key in self.keys:
            key.latched = False
        self.status.text = self.hint
