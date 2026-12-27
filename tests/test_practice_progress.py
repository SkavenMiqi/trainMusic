import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from curriculum import suggested_bpm
from practice_store import PracticeStore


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
