"""Personal repertoire and section practice, separate from the built-in course."""

from bisect import bisect_right
from pathlib import Path
from threading import Thread
from time import monotonic
from uuid import uuid4
import wave

from kivy.clock import Clock
from kivy.core.audio import SoundLoader
from kivy.metrics import dp

from file_exchange import select_file
from repertoire import read_score, positions, check_backing, score_audio, backing_audio, limits, tab_pages
from tuner import note_name
from .focus import _button, _label, _row
from .guitar_diagram import GuitarDiagram
from .studio import StudioDialog, CYAN, ORANGE, paragraph, entry, picker


def integer(widget):
    if not widget.text or len(widget.text) > 6:
        raise ValueError('请填写完整的数字。')
    return int(widget.text)


def _short(text, n=17):
    return text if len(text) <= n else text[: n - 1] + '…'


class Songs(StudioDialog):
    def __init__(self, app):
        super().__init__('我的曲目', 680)
        self.app, self.db = app, app.journal
        self.refresh()

    def refresh(self):
        self.body.clear_widgets()
        self.name, self.bpm = entry(hint='曲名'), entry('90', numeric=True)
        self.bpm.size_hint_x = 0.4
        self.body.add_widget(paragraph('手动建曲  ·  曲名与原速 BPM', CYAN))
        self.line(self.name, self.bpm)
        self.line(_button('新建曲目', self.create, ORANGE), _button('导入乐谱', self.import_file, CYAN))
        self.body.add_widget(
            paragraph(
                '支持 4/4 拍 MusicXML、MIDI、GP3–GP5。按首个速度读取音符和音轨，复杂装饰和变速请自行核对。',
                size=12,
            )
        )
        songs = self.db.items('song')
        self.body.add_widget(paragraph(f'本地曲库  ·  {len(songs)} 首', CYAN))
        self.search = entry(hint='输入曲名筛选')
        self.line(self.search)
        self.search.bind(text=lambda _, v: self.filter(v))
        self.rows = []
        for song in songs:
            title = _short(song['name']) + f'  ·  {song["bpm"]} BPM'
            row = _row(42, _button(title, lambda s=song: self.open_song(s)))
            self.rows.append((song['name'], row))
            self.body.add_widget(row)

    def filter(self, value):
        for name, row in self.rows:
            show = value.casefold() in name.casefold()
            row.height, row.opacity, row.disabled = dp(42) if show else 0, int(show), not show

    def create(self):
        try:
            self.open_song(self.db.save_song(self.name.text, integer(self.bpm), []))
        except ValueError as err:
            self.status.text = str(err)

    def import_file(self):
        select_file(
            self.app,
            self.import_path,
            lambda e: setattr(self.status, 'text', e),
            title='选择自己的乐谱',
            extensions=['musicxml', 'xml', 'mid', 'midi', 'gp3', 'gp4', 'gp5'],
        )

    def import_path(self, path):
        try:
            bpm, tracks = read_score(path)
            song = self.db.save_song(path.stem, bpm, tracks)
        except (OSError, ValueError) as err:
            self.status.text = str(err)
            return
        self.open_song(song)

    def open_song(self, song):
        self.refresh()
        SongEditor(self.app, song).open(animation=False)


