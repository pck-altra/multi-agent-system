"""Acceptance paths via Flask's HTTP client and an isolated local database."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
import engine

CASES=json.loads((engine.DATA.parent/'cases.json').read_text())['cases']

class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        patcher=patch.object(app,'SQLITE',str(Path(self.temp.name)/'test.sqlite'))
        patcher.start();self.addCleanup(patcher.stop)
        mode=patch.dict(os.environ,{'CAMPUS_OFFLINE':'1'})
        mode.start();self.addCleanup(mode.stop)
        app.init_db()
        self.client=app.app.test_client()
        self.s=self.client.post('/api/sessions',json={}).get_json()

    def post(self,action,**body):
        result=self.client.post('/api/sessions/'+self.s['id']+'/'+action,json={'rev':self.s['rev'],**body})
        self.assertEqual(result.status_code,200,result.data)
        self.s=result.get_json()

    def first_cost(self):
        self.post('message',text=engine.EXAMPLE['message'])
        self.assertEqual(self.s['phase'],'venue')
        self.post('step');self.post('step')
        self.assertEqual([(x['venue'],x['total']) for x in self.s['cost']],[('A',1160),('B',1560)])

    def finish(self):
        for _ in range(8):
            if self.s['phase'] in ('done','input'):break
            self.post('step')
        self.assertEqual(self.s['phase'],'done')

    def test_normal(self):
        self.first_cost();self.finish()
        p=self.s['plan']
        self.assertEqual((p['winners'],p['total'],p['balance']),(['A'],1160,640))
        self.assertEqual((p['agenda'][0]['start'],p['agenda'][-1]['end']),('14:00','16:00'))
        self.assertEqual(self.client.get('/api/sessions/'+self.s['id']).get_json(),self.s)
        refs={r['id'] for r in self.s['ledger']+self.s['messages']}|set(self.s['sources'])
        for r in self.s['ledger']:self.assertTrue(set(r['supports']+r['conflicts'])<=refs)

    def test_change(self):
        self.first_cost()
        old=self.s['cost'][1]['ref']
        self.post('message',text=CASES[1]['interventions'][0]['message'])
        self.assertEqual(engine.record(self.s,old)['status'],'已失效')
        self.assertEqual(self.s['phase'],'venue')
        self.finish()
        self.assertEqual((self.s['plan']['winners'],self.s['plan']['total'],self.s['plan']['balance']),(['B'],1740,60))

    def test_conflict(self):
        self.first_cost()
        self.post('message',text=CASES[2]['interventions'][0]['message'])
        jid=self.s['claims'][0]['id']
        self.assertEqual(engine.record(self.s,jid)['status'],'待核实')
        self.post('step')
        self.assertEqual(engine.record(self.s,jid)['status'],'拒绝')
        self.assertIn('Q1-B-projector',engine.record(self.s,jid)['conflicts'])
        self.finish();self.assertEqual(self.s['cost'][1]['total'],1560)

    def test_budget_only(self):
        self.first_cost();self.finish()
        old=self.s['cost']
        self.post('message',text='预算改为 1000 元')
        self.assertEqual(self.s['phase'],'planner')
        self.assertEqual(self.s['cost'],old)
        self.finish();self.assertEqual(self.s['plan']['outcome'],'无可行场地')

    def test_missing_or_uncovered(self):
        self.post('message',text='大约 50 人')
        self.assertEqual(self.s['phase'],'input')
        self.post('message',text=engine.EXAMPLE['message'].replace('18 日','19 日'))
        self.finish();self.assertEqual(self.s['plan']['outcome'],'阶段性安排')

    def test_concurrency(self):
        self.first_cost()
        res=self.client.post('/api/sessions/'+self.s['id']+'/step',json={'rev':0})
        self.assertEqual(res.status_code,409)

if __name__=='__main__':unittest.main()
