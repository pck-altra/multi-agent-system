import unittest
from unittest.mock import patch
import os
import engine
import solo

@patch.dict(os.environ,{'CAMPUS_OFFLINE':'1'})
class IndependentRoles(unittest.TestCase):
    def test_venue_only(self):
        result=solo.run('venue',solo.EXAMPLES['venue'].replace('场地','B 厅'),{})
        self.assertEqual([v['venue'] for v in result['venue']],['B'])
        self.assertEqual({m['role'] for m in result['messages']},{'user','venue'})

    def test_budget_missing_date_or_expired_quote(self):
        with self.assertRaises(solo.InputError):solo.run('budget','B 厅 60 人需要投影',{})
        result=solo.run('budget',solo.EXAMPLES['budget'].replace('18 日','19 日'),{})
        self.assertIsNone(result['cost'])
        self.assertTrue(any(j['status']=='待核实' and 'Q1-有效期' in j['supports'] for j in result['ledger']))

    def test_planner_changed_material(self):
        rows=[dict(r) for r in solo.SAMPLE_ROWS]
        rows[0].update(status='淘汰',basis='使用方确认 A 厅时段冲突')
        state=solo.run('planner',solo.EXAMPLES['planner'],{'rows':rows})
        self.assertEqual(state['plan']['winners'],['B'])
        self.assertEqual(state['plan']['total'],1560)
        self.assertEqual({m['role'] for m in state['messages']},{'user','planner'})
        self.assertIn('IN-C-B',state['sources'])
        self.assertNotIn('IN-C-A',state['sources'])

    def test_missing_material(self):
        with self.assertRaises(solo.InputError):solo.run('planner',solo.EXAMPLES['planner'],{})