class SongEditor(StudioDialog):
    def __init__(self, app, song):
        super().__init__(_short(song['name'], 13), 706)
        self.app, self.db, self.song = app, app.journal, song
        self.tracks = [t for t in self.db.items('track') if t['song'] == song['id']]
        self.refresh()

    def refresh(self):
        self.body.clear_widgets()
        self.body.add_widget(paragraph('01    新建段落', CYAN, 15))
        self.name = entry(hint='例如  副歌换弦')
        self.note = entry(hint='难点与练习笔记（选填）')
        self.first, self.last, self.bpm = (
            entry('1', numeric=True),
            entry('4', numeric=True),
            entry(str(self.song['bpm']), numeric=True),
        )
        self.line(self.name)
        self.body.add_widget(_row(20, *[_label(s, 12) for s in ('起始小节', '结束小节', '目标 BPM')]))
        self.line(self.first, self.last, self.bpm)
        self.line(self.note)
        self.line(_button('保存新段落', self.add_section, ORANGE))
        for section in self.db.sections(self.song['id']):
            self.line(
                _button(
                    f'{_short(section["name"], 9)}   {section["first"]}–{section["last"]} 小节  ·  {section["bpm"]}',
                    lambda s=section: self.practice(s),
                    CYAN,
                )
            )
        self.body.add_widget(paragraph('02    伴奏与同步', CYAN, 15))
        path = self.song.get('path', '')
        link = (
            Path(path).name
            if path and Path(path).is_file()
            else '伴奏文件缺失，请重新关联'
            if path or self.song.get('linked')
            else '未关联伴奏'
        )
        self.body.add_widget(paragraph(link))
        self.line(_button('选择或重连 WAV', self.link, CYAN))
        self.body.add_widget(paragraph('第一拍在文件中的位置（毫秒）  ·  伴奏原速 BPM', size=12))
        self.offset = entry(str(self.song['offset']), numeric=True)
        self.original = entry(str(self.song['bpm']), numeric=True)
        self.line(self.offset, self.original, _button('保存同步', self.sync))
        if self.tracks:
            self.body.add_widget(paragraph('03    轨道与弦位  ·  点轨名校正', CYAN, 15))
        for track in self.tracks:
            mute = _button('静音', lambda t=track: self.switch(t, 'mute'))
            solo = _button('独奏', lambda t=track: self.switch(t, 'solo'))
            mute.latched, solo.latched = track.get('mute', False), track.get('solo', False)
            mute.size_hint_x = solo.size_hint_x = 0.5
            self.line(
                _button(_short(track['name'], 8), lambda t=track: Fingerings(self.db, t).open()), mute, solo
            )

    def switch(self, track, field):
        track[field] = not track.get(field, False)
        if track[field]:
            track['mute' if field == 'solo' else 'solo'] = False
        self.db.save('track', **track)
        self.refresh()

    def sync(self):
        try:
            bpm, ms = integer(self.original), integer(self.offset)
            if not 30 <= bpm <= 300:
                raise ValueError('请输入 30–300 BPM。')
            self.song.update(bpm=bpm, offset=ms)
            self.db.save('song', **self.song)
            self.status.text = '已保存同步位置。'
        except ValueError as err:
            self.status.text = str(err)

    def link(self):
        def chosen(path):
            try:
                check_backing(path)
            except (OSError, ValueError, wave.Error, EOFError):
                self.status.text = '文件不可用，请选择 16 位 PCM WAV。'
                return
            self.song.update(path=str(path), linked=True)
            self.db.save('song', **self.song)
            self.refresh()
            self.status.text = '已关联 ' + path.name

        select_file(
            self.app,
            chosen,
            lambda err: setattr(self.status, 'text', err),
            title='选择个人伴奏',
            extensions=['wav'],
        )

    def add_section(self):
        try:
            section = self.db.section(
                self.song['id'],
                self.name.text,
                integer(self.first),
                integer(self.last),
                integer(self.bpm),
                self.note.text,
            )
            self.refresh()
            self.practice(section)
        except ValueError as err:
            self.status.text = str(err)

    def practice(self, section):
        dialog = SectionPractice(self.app, section)
        dialog.bind(on_dismiss=lambda *_: self.refresh())
        dialog.open(animation=False)


class Fingerings(StudioDialog):
    def __init__(self, db, track):
        super().__init__('核对弦位  /  标准调弦')
        self.db, self.track = db, track
        self.page(0)

    def page(self, offset):
        self.body.clear_widgets()
        events = self.track['events']
        self.body.add_widget(
            paragraph(f'{self.track["name"]}  ·  共 {len(events)} 个音符，选择后立即保存。')
        )
        for i in range(offset, min(len(events), offset + 12)):
            start, _, midi, string, fret = events[i]
            options = positions(midi)
            label = _label(f'{int(start // 4) + 1} 小节 {start % 4 + 1:g} 拍  {note_name(midi)}', 12)
            if not options:
                self.line(label, _label('超出指板范围', 12))
                continue
            captions = [f'{s} 弦 {f} 品' for s, f in options]
            control = picker(captions, options.index((string, fret)))

            def choose(_, v, num=i, items=options, names=captions):
                events[num][3:] = items[names.index(v)]
                self.db.save('track', **self.track)
                self.status.text = '弦位已更新。'

            control.bind(text=choose)
            self.line(label, control)
        self.line(
            _button('上页', lambda: self.page(max(0, offset - 12))),
            _button('下页', lambda: self.page(offset + 12 if offset + 12 < len(events) else offset)),
        )
        self.scroll.scroll_y = 1


