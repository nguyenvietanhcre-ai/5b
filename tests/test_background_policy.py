import json,sqlite3,unittest
from datetime import datetime,timezone,timedelta
from email.message import Message
from types import SimpleNamespace
from unittest.mock import patch
from backend import practice_sessions as clock,draft_beacon,presence,platform_api as api

class BackgroundContractTests(unittest.TestCase):
    def test_new_lease_survives_negotiated_interval_and_jitter(self):
        row={'state':'running','remaining_ms':600000,'total_ms':600000,'checkpoint_at':1000,'lease_until':1135}
        for elapsed in(19,45,60,100):
            with self.subTest(elapsed=elapsed),patch.object(clock.time,'time',return_value=1000+elapsed):
                value=clock.project(row)
                self.assertEqual(value['runState'],'running');self.assertEqual(value['remainingMs'],600000-elapsed*1000)
                self.assertEqual(value['heartbeatIntervalMs'],45000);self.assertTrue(value['presenceIncluded'])
        with patch.object(clock.time,'time',return_value=1136):self.assertEqual(clock.project(row)['runState'],'paused')
    def test_existing_short_lease_rows_are_not_rewritten_by_projection(self):
        row={'state':'running','remaining_ms':600000,'total_ms':600000,'checkpoint_at':1000,'lease_until':1018};before=dict(row)
        with patch.object(clock.time,'time',return_value=1019):self.assertEqual(clock.project(row)['runState'],'paused')
        self.assertEqual(row,before)
    def test_submitted_clock_does_not_resume_in_projection(self):
        row={'state':'submitted','remaining_ms':100,'total_ms':600000,'checkpoint_at':1000,'lease_until':1135}
        with patch.object(clock.time,'time',return_value=1050):self.assertEqual(clock.project(row)['runState'],'submitted')
    def handler(self,origin='https://qa.example.invalid'):
        headers=Message();headers['Origin']=origin
        return SimpleNamespace(headers=headers)
    def envelope(self):return {'csrf':'synthetic-csrf','context':'synthetic-child-context','payload':{'position':1,'revision':0,'requestKey':'synthetic-key','note':{}}}
    def test_beacon_has_narrow_route_and_preserves_payload(self):
        for route in ['/api/v1/exams/4/scratch/beacon','/api/v1/school-exams/attempts/'+'a'*32+'/scratch/beacon']:
            h=self.handler();body=self.envelope()
            with patch.object(api,'same_origin',return_value=True):path,payload=draft_beacon.normalize(h,'POST',route,body)
            self.assertEqual(path,route[:-7]);self.assertIs(payload,body['payload']);self.assertEqual(h.headers['X-CSRF-Token'],body['csrf']);self.assertEqual(h.headers['X-Family-Context'],body['context'])
    def test_beacon_cannot_be_used_to_exempt_another_mutation(self):
        route='/api/v1/exams/4/answers';h=self.handler();body=self.envelope()
        self.assertEqual(draft_beacon.normalize(h,'POST',route,body),(route,body));self.assertIsNone(h.headers['X-CSRF-Token'])
    def test_cross_origin_and_missing_origin_beacons_are_rejected(self):
        for present,allowed in[(True,False),(False,True)]:
            h=self.handler()
            if not present:del h.headers['Origin']
            with patch.object(api,'same_origin',return_value=allowed),self.assertRaises(api.APIError):draft_beacon.normalize(h,'POST','/api/v1/exams/4/scratch/beacon',self.envelope())
    def test_ambiguous_or_injected_beacon_auth_is_rejected(self):
        for key,value in[('csrf','bad\r\nInjected: x'),('csrf',''),('context','x'*513)]:
            body=self.envelope();body[key]=value
            with patch.object(api,'same_origin',return_value=True),self.assertRaises(api.APIError):draft_beacon.normalize(self.handler(),'POST','/api/v1/exams/4/scratch/beacon',body)
        h=self.handler();h.headers['X-CSRF-Token']='another-session'
        with patch.object(api,'same_origin',return_value=True),self.assertRaises(api.APIError):draft_beacon.normalize(h,'POST','/api/v1/exams/4/scratch/beacon',self.envelope())
    def test_beacon_rejects_extra_envelope_fields(self):
        body=self.envelope();body['studentId']=2
        with patch.object(api,'same_origin',return_value=True),self.assertRaises(api.APIError):draft_beacon.normalize(self.handler(),'POST','/api/v1/exams/4/scratch/beacon',body)
    def test_presence_heartbeat_joins_one_interval_and_preserves_closed_history(self):
        db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row
        db.execute('CREATE TABLE online_intervals(id INTEGER PRIMARY KEY,student_id INTEGER,started_at TEXT,last_seen_at TEXT,ended_at TEXT)')
        session={'student_id':7};start=datetime(2026,12,24,3,tzinfo=timezone.utc)
        for delta in(0,45,90):
            with patch.object(api,'now',return_value=start+timedelta(seconds=delta)):presence.touch(db,session)
        self.assertEqual(db.execute('SELECT count(*)FROM online_intervals').fetchone()[0],1)
        with patch.object(api,'now',return_value=start+timedelta(seconds=200)):presence.touch(db,session)
        rows=db.execute('SELECT * FROM online_intervals ORDER BY id').fetchall();self.assertEqual(len(rows),2);self.assertEqual(rows[0]['ended_at'],rows[0]['last_seen_at']);db.close()

if __name__=='__main__':unittest.main()
