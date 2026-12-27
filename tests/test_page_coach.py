import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ai_coach import CoachConfig
from curriculum import EXERCISES
from daily_plan import build_plan
from guitar_guides import chord_catalog, chord_name, DRILLS
from lesson_tabs import lesson_tab
from page_coach import ask_model, chord_page, drill_page, exercise_page, player_page


class PageCoachTests(unittest.TestCase):
    def test_local_detail_levels(self):
        page = chord_page('C')
        versions = [page.explain(mode=i) for i in range(4)]
        self.assertTrue(all(len(a) < len(b) for a, b in zip(versions, versions[1:])))
        self.assertIn('逐弦核对', versions[3])
        for level in range(4):
            self.assertIn('无名指按 5 弦 3 品', page.explain('第五弦怎么按', level))

    def test_all_positions(self):
        for chord in chord_catalog():
            for position in chord['positions']:
                page = chord_page(chord_name(chord), position)
                self.assertEqual(len(page.strings), 6)
        page = chord_page('C', chord_catalog()[0]['positions'][1])
        self.assertIn('食指按 5 弦 3 品', page.explain('第五弦怎么按'))
        self.assertIn('6 弦不弹', page.explain('右手怎么扫'))

    def test_drills(self):
        for index in range(len(DRILLS)):
            page = drill_page(f'drill-{index}')
            self.assertIn(page.tip, page.explain('怎么排查杂音'))
            self.assertIn(page.check, page.explain('怎么自检'))
        self.assertIn('只拨一次', drill_page('drill-14').explain('这个执法怎么练'))

    def test_stages_and_movable_chords(self):
        for stage in range(1, 6):
            daily = build_plan('2026-01-01', 'standard', set(range(1, stage)), {})
            for exercise in EXERCISES:
                base = exercise_page(exercise, daily)
                tab = lesson_tab(stage, exercise.key)
                if tab:
                    for i in range(len(tab.columns)):
                        player = SimpleNamespace(key=exercise.key, mode='lesson', lesson=tab, index=i,
                                                 coach_cues=lambda: (tab.caption(i), ''))
                        page = player_page(player, base)
                        self.assertIn(tab.caption(i), page.explain())
                        if stage == 3 and exercise.key == 'chords' and i == 4:
                            self.assertIn('6 弦 5 品', page.explain('第六弦'))

    @patch('page_coach.request_coach', return_value={'content': '可以'})
    def test_online_snapshot(self, request):
        config = CoachConfig(key='private_value', control=True)
        self.assertEqual(ask_model(config, chord_page('Am'), '怎么按', []), '可以')
        _, messages = request.call_args.args
        self.assertFalse(request.call_args.kwargs)
        self.assertIn('Am', messages[0]['content'])
        self.assertNotIn(config.key, str(messages))