class SectionPractice(StudioDialog):
    def __init__(self, app, section):
        self.app, self.db, self.section = app, app.journal, section
        self.song = self.db.get('song', section['song'])
        super().__init__(_short(self.song['name'], 12), 690)
        self.sound = self.pattern = None
        self.job = 0
        self.started = None
        self.follow = None
        self.tracks = [t for t in self.db.items('track') if t['song'] == self.song['id']]
        self.app.active_tool = self
        self.app.metronome.stop()
        self.body.add_widget(
            paragraph(f'{section["name"]}  ·  第 {section["first"]}–{section["last"]} 小节', CYAN, 16)
        )
        self.body.add_widget(paragraph(f'目标 {section["bpm"]} BPM  ·  曲目原速 {self.song["bpm"]} BPM'))
        self.bpm = entry(str(section.get('last_bpm', section['bpm'])), numeric=True)
        self.range = picker(['本段循环', '前后各一小节'], int(section.get('context', False)))
        self.line(_label('练习 BPM', 12), self.bpm, self.range)
        self.line(
            _button('节拍', lambda: self.play('节拍'), CYAN),
            _button('谱音', lambda: self.play('谱音'), CYAN),
            _button('伴奏', lambda: self.play('伴奏'), ORANGE),
            _button('停止', self.pause_media),
        )
        if self.tracks:
            names = [f'{i + 1}  {_short(t["name"], 14)}' for i, t in enumerate(self.tracks)]
            solo = next((i for i, t in enumerate(self.tracks) if t.get('solo')), None)
            first = next((i for i, t in enumerate(self.tracks) if not t.get('mute')), 0)
            self.voice = picker(names, first if solo is None else solo)
            self.line(_label('看谱音轨', 12, size_hint_x=0.45), self.voice)
            self.sheet = GuitarDiagram('song', size_hint_y=None, height=dp(158), expanded=True)
            self.body.add_widget(self.sheet)
            self.location = _label('', 12, CYAN)
            self.line(
                _button('上页', lambda: self.turn(-1)), self.location, _button('下页', lambda: self.turn(1))
            )
            self.body.add_widget(
                paragraph(
                    '按起音排列，数字标拍，+ 为后半拍，· 为其他细分。! 表示弦位重叠或超出指板。', size=12
                )
            )
            self.voice.bind(text=self.refresh_tab)
            self.range.bind(text=self.refresh_tab)
            self.refresh_tab()
            self.follow = Clock.schedule_interval(self.follow_tab, 1 / 30)
        self.note = entry(section['note'], '练习笔记')
        self.line(self.note)
        self.schedule_key = _button('加入今日曲目', self.assign, CYAN)
        self.line(_button('保存设置', self.save), self.schedule_key)
        self.show_assignment()
        self.line(
            _button('仍有卡点', lambda: self.grade(False)),
            _button('连贯完成', lambda: self.grade(True), ORANGE),
        )
        self.body.add_widget(paragraph('关联录音  ·  从本地录音库选择', CYAN))
        self.takes = app.recordings.takes()
        self.names = ['未关联'] + [f'{i + 1}  {t.caption}' for i, t in enumerate(self.takes)]
        index = next((i + 1 for i, t in enumerate(self.takes) if section.get('take') == t.path.name), 0)
        self.take = picker(self.names, index)
        self.line(self.take, _button('回听', self.replay, size_hint_x=0.36))
        if section.get('take') and not index:
            self.body.add_widget(paragraph('录音文件缺失，可重新关联。', ORANGE))
        self.body.add_widget(paragraph('本段练习记录', CYAN))
        rows = [r for r in self.db.items('log') if r.get('section') == section['id']]
        for row in rows[:5]:
            self.body.add_widget(paragraph(f'{row["day"]}  ·  {row["value"]} BPM  ·  {row["detail"]}'))
        self.status.text = '节拍、谱音与伴奏独立播放。使用前请确认速度。'

    def refresh_tab(self, *_):
        track = self.tracks[self.voice.values.index(self.voice.text)]
        context = self.range.text != '本段循环'
        self.pages = tab_pages(track, self.section, context)
        self.starts = [p.starts[0] for p in self.pages]
        lo, hi = limits(self.section, context)
        self.total_beats = hi - lo
        self.display(0, None)

    def display(self, index, column):
        self.index = index
        page = self.pages[index]
        self.sheet.lesson = page
        self.sheet.active = column
        self.sheet.draw()
        self.location.text = f'第 {page.bar} 小节'

    def turn(self, step):
        self.pause_media()
        self.display(max(0, min(len(self.pages) - 1, self.index + step)), None)

    def follow_tab(self, _):
        if self.pattern:
            beat = self.app.metronome.elapsed_beats()
        elif self.started is not None:
            beat = (monotonic() - self.started) * self.playing_bpm / 60
        else:
            return
        if beat is None or beat < 0:
            return
        beat %= self.total_beats
        index = bisect_right(self.starts, beat) - 1
        column = bisect_right(self.pages[index].starts, beat) - 1
        if (index, column) != (self.index, self.sheet.active):
            self.display(index, column)

    def save(self):
        try:
            bpm = integer(self.bpm)
            if not 30 <= bpm <= 300:
                raise ValueError('请填写 30–300 BPM。')
            index = self.names.index(self.take.text)
            self.section.update(
                note=self.note.text,
                last_bpm=bpm,
                context=self.range.text != '本段循环',
                take=self.takes[index - 1].path.name if index else '',
            )
            self.db.save('section', **self.section)
            self.status.text = '段落已保存。'
            return True
        except ValueError as err:
            self.status.text = str(err)
            return False

    def grade(self, passed):
        if self.save():
            label = '连贯' if passed else '卡点'
            self.db.log(
                '曲目',
                self.song['name'] + ' · ' + self.section['name'],
                self.section['last_bpm'],
                'BPM',
                label + '  ' + self.note.text,
                section=self.section['id'],
                passed=passed,
            )
            self.status.text = '已记录本段表现  ·  ' + label

    def show_assignment(self):
        self.scheduled = (self.db.assigned() or {}).get('id') == self.section['id']
        self.schedule_key.text = '移出今日曲目' if self.scheduled else '加入今日曲目'

    def assign(self):
        if self.save():
            if self.scheduled:
                self.db.remove('assignment', 'song')
                self.status.text = '已移出每日练习，段落保留在曲库中。'
            else:
                self.db.schedule(self.section)
                self.status.text = '已放入「曲目」任务，开始该项时可直接打开。'
            self.show_assignment()
            if self.app.page == 'today':
                self.app.shell._warmup.refresh()

    def replay(self):
        index = self.names.index(self.take.text)
        if index:
            self.pause_media()
            self.load(self.takes[index - 1].path, False)

    def play(self, mode):
        if not self.save():
            return
        self.pause_media()
        bpm = self.section['last_bpm']
        self.playing_bpm = bpm
        self.range.disabled = self.bpm.disabled = True
        if self.tracks:
            self.display(0, None)
        if mode == '节拍':
            m = self.app.metronome
            self.pattern = (m.bpm, m.signature, m.division, m.accents[:])
            m.set_signature('4/4')
            m.bpm, m.division = bpm, 1
            m.start()
            self.status.text = f'练习节拍  ·  {bpm} BPM'
            return
        self.status.text = '正在准备循环…'
        token = self.job
        path = Path(self.app.user_data_dir) / ('preview-' + uuid4().hex + '.wav')
        section = dict(self.section, bpm=bpm)

        def render():
            try:
                if mode == '伴奏':
                    backing_audio(self.song, section, path, section['context'])
                else:
                    score_audio(self.tracks, section, path, section['context'])
            except Exception as exc:
                message = str(exc) if isinstance(exc, ValueError) else '请先关联有效的 16 位 WAV 伴奏。'
                path.unlink(missing_ok=True)

                def failed(_):
                    if token == self.job:
                        self.pause_media()
                        self.status.text = message

                Clock.schedule_once(failed)
                return

            def ready(_):
                if token != self.job:
                    path.unlink(missing_ok=True)
                    return
                self.preview = path
                self.load(path, True)

            Clock.schedule_once(ready)

        Thread(target=render, daemon=True).start()

    def load(self, path, loop):
        self.sound = SoundLoader.load(str(path))
        if self.sound:
            self.sound.loop = loop
            self.sound.play()
            self.started = monotonic() if loop else None
            self.status.text = '循环播放中' if loop else '正在回听关联录音'
        else:
            self.pause_media()
            self.status.text = '音频播放失败。'

    def pause_media(self):
        self.job += 1
        self.started = None
        self.range.disabled = self.bpm.disabled = False
        if self.tracks and self.sheet.active is not None:
            self.display(self.index, None)
        if self.sound:
            self.sound.stop()
            self.sound.unload()
            self.sound = None
        if getattr(self, 'preview', None):
            self.preview.unlink(missing_ok=True)
            self.preview = None
        if self.pattern:
            m = self.app.metronome
            m.stop()
            m.bpm, m.signature, m.division, m.accents = self.pattern
            self.pattern = None
        self.status.text = '播放已停止。'

    def on_dismiss(self):
        if self.follow:
            self.follow.cancel()
        self.pause_media()
        self.app.active_tool = None
