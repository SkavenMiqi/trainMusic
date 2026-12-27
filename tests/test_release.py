from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import wave
from zipfile import ZipFile

from lab_audio import Calibration, Route
from practice_backup import create_backup, inspect_backup, recover, restore_backup
from practice_loops import Clip, LoopPlan
from practice_recordings import RecordingLibrary
from practice_store import PracticeStore
from repertoire import read_score, score_audio, backing_audio, check_backing, tab_pages
from training_store import Journal
from weekly_report import summarize_week

DAY = '2026-12-21'
XML = """<score-partwise><part id="P1"><measure number="1"><attributes><divisions>2</divisions>
<time><beats>4</beats><beat-type>4</beat-type></time></attributes>
<note><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration>
<notations><technical><string>2</string><fret>5</fret></technical></notations></note></measure></part></score-partwise>"""


class ReleaseTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = Journal(self.root)
        self.store = PracticeStore(self.root / 'practice.sqlite3')
        self.store.deploy(DAY, 'quick', short=True, focus_choice='picking')
        self.store.pause(DAY)

    def backing(self):
        path = self.root / 'user.wav'
        with wave.open(str(path), 'wb') as f:
            f.setparams((2, 2, 8000, 0, 'NONE', ''))
            f.writeframes(bytes(4 * 8000 * 4))
        return path

    def test_xml_tracks_tempo_and_position(self):
        src = self.root / 'sample.musicxml'
        src.write_text(XML)
        bpm, tracks = read_score(src)
        self.assertEqual(tracks[0]['events'][0], [0, 1, 64, 2, 5])
        section = dict(first=1, last=1, bpm=120)
        out = self.root / 'out.wav'
        score_audio(tracks, section, out)
        self.assertEqual(check_backing(out), 2)
        with self.assertRaises(ValueError):
            score_audio([dict(tracks[0], mute=True)], section, out)
        src.write_text(XML.replace('<beats>4', '<beats>6'))
        with self.assertRaises(ValueError):
            read_score(src)

    def test_tabs_keep_offbeat_positions_and_bar_boundaries(self):
        section = dict(first=5, last=6, bpm=80)
        track = dict(events=[[16 + i / 4, 0.25, 64, 2, 5] for i in range(16)])
        track['events'].extend([[20.333333, 1, 64, 1, 0], [20.333333, 1, 65, 1, 1], [20.5, 1, 20, 0, -1]])
        pages = tab_pages(track, section)
        self.assertEqual([page.bar for page in pages], [5, 5, 6])
        self.assertEqual(pages[1].starts[0], 2)
        self.assertEqual(pages[1].columns[0].notes, ((2, 5),))
        self.assertAlmostEqual(pages[2].starts[1], 4.333333)
        self.assertEqual(pages[2].columns[1].mark, '!')
        self.assertEqual(pages[2].columns[2].mark, '!')
        self.assertEqual([p.bar for p in tab_pages(track, section, True)], [4, 5, 5, 6, 7])

    def test_midi_import(self):
        import mido

        mid = mido.MidiFile()
        t = mid.add_track()
        t.append(mido.Message('note_on', note=60, velocity=90))
        t.append(mido.Message('note_off', note=60, time=480))
        path = self.root / 'test.mid'
        mid.save(str(path))
        bpm, tracks = read_score(path)
        self.assertEqual((bpm, tracks[0]['events'][0][:3]), (120, [0, 1, 60]))

    def test_gp_import(self):
        import guitarpro
        from guitarpro import models

        score = models.Song()
        voice = score.tracks[0].measures[0].voices[0]
        beat = models.Beat(voice, status=models.BeatStatus.normal, start=960)
        voice.beats.append(beat)
        beat.notes.append(models.Note(beat, value=3, string=3, type=models.NoteType.normal))
        for ext in ['gp3', 'gp4', 'gp5']:
            path = self.root / ('test.' + ext)
            guitarpro.write(score, str(path))
            bpm, tracks = read_score(path)
            self.assertEqual(tracks[0]['events'][0][2:], [58, 3, 3])

    def test_slow_backing_and_relink(self):
        source = self.backing()
        song = self.db.save_song('曲目', 120, [], str(source))
        section = self.db.section(song['id'], '片段', 1, 1, 60)
        dest = self.root / 'slow.wav'
        backing_audio(song, section, dest)
        self.assertEqual(check_backing(dest), 4)
        new = source.with_name('new.wav')
        source.rename(new)
        with self.assertRaises(OSError):
            backing_audio(song, section, dest)
        song.update(path=str(new), offset=120)
        self.db.save('song', **song)
        backing_audio(self.db.get('song', song['id']), section, dest)
        self.assertEqual(check_backing(dest), 4)

    def test_independent_sections_and_scheduled_context(self):
        for i in (1, 2):
            song = self.db.save_song('曲目' + str(i), 90, [])
            s = self.db.section(song['id'], '主歌', 5, 8, 50 * i, note=str(i), context=i == 1)
            self.db.schedule(s, DAY)
        loaded = Journal(self.root)
        self.assertEqual(loaded.assigned()['bpm'], 100)
        self.assertEqual(
            {(s['bpm'], s['context']) for s in loaded.items('section')}, {(50, True), (100, False)}
        )
        self.assertEqual(self.store.get_day(DAY)[1]['song'], False)

    def test_weekly_local_evidence_and_privacy(self):
        monday = date.fromisoformat(DAY)
        empty = summarize_week(self.store, self.db, monday)
        self.assertIn('不足', empty.gain)
        for bpm, clean in [(50, True), (60, True), (65, False), (65, False)]:
            self.store.record_attempt(DAY, 'chords', bpm, clean, '私人内容', passage='个人曲名')
        self.db.log('和弦', 'Em ↔ Am', 42, '次/分', '私密信息', day=DAY)
        report = summarize_week(self.store, self.db, monday)
        self.assertEqual(report.focus, 'chords')
        self.assertIn('提高 10', report.gain)
        self.assertIn('#4', report.weakness)
        self.assertIn('42 次/分', report.metrics[0])
        self.assertEqual(len(report.records), 5)
        for name in ('个人曲名', '私人内容', '私密信息'):
            self.assertNotIn(name, json.dumps(report.payload, ensure_ascii=False))

    def test_calibration_bound_to_route_and_review_intervals(self):
        a = Route('拾音器', (1, 2), '耳机', 'WASAPI')
        b = Route('拾音器', (1, 3), '音箱', 'WASAPI')
        cal = Calibration(self.root)
        cal.save(a, dict(noise=45, delay=70))
        self.assertEqual(cal.read(a)['delay'], 70)
        self.assertIsNone(cal.read(b))
        self.assertEqual(self.db.skill('单弦同步', True, date.fromisoformat(DAY))['due'], '2026-12-23')
        self.assertEqual(self.db.skill('单弦同步', False, date.fromisoformat(DAY))['due'], '2026-12-22')

    def test_backup_keeps_fractional_time_and_pauses_a_running_session(self):
        for since, expected in [(None, 57.125), (100.0, 61.375)]:
            with self.store.connect() as db:
                db.execute('UPDATE practice_day SET elapsed=57.125, active_since=? WHERE day=?', (since, DAY))
            with patch('practice_backup.time', return_value=104.25):
                path = create_backup(self.root, self.root / f'{expected}.zip')
            restore_backup(self.root / 'other', path)
            session, _ = PracticeStore(self.root / 'other' / 'practice.sqlite3').get_day(DAY)
            self.assertEqual(session['elapsed'], expected)
            self.assertIsNone(session['active_since'])
            self.assertEqual(self.store.get_day(DAY)[0]['active_since'], since)

    def test_backup_portable_and_idempotent(self):
        self.store.toggle_item(DAY, 'setup')
        self.store.save_note(DAY, '第 3 拍')
        for _ in range(2):
            self.store.record_attempt(DAY, 'picking', 55, True)
        self.db.save_song('本地伴奏', 100, [], str(self.backing()))
        self.db.save('memory', id='week', metrics={'content': 'SECRET'})
        (self.root / 'coach.json').write_text('SECRET')
        (self.root / 'coach-history.sqlite3').write_text('SECRET')
        lib = RecordingLibrary(self.root)
        lib.remember(LoopPlan(Clip.whole(1, 'picking'), 60), '放松')
        with (
            patch('practice_recordings.input_device', return_value='模拟'),
            patch('practice_recordings._desktop_input', side_effect=lambda stop, emit: emit(bytes(4800))),
        ):
            job = lib.capture('win', LoopPlan(Clip.whole(1, 'picking'), 60))
            job.start()
            job.thread.join()
            lib.save(job.result())
        dest = self.root / 'transfer.zip'
        create_backup(self.root, dest, True)
        self.assertEqual(inspect_backup(dest)['audio'], 2)
        with ZipFile(dest) as archive:
            self.assertNotIn(b'SECRET', archive.read('trainmusic.json'))
            self.assertFalse(any('coach' in n for n in archive.namelist()))
        target = self.root / 'clean'
        for _ in range(2):
            restore_backup(target, dest)
            restored = PracticeStore(target / 'practice.sqlite3')
            session, items = restored.get_day(DAY)
            self.assertEqual(
                (session['note'], session['active_since'], len(items), sum(items.values())),
                ('第 3 拍', None, 3, 1),
            )
            self.assertEqual(restored.exercise_progress()['picking']['stable'], 55)
            self.assertEqual(len(restored.day_attempts(DAY)), 2)
            self.assertEqual(len(RecordingLibrary(target).takes()), 1)
            self.assertTrue(Path(Journal(target).items('song')[0]['path']).is_file())
        lean = self.root / 'data.zip'
        create_backup(self.root, lean)
        old = restore_backup(target, lean)
        self.assertTrue((old / 'practice.sqlite3').exists())
        self.assertFalse(Journal(target).items('song')[0]['path'])
        self.assertFalse(RecordingLibrary(target).takes())
        self.assertEqual(len(RecordingLibrary(old).takes()), 1)

    def test_reject_dangling_section_and_damaged_plan_before_swap(self):
        song = self.db.save_song('原曲', 90, [])
        section = self.db.section(song['id'], '练习段', 1, 2, 65)
        self.db.schedule(section)
        self.db.save('proposal', id='next', focus='song')
        self.db.skill('单弦同步', True)
        full = create_backup(self.root, self.root / 'backup.zip')
        with ZipFile(full) as z:
            raw = z.read('trainmusic.json')
        self.store.save_note(DAY, '本地新笔记')
        for kind, key, bad in [
            ('section', 'song', 'missing'),
            ('assignment', 'section', 'missing'),
            ('proposal', 'focus', 'unknown'),
            ('skill', 'due', 'not-a-date'),
            ('section', 'context', 12),
            ('plan', 'picking', 900),
        ]:
            with self.subTest(kind=kind, key=key):
                payload = json.loads(raw)
                if kind == 'plan':
                    row = payload['tables']['daily_plan'][0]
                    plan = json.loads(row['snapshot'])
                    plan['minutes'][key] = bad
                    row['snapshot'] = json.dumps(plan)
                else:
                    next(r[3] for r in payload['journal'] if r[0] == kind)[key] = bad
                broken = self.root / 'broken.zip'
                with ZipFile(broken, 'w') as z:
                    z.writestr('trainmusic.json', json.dumps(payload))
                with self.assertRaises(ValueError):
                    restore_backup(self.root, broken)
                self.assertEqual(self.store.get_day(DAY)[0]['note'], '本地新笔记')
                self.assertEqual(self.db.assigned()['song'], song['id'])
                self.assertFalse(list(self.root.glob('previous-*')))

    def test_failed_restore_preserves_existing_data(self):
        full = create_backup(self.root, self.root / 'backup.zip')
        self.store.save_note(DAY, '不能丢失')
        with ZipFile(full) as z:
            payload = json.loads(z.read('trainmusic.json'))
        payload['format'] = 99
        bad = self.root / 'future.zip'
        with ZipFile(bad, 'w') as z:
            z.writestr('trainmusic.json', json.dumps(payload))
        with self.assertRaises(ValueError):
            restore_backup(self.root, bad)
        with patch('practice_backup.shutil.disk_usage', return_value=type('Usage', (), dict(free=10))):
            with self.assertRaises(OSError):
                restore_backup(self.root, full)
        original = Path.rename

        def fail_once(path, target):
            if path.parent.name.startswith('stage-') and path.name == 'training.sqlite3':
                raise OSError('模拟恢复中断')
            return original(path, target)

        with patch.object(Path, 'rename', fail_once):
            with self.assertRaises(OSError):
                restore_backup(self.root, full)
        recover(self.root)
        self.assertEqual(self.store.get_day(DAY)[0]['note'], '不能丢失')
        self.assertFalse((self.root / 'restore-pending.json').exists())
