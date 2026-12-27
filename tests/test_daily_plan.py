from datetime import date
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from coach_actions import act
from curriculum import EXERCISES, STAGE_PRACTICE
from daily_plan import DURATIONS, SKILLS, build_plan, minutes_for, mode_for
from guitar_guides import GUIDES
from lesson_tabs import lesson_tab
from practice_store import PracticeStore


DAY = '2026-12-19'


class PlanTests(unittest.TestCase):
    def test_eight_steps_five_stages_and_timed_phases(self):
        self.assertEqual(DURATIONS, (15, 30, 45, 60, 75, 90, 105, 120))
        for stage in range(1, 6):
            for recent in ({}, {k: [False, True, False] for k in SKILLS}, {'song': [False] * 3}):
                previous = {}
                for total in DURATIONS:
                    mode = mode_for(total)
                    self.assertEqual(minutes_for(mode), total)
                    plan = build_plan(DAY, mode, range(1, stage), recent)
                    self.assertEqual((plan.total, plan.stage), (total, stage))
                    self.assertEqual(set(plan.minutes), {item.key for item in EXERCISES})
                    rests = 0
                    for key, minutes in plan.minutes.items():
                        self.assertGreaterEqual(minutes, previous.get(key, 2))
                        self.assertLessEqual(minutes, total // 3)
                        phases = plan.phases(key)
                        self.assertEqual(sum(p.minutes for p in phases), minutes)
                        self.assertTrue(all(p.minutes > 0 and p.cue for p in phases))
                        rests += sum(p.minutes for p in phases if p.name == '休息')
                        seconds = 0
                        for phase in phases:
                            self.assertEqual(plan.phase_at(key, seconds), (phase, phase.minutes * 60))
                            seconds += phase.minutes * 60
                            self.assertEqual(plan.phase_at(key, seconds - 1), (phase, 1))
                        self.assertEqual(plan.phase_at(key, seconds), (None, 0))
                        self.assertIn(f'drill-{plan.lesson(key).drill}', GUIDES)
                    self.assertEqual(plan.rest, rests)
                    self.assertEqual(rests > 0, total >= 60)
                    previous = plan.minutes

    def test_validation(self):
        for bad in (True, 0, 14, 16, 90.0, '60', 135):
            with self.assertRaises(ValueError):
                mode_for(bad)
        for bad in ('m15', 'm16', 'm45', None, 'invalid', 120):
            with self.assertRaises(ValueError):
                minutes_for(bad)

    def test_focus_rotation_and_recent_failed_attempts(self):
        days = [f'2026-12-{i}' for i in range(10, 15)]
        self.assertEqual({build_plan(day, 'standard', [], {}).focus for day in days}, set(SKILLS))
        base = build_plan(DAY, 'standard', [], {})
        adapted = build_plan(DAY, 'standard', [], {'rhythm': [False], 'chords': [False, False, True]})
        self.assertTrue(adapted.weak)
        self.assertEqual(adapted.focus, 'chords')
        self.assertGreater(adapted.minutes['chords'], base.minutes['chords'])
        self.assertFalse(build_plan(DAY, 'standard', [], {'rhythm': [True, False]}).weak)
        self.assertEqual(build_plan(DAY, 'standard', {1, 3}, {}).stage, 2)
        self.assertEqual(build_plan(DAY, 'standard', range(1, 6), {}).stage, 5)

    def test_all_daily_tabs_loop_on_bar_boundaries(self):
        for stage, links in enumerate(STAGE_PRACTICE, 1):
            self.assertTrue(all(key in GUIDES for key in links))
            for key in SKILLS:
                tab = lesson_tab(stage, key)
                self.assertIsNone(tab.position(0, 1, 0))
                bars, extra = divmod(len(tab.columns), 4 * tab.division)
                self.assertGreater(bars, 0)
                self.assertEqual(extra, 0)
                for i, col in enumerate(tab.columns):
                    beat, sub = divmod(i, tab.division)
                    self.assertEqual(tab.position(beat // 4 + 1, beat % 4, sub), i)
                    self.assertTrue(tab.caption(i))
                    self.assertTrue(all(1 <= s <= 6 and 0 <= f <= 24 for s, f in col.notes))
                self.assertEqual(tab.position(1 + bars, 0, 0), 0)


class PlanStoreTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = PracticeStore(Path(folder.name) / 'practice.sqlite3')

    def test_optional_quick_round_then_standard_round(self):
        store = self.store
        original = store.sequence('quick')
        store.deploy(DAY, 'quick', short=True, focus_choice='chords')
        session, items = store.get_day(DAY)
        self.assertEqual(store.plan_for(session).minutes, {'setup': 2, 'chords': 8, 'song': 5})
        self.assertEqual([ex.key for ex in store.sequence(DAY)], ['setup', 'chords', 'song'])
        self.assertEqual(len(items), 3)
        store.toggle_item(DAY, 'setup')
        store.finish_task(DAY, 'chords', '正好', 60, True)
        store.toggle_item(DAY, 'song')
        self.assertIsNone(store.get_day(DAY)[0]['active_since'])
        self.assertEqual((store.history()[0]['done'], store.history()[0]['total']), (3, 3))
        self.assertEqual(len(store.round_attempts(DAY)), 1)
        store.change_mode(DAY, 'standard')
        session, items = store.get_day(DAY)
        self.assertFalse(any(items.values()))
        self.assertFalse(store.recorded(DAY, 'chords'))
        self.assertEqual(len(items), 6)
        self.assertEqual(store.history()[0]['total'], 3)
        summary = store.history()[0]
        self.assertEqual((summary['current_done'], summary['current_total'], summary['previous_rounds']), (0, 6, 1))
        self.assertEqual(len(store.round_attempts(DAY)), 0)
        self.assertEqual(store.sequence('quick'), original)
        self.assertEqual(self.store.feedback(DAY), {})
        self.assertEqual(len(store.day_attempts(DAY)), 1)

    def test_hidden_items_restored_after_mid_round_changes(self):
        self.store.deploy(DAY, 'quick')
        self.store.toggle_item(DAY, 'picking')
        self.store.change_mode(DAY, 'quick', short=True, focus_choice='rhythm')
        self.assertNotIn('picking', self.store.get_day(DAY)[1])
        with self.assertRaises(ValueError):
            self.store.toggle_item(DAY, 'picking')
        self.store.change_mode(DAY, 'quick')
        self.assertTrue(self.store.get_day(DAY)[1]['picking'])

    def test_scheduling_reason_override_and_frozen_order(self):
        store = self.store
        store.deploy(DAY, 'quick', short=True, focus_choice='chords')
        store.record_attempt(DAY, 'picking', 60, True)
        first = store.plan_for(store.get_day(DAY)[0])
        store.change_mode(DAY, 'quick', ['chords', 'setup', 'song'], keep_plan=True)
        self.assertEqual(first, store.plan_for(store.get_day(DAY)[0]))
        late = store.preview('2026-12-24', 'quick')
        self.assertEqual(late.focus, 'picking')
        self.assertIn('5天', late.reason)
        store.record_attempt(DAY, 'rhythm', 60, False)
        weak = store.preview('2026-12-24', 'quick')
        self.assertEqual(weak.focus, 'rhythm')
        self.assertIn('待巩固', weak.reason)
        manual = store.preview('2026-12-24', 'quick', focus_choice='chords')
        self.assertEqual(manual.focus, 'chords')
        self.assertFalse(manual.weak)
        with self.assertRaises(ValueError):
            store.preview(DAY, 'm30', short=True)

    def test_preview_is_read_only_and_snapshot_survives_new_attempts(self):
        store = self.store
        plan = store.preview(DAY, 'm75')
        self.assertIsNone(store.get_day(DAY)[0])
        store.deploy(DAY, 'm75')
        store.record_attempt(DAY, 'rhythm', 55, False)
        store.toggle_milestone(1, DAY)
        store.save_note(DAY, '闷音')
        store.toggle_item(DAY, 'setup')
        reopened = PracticeStore(store.path)
        self.assertEqual(reopened.plan_for(reopened.get_day(DAY)[0]), plan)
        store.change_mode(DAY, 'm120')
        session, done = store.get_day(DAY)
        updated = store.plan_for(session)
        self.assertEqual((updated.stage, updated.focus, updated.total), (2, 'rhythm', 120))
        self.assertTrue(done['setup'])
        self.assertEqual(session['note'], '闷音')
        self.assertEqual(len(store.day_attempts(DAY)), 1)

    def test_redeploy_completed_rounds(self):
        store = self.store
        with patch('practice_store.time.time') as now:
            now.return_value = 100
            store.deploy(DAY, 'quick')
            store.save_note(DAY, 'riff')
            store.record_attempt(DAY, 'rhythm', 55, False)
            for index, mode in enumerate(('quick', 'm30'), 1):
                now.return_value += 90
                for item in EXERCISES:
                    store.toggle_item(DAY, item.key)
                now.return_value += 50
                store = PracticeStore(store.path)
                store.change_mode(DAY, mode)
                session, done = store.get_day(DAY)
                self.assertFalse(any(done.values()))
                self.assertIsNotNone(session['active_since'])
                self.assertEqual(store.round_elapsed(session), 0)
                self.assertEqual(session['item_start'], 90 * index)
                self.assertEqual(store.elapsed(store.history()[0]), 90 * index)
                self.assertEqual(store.history()[0]['done'], len(EXERCISES))
                self.assertEqual(session['note'], 'riff')
                self.assertEqual(len(store.day_attempts(DAY)), 1)

    def test_timer_pause_resume_and_reorder(self):
        store = self.store
        with patch('practice_store.time.time') as now:
            now.return_value = 10
            store.deploy(DAY, 'm90')
            now.return_value = 50
            store.toggle_item(DAY, 'setup')
            now.return_value = 59
            store.pause(DAY)
            now.return_value = 200
            store.toggle_timer(DAY)
            store.toggle_item(DAY, 'song')
            now.return_value = 205
            session = store.get_day(DAY)[0]
            self.assertEqual(store.elapsed(session) - session['item_start'], 14)
            store.change_mode(DAY, 'm60', [e.key for e in reversed(EXERCISES)])
            session = store.get_day(DAY)[0]
            self.assertEqual(session['item_start'], 54)

    def test_pre_upgrade_plan_uses_original_minutes(self):
        with self.store.connect() as db:
            db.execute('DROP TABLE daily_plan')
            db.execute("INSERT INTO practice_day(day, mode, note) VALUES (?, 'standard', '此前的笔记')", (DAY,))
        store = PracticeStore(self.store.path)
        session = store.get_day(DAY)[0]
        self.assertEqual(session['note'], '此前的笔记')
        self.assertEqual(store.plan_for(session).minutes, {ex.key: ex.standard for ex in EXERCISES})

    def test_local_coach_shares_plan_and_validates_minutes(self):
        metro = SimpleNamespace(bpm=55, signature='4/4', division=2, accents=[], volume=.6,
                                count_in=False, running=False, audio_error=False)
        app = SimpleNamespace(day=DAY, store=self.store, page='today', metronome=metro,
                              coach_config=SimpleNamespace(control=True), review_week=date.fromisoformat(DAY))
        for minutes in DURATIONS:
            state = act(app, 'deploy_plan', {'minutes': minutes})
            self.assertEqual(state['minutes'], minutes)
            self.assertEqual(sum(i['minutes'] for i in state['items']), minutes)
            self.assertEqual(act(app, 'practice_history', {})['days'][0]['minutes'], minutes)
        with self.assertRaises(ValueError):
            act(app, 'deploy_plan', {'minutes': 119})
        self.assertEqual(act(app, 'practice_state', {})['minutes'], 120)
