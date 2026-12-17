import os
import tempfile
import unittest
from copy import deepcopy
from unittest.mock import patch
from pathlib import Path

import app
import engine


class CatalogWorkflow(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        for setting in (patch.object(app,'SQLITE',str(Path(t.name)/'test.db')),patch.dict(os.environ,{'CAMPUS_OFFLINE':'1'})):
            setting.start()
            self.addCleanup(setting.stop)
        app.init_db()
        self.client=app.app.test_client()
        self.payload=dict(rev=0,mode='add',venue_id='C',name='研讨室',capacity=100,projector_available=True,
                          valid_from='2026-12-18',valid_through='2026-12-18',prices=dict(rent=300,projector=50,materials=2),
                          slots=[dict(start='2026-12-18T13:00',end='2026-12-18T17:00',status='available')])

    def save(self,p,status=200):
        r=self.client.post('/api/catalog',json=p)
        self.assertEqual(r.status_code,status,r.data)
        return r.get_json()

    def create(self):
        return self.client.post('/api/sessions',json={}).get_json()

    def finish(self,s):
        url='/api/sessions/'+s['id']
        s=self.client.post(url+'/message',json=dict(rev=s['rev'],text=engine.EXAMPLE['message'])).get_json()
        for _ in range(3):
            s=self.client.post(url+'/step',json=dict(rev=s['rev'])).get_json()
        return s

    def test_create_edit_and_session_snapshots(self):
        old=self.create()
        data=self.save(self.payload)
        first=self.create()
        slot=next(x for x in data['slots'] if x['venue_id']=='C')
        edit=deepcopy(self.payload)
        edit.update(rev=1,mode='edit',capacity=110,name='大研讨室')
        edit['slots'][0].update(source_id=slot['source_id'],end='2026-12-18T18:00')
        edit['prices']['rent']=400
        self.save(edit)
        app.init_db()
        self.assertEqual(self.client.get('/api/catalog').get_json()['rev'],2)
        for session,winner,total in [(old,'A',1160),(first,'C',470),(self.create(),'C',570)]:
            s=self.finish(session)
            self.assertEqual((s['plan']['winners'],s['plan']['total']),([winner],total))
            self.assertIn('Q1-'+winner+'-rent',s['sources'])
        result=self.client.post('/api/tasks',json={'role':'budget','text':'2026 年 12 月 18 日 C 厅 60 人需要投影，预算 1800 元。'}).get_json()
        self.assertEqual(result['cost'][0]['total'],570)

    def test_invalid_and_concurrent_changes(self):
        bad=deepcopy(self.payload);bad['slots']*=2
        self.save(bad,400)
        self.save(dict(self.payload,prices={'rent':-1}),400)
        self.assertEqual(self.client.get('/api/catalog').get_json()['rev'],0)
        self.save(self.payload)
        self.save(self.payload,409)
        self.save(dict(self.payload,rev=1),400)

    def test_out_of_date_quote(self):
        self.save(dict(self.payload,valid_through='2026-12-17',valid_from='2026-12-16'))
        s=self.finish(self.create())
        self.assertEqual(s['plan']['outcome'],'阶段性安排')
        self.assertEqual([r['venue'] for r in s['cost']],['A','B'])
        self.assertIn('Q1-C-validity',s['sources'])
