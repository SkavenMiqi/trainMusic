import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from curriculum import progress_hint, suggested_bpm
from practice_store import PracticeStore
from skill_progress import Skill, recent_practices, tempo_offer


class PracticeProgressTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'practice.sqlite3'
        self.store = PracticeStore(self.path)

    def deploy(self, day):
        with patch('practice_store.time.time', return_value=1000):
            self.store.deploy(day, 'quick')
            self.store.pause(day)

    def test_existing_database_keeps_notes_and_completion(self):
        self.deploy('2026-12-15')
        self.store.save_note('2026-12-15', '换弦练习')
        self.store.toggle_item('2026-12-15', 'picking')
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('DROP TABLE exercise_attempt')
            db.commit()
        upgraded = PracticeStore(self.path)
        session, items = upgraded.get_day('2026-12-15')
        self.assertEqual(session['note'], '换弦练习')
        self.assertTrue(items['picking'])
        upgraded.record_attempt('2026-12-15', 'picking', 50, True)
        self.assertEqual(upgraded.exercise_progress()['picking']['best'], 50)

    def test_legacy_backup_and_unidentified_records(self):
        day = '2026-12-15'
        self.deploy(day)
        with self.store.connect() as db:
            db.execute('DROP TABLE exercise_attempt')
            db.execute('''CREATE TABLE exercise_attempt(id INTEGER PRIMARY KEY, day TEXT,
                          exercise TEXT, bpm INTEGER, clean INTEGER, note TEXT, created_at REAL)''')
            db.execute("INSERT INTO exercise_attempt VALUES(1,?,'chords',80,1,'旧记录',0)", (day,))
            db.execute('ALTER TABLE practice_item DROP COLUMN active')
        store = PracticeStore(self.path)
        with closing(sqlite3.connect(self.path.with_suffix('.before-v04.sqlite3'))) as db:
            self.assertEqual(db.execute('SELECT note FROM exercise_attempt').fetchone()[0], '旧记录')
            self.assertNotIn('skill_id', {r[1] for r in db.execute('PRAGMA table_info(exercise_attempt)')})
        self.assertEqual(len(store.get_day(day)[1]), 6)
        self.assertEqual(store.skill_progress()['legacy:chords']['best'], 80)
        self.assertFalse(store.exercise_progress())
        store.record_attempt(day, 'chords', 50, True)
        self.assertEqual(PracticeStore(self.path).exercise_progress()['chords']['latest']['streak'], 1)

    def test_changing_course_does_not_inherit_old_speed(self):
        first, second = '2026-12-15', '2026-12-16'
        self.deploy(first)
        self.store.record_attempt(first, 'chords', 80, True)
        self.store.toggle_milestone(1, first)
        self.deploy(second)
        plan = self.store.plan_for(self.store.get_day(second)[0])
        self.assertEqual(plan.stage, 2)
        self.assertNotIn('chords', self.store.exercise_progress(plan.stage))
        self.assertEqual(suggested_bpm('chords'), 50)
        self.assertEqual(self.store.exercise_progress(1)['chords']['best'], 80)

    def test_two_passes_must_match_content_and_speed(self):
        day = '2026-12-15'
        self.deploy(day)
        def attempt(bpm, clean=True, **context):
            skill = self.store.record_attempt(day, 'chords', bpm, clean, **context)
            return self.store.skill_progress()[skill.id]
        first = attempt(60)
        self.assertEqual(suggested_bpm('chords', first['latest']), 60)
        second = attempt(60)
        self.assertEqual(second['stable'], 60)
        self.assertEqual(suggested_bpm('chords', second['latest']), 65)
        self.assertEqual(attempt(65)['latest']['streak'], 1)
        self.assertEqual(attempt(65, False)['stable'], 60)
        for context in [dict(method='换位'), dict(division=2), dict(signature='3/4'), dict(passage='曲 A · 3-4')]:
            self.assertIsNone(attempt(65, **context)['stable'])
            self.assertEqual(attempt(65, **context)['stable'], 65)
            full = attempt(65)
            self.assertEqual(full['latest']['streak'], 1)
            self.assertEqual(full['stable'], 60)
        self.assertEqual(Skill.make('chords', 1, '曲 A').id, Skill.make('chords', 2, '曲 A').id)

    def test_progress_hint_tracks_same_speed_and_respects_limit(self):
        self.assertIn('50 BPM 达标 1 轮', progress_hint(dict(bpm=50, streak=1)))
        self.assertIn('连续达标 2 轮', progress_hint(dict(bpm=50, streak=2)))
        self.assertNotIn('提速', progress_hint(dict(bpm=50, streak=0)))
        self.assertNotIn('提速', progress_hint(dict(bpm=300, streak=1)))

    def test_recent_practices_restore_exact_variants_across_restarts(self):
        day = '2026-12-15'
        self.deploy(day)
        def record(name, bpm, **opts):
            return self.store.record_attempt(day, 'chords', bpm, True, passage=name, **opts)
        base = record('', 60)
        drill = record('', 55, method='换位')
        first = record('第 1 段', 75, method='换位', signature='3/4', division=2)
        second = record('第 1 段', 65, method='整句')
        record('第 1 段', 78, method='换位', signature='3/4', division=2)
        saved = PracticeStore(self.path).skill_progress()
        options = recent_practices(saved, base)
        self.assertEqual(list(options.values()), [first, second, drill])
        self.assertIn('78 BPM', next(iter(options)))
        self.assertIn('3/4 × 2', next(iter(options)))
        self.assertEqual(list(recent_practices(saved, Skill.make('chords', 2)).values()), [first, second])
        self.assertFalse(recent_practices(saved, Skill.make('rhythm', 1)))

    def test_tempo_offer_returns_to_stable_only_after_faster_failure(self):
        day = '2026-12-15'
        self.deploy(day)
        def offer(bpm, clean, **options):
            skill = self.store.record_attempt(day, 'chords', bpm, clean, **options)
            return tempo_offer('chords', self.store.skill_progress()[skill.id])
        self.assertIsNone(offer(60, True))
        self.assertEqual(offer(60, True), 65)
        self.assertIsNone(offer(65, True))
        self.assertEqual(offer(65, False), 60)
        self.assertIsNone(offer(65, False, method='换位'))
        self.assertIsNone(offer(60, False))
        self.assertIsNone(offer(55, False))

    def test_difficulty_does_not_grade_and_finish_does_not_double_count(self):
        day = '2026-12-15'
        self.deploy(day)
        self.store.toggle_item(day, 'setup')
        self.store.record_attempt(day, 'picking', 60, False)
        self.store.finish_task(day, 'picking', '正好', 60, True)
        self.store.finish_task(day, 'rhythm', '很轻松', 70)
        self.assertEqual(self.store.feedback(day), {'picking': '正好', 'rhythm': '很轻松'})
        self.assertEqual(len(self.store.day_attempts(day)), 1)
        self.assertFalse(self.store.day_attempts(day)[0]['clean'])
        self.store.finish_task(day, 'chords', '太吃力', 70, True)
        self.assertTrue(self.store.day_attempts(day)[0]['clean'])

    def test_latest_failure_does_not_replace_best_clean_speed(self):
        self.deploy('2026-12-15')
        for bpm, clean in [(50, True), (60, True), (65, False)]:
            self.store.record_attempt('2026-12-15', 'picking', bpm, clean, '1–2–3–4')
        progress = PracticeStore(self.path).exercise_progress()['picking']
        self.assertEqual((progress['first'], progress['best'], progress['count']), (50, 60, 3))
        self.assertEqual(suggested_bpm('picking', progress['latest']), 65)
        self.assertEqual(suggested_bpm('picking', {'bpm': 300, 'clean': True}), 300)
        self.assertEqual(suggested_bpm('picking'), 50)
        self.assertEqual(self.store.recent_attempts(1)[0]['note'], '1–2–3–4')

    def test_template_changes_do_not_reorder_existing_days_or_erase_progress(self):
        day = '2026-12-15'
        default = [item.key for item in self.store.sequence('quick')]
        chosen = default[::-1]
        self.store.save_template('quick', chosen)
        self.deploy(day)
        self.store.toggle_item(day, chosen[0])
        self.store.save_template('quick', default)
        self.store.deploy(day, 'quick')
        self.assertEqual([item.key for item in self.store.sequence(day)], chosen)
        with self.assertRaises(ValueError):
            self.store.change_mode(day, 'standard', [chosen[0]] * len(chosen))
        self.assertEqual(self.store.get_day(day)[0]['mode'], 'quick')
        self.store.change_mode(day, 'standard', default)
        self.assertTrue(self.store.get_day(day)[1][chosen[0]])
        self.assertEqual([item.key for item in self.store.sequence(day)], default)

    def test_rejects_invalid_attempt_without_writing(self):
        self.deploy('2026-12-15')
        for bpm in [29, 301, 50.5, True]:
            with self.subTest(bpm=bpm), self.assertRaises(ValueError):
                self.store.record_attempt('2026-12-15', 'picking', bpm, True)
        for day, exercise, clean, note in [
            ('2026-12-16', 'picking', True, ''),
            ('2026-12-15', 'setup', True, ''),
            ('2026-12-15', 'picking', 1, ''),
            ('2026-12-15', 'picking', True, 'a' * 1001),
        ]:
            with self.subTest(day=day, exercise=exercise), self.assertRaises(ValueError):
                self.store.record_attempt(day, exercise, 50, clean, note)
        self.assertEqual(self.store.recent_attempts(), [])

    def test_attempts_count_as_practice_and_yesterday_keeps_streak(self):
        for day in ['2026-12-13', '2026-12-14', '2026-12-15']:
            self.deploy(day)
            self.store.record_attempt(day, 'picking', 50, True)
        stats = self.store.statistics('2026-12-16')
        self.assertEqual(stats['streak'], 3)
        self.assertEqual(stats['week_days'], 2)
        self.assertEqual(stats['week_seconds'], 0)
        self.assertEqual(self.store.statistics('2026-12-17')['streak'], 0)


if __name__ == '__main__':
    unittest.main()
