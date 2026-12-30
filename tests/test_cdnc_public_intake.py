"""RAM-only fault injection: rolled-back SQL still uses provider allowance."""
import sys,json,unittest
from pathlib import Path
from unittest.mock import patch
J=Path(__file__).resolve().parents[1]
cloud=J/'cloudflare'
if not(cloud/'cdnc_public_intake.py').is_file():
 cloud=next((parent/'source-main/cloudflare'for parent in J.parents if(parent/'source-main/cloudflare/cdnc_public_intake.py').is_file()),cloud)
sys.path[:0]=[str(J),str(cloud)]
import cdnc_public_intake as sync
from test_storage import FakeStorage
from sqlite_storage import StorageDatabase,Connection
from backend.platform_api import APIError

class PublicBudgetTests(unittest.TestCase):
 def test_paid_metadata_isolate_change_reserves_lost_large_read_cost(self):
  with patch.object(sync,'P',{'verified':True}):
   delta,_=sync.metered_charge(self.database,{'phase':'metadata_running','day':sync.day()},(10,20,0,0,0),(12,120,0,0,0))
  self.assertEqual(delta,[2,8000100])
 def test_paid_metadata_same_epoch_does_not_charge_cold_reserve_twice(self):
  epoch=str(self.database.metrics.started)+':'+str(self.database.metrics.epoch)
  s={'phase':'metadata_running','day':sync.day(),'meterEpoch':epoch,'meterLast':[10,20]}
  with patch.object(sync,'P',{'verified':True}):delta,_=sync.metered_charge(self.database,s,(10,20,0,0,0),(12,120,0,0,0))
  self.assertEqual(delta,[2,100])
 def setUp(self):
  self.storage=FakeStorage();self.addCleanup(self.storage.db.close);self.database=StorageDatabase(self.storage)
  self.storage.db.execute('CREATE TABLE '+sync.JOBS+'(id TEXT PRIMARY KEY,data_json TEXT NOT NULL)');self.storage.db.execute('CREATE TABLE marker(id INTEGER PRIMARY KEY,value TEXT)')
  self.m={'id':'synthetic','recordCount':3,'policy':{'dailyRowsWritten':60000,'dailyRowsRead':1000000,'writeHeadroom':1500,'readHeadroom':5000,'maxDatabaseBytes':943718400}}
  self.addCleanup(patch.stopall);patch.object(sync,'M',self.m).start();patch.object(sync,'V',None).start();patch.object(sync,'P',None).start();patch.object(sync,'size',lambda db:0).start();patch.object(sync,'COLD_READ_RESERVE',0).start();patch.object(sync,'COLD_WRITE_RESERVE',0).start()
  self.s={'phase':'running','day':sync.day(),'written':0,'read':0,'processed':0,'nextWake':None}
  self.storage.db.execute('INSERT INTO '+sync.JOBS+' VALUES(?,?)',('synthetic',json.dumps(self.s)))
 def action(self,db,s):db.execute("INSERT INTO marker VALUES(1,'synthetic')");s['processed']+=1;return {}
 def test_overrun_rolls_back_content_but_charges_cost_and_prevents_retry(self):
  with patch.object(sync,'usage',side_effect=[(0,0,0,0,0),(20,1000001,0,0,0)]):
   with self.assertRaises(APIError)as raised:sync.bounded(self.database,self.action)
  self.assertEqual(raised.exception.status,429);self.assertEqual(self.storage.db.execute('SELECT count(*)FROM marker').fetchone()[0],0)
  state=sync.get(self.database);self.assertEqual(state['processed'],0);self.assertEqual(state['phase'],'paused_quota');self.assertGreater(state['read'],1000000)
  with patch.object(sync,'usage')as usage:
   with self.assertRaises(APIError):sync.bounded(self.database,self.action)
   self.assertEqual(usage.call_count,1) # Snapshot only; no repeated SQL batch.
  self.assertEqual(sync.get(self.database),state)
 def test_next_utc_day_resumes_from_last_committed_record(self):
  self.s.update(day='1900-01-01',read=1001000,written=60050,phase='paused_quota');self.storage.db.execute('UPDATE '+sync.JOBS+' SET data_json=?',(json.dumps(self.s),))
  with patch.object(sync,'usage',side_effect=[(0,0,0,0,0),(10,20,0,0,0)]):result,state=sync.bounded(self.database,self.action)
  self.assertEqual(state['day'],sync.day());self.assertEqual(state['read'],30);self.assertEqual(state['written'],20);self.assertEqual(state['processed'],1)
 def test_emergency_pause_remains_available_at_job_quota(self):
  self.s.update(read=1001000,written=60050);self.storage.db.execute('UPDATE '+sync.JOBS+' SET data_json=?',(json.dumps(self.s),))
  with patch.object(sync,'usage',return_value=(0,0,0,0,0)):state=sync.control(self.database,False)
  self.assertEqual(state['phase'],'paused_operator');self.assertIsNone(state['nextWake'])
 def test_content_guard_rejects_updates_deletes_schema_and_with_writes(self):
  guard=sync.ContentOnly(Connection(self.database))
  for sql in ["INSERT INTO accounts VALUES(1)","UPDATE questions SET grade_id=2","DELETE FROM questions","CREATE TABLE unsafe(id)","PRAGMA foreign_keys=OFF","WITH x AS(SELECT 1)DELETE FROM marker"]:
   with self.assertRaises(APIError):guard.execute(sql)
  self.assertEqual(guard.execute('SELECT count(*)FROM marker').fetchone()[0],0)
 def test_time_gate_performs_no_sql_and_rejects_premature_resume(self):
  with patch.object(sync,'now_ms',return_value=sync.START_AT-1),patch.object(sync,'get')as get:
   self.assertEqual(sync.tick(self.database)['phase'],'paused_until')
   with self.assertRaises(APIError)as raised:sync.control(self.database,True)
   self.assertEqual(raised.exception.status,423);get.assert_not_called()
 def test_review_staging_is_also_blocked_before_the_approved_time(self):
  with patch.object(sync,'gate_due',return_value=sync.START_AT),patch.object(sync,'bounded')as bounded:
   for call in [lambda:sync.review_segment(self.database,0,''),lambda:sync.review_assets(self.database,[]),lambda:sync.review_seal(self.database)]:
    with self.assertRaises(APIError)as raised:call()
    self.assertEqual(raised.exception.status,423)
   bounded.assert_not_called()
 def test_status_reports_effective_pause_without_reading_locked_storage(self):
  with patch.object(sync,'config'),patch.object(sync,'gate_due',return_value=sync.START_AT),patch.object(sync,'get')as get:
   state=sync.dispatch(self.database,{'action':'status','manifestId':'synthetic'})
   self.assertEqual(state['phase'],'paused_until');get.assert_not_called()
 def test_other_durable_objects_never_read_or_arm_this_queue(self):
  import asyncio
  from types import SimpleNamespace as NS
  owner=NS(ctx=NS(id='another-tenant'),env=NS(SCHOOLS=NS(idFromName=lambda name:'root'),TENANT_KEY='root'),database=self.database)
  with patch.object(sync,'get')as get,patch.object(sync,'usage')as usage,patch.object(sync,'arm')as arm:
   self.assertIsNone(sync.alarm_origin(owner));asyncio.run(sync.background(owner));get.assert_not_called();usage.assert_not_called();arm.assert_not_called()
 def test_missing_import_meter_cannot_raise_before_normal_application_alarm(self):
  import asyncio
  from types import SimpleNamespace as NS
  owner=NS(ctx=NS(id='root'),env=NS(SCHOOLS=NS(idFromName=lambda name:'root'),TENANT_KEY='root'),database=self.database)
  with patch.object(sync,'gate_due',return_value=0),patch.object(sync,'usage',side_effect=APIError('unavailable',503)),patch.object(sync,'get')as get:
   self.assertIsNone(sync.alarm_origin(owner));self.assertTrue(owner._cdnc_meter_unavailable);asyncio.run(sync.background(owner));get.assert_not_called()
 def test_0730_still_needs_explicit_health_confirmation(self):
  with patch.object(sync,'gate_due',return_value=0),patch.object(sync,'usage',return_value=(0,0,0,0,0)):
   state=sync.tick(self.database);self.assertEqual(state['phase'],'paused_waiting_health')
 def test_outer_alarm_and_preflight_cost_are_included(self):
  with patch.object(sync,'usage',return_value=(120,900,0,0,0)):
   _,state=sync.bounded(self.database,self.action,origin=(100,100,0,0,0))
  self.assertEqual(state['written'],30);self.assertEqual(state['read'],810)
 def test_sql_between_batches_is_counted_even_if_outside_import(self):
  epoch=str(self.database.metrics.started)+':'+str(self.database.metrics.epoch)
  self.s.update(meterEpoch=epoch,meterLast=[10,100]);self.storage.db.execute('UPDATE '+sync.JOBS+' SET data_json=?',(json.dumps(self.s),))
  with patch.object(sync,'usage',return_value=(40,1000,0,0,0)):
   _,state=sync.bounded(self.database,self.action,origin=(30,900,0,0,0))
  self.assertEqual(state['written'],40);self.assertEqual(state['read'],910)
 def test_incomplete_observation_rolls_back_and_keeps_provider_cost(self):
  with patch.object(sync,'usage',side_effect=[(0,0,0,0,0),(20,700000,0,1,0)]):
   with self.assertRaises(APIError)as raised:sync.bounded(self.database,self.action)
  self.assertEqual(raised.exception.status,503)
  self.assertEqual(self.storage.db.execute('SELECT count(*)FROM marker').fetchone()[0],0)
  state=sync.get(self.database);self.assertEqual(state['phase'],'failed');self.assertGreaterEqual(state['read'],700000);self.assertEqual(state['processed'],0)
 def test_closing_an_existing_cursor_cannot_create_observation_loss(self):
  with patch.object(sync,'usage',side_effect=[(0,0,0,1,0),(10,20,0,0,0)]):
   _,state=sync.bounded(self.database,self.action)
  self.assertEqual(state['processed'],1)
 def test_metadata_stays_held_through_pause_quota_and_import_completion(self):
  for phase in ['staging','running','review_running','paused_operator','paused_quota','failed']:
   self.s['phase']=phase;self.storage.db.execute('UPDATE '+sync.JOBS+' SET data_json=?',(json.dumps(self.s),))
   self.assertTrue(sync.metadata_deferred(self.database))
  self.s['phase']='complete';self.storage.db.execute('UPDATE '+sync.JOBS+' SET data_json=?',(json.dumps(self.s),));self.assertTrue(sync.metadata_deferred(self.database))
  with patch.object(sync,'M',None),patch.object(sync,'get')as get:
   self.assertFalse(sync.metadata_deferred(self.database));get.assert_not_called()
 def test_metadata_hold_does_not_build_and_acks_scheduler_without_retry_poll(self):
  import importlib.util
  location=J/'bounded_public_metadata.py'if(J/'bounded_public_metadata.py').is_file()else cloud/'bounded_public_metadata.py'
  spec=importlib.util.spec_from_file_location('metadata_hold_under_test',location);metadata=importlib.util.module_from_spec(spec);spec.loader.exec_module(metadata)
  with patch.object(sync,'metadata_deferred',return_value=True),patch.object(metadata,'_WARM_ORIGINAL')as warm:
   self.assertEqual(metadata.coalesced_warm(self.database,limit=1),0);warm.assert_not_called()
 def test_paid_does_not_reset_ledger_at_utc_midnight(self):
  self.s.update(day='1900-01-01',read=256462,written=58655)
  with patch.object(sync,'P',{'policy':{'dailyRowsRead':50000000,'dailyRowsWritten':1000000}}):
   self.assertEqual(sync.allowance(self.s),(58655,256462));self.assertTrue(sync.available(self.s))
 def test_paid_cannot_resume_source_after_loaded_content(self):
  self.s['phase']='content_loaded';self.storage.db.execute('UPDATE '+sync.JOBS+' SET data_json=?',(json.dumps(self.s),))
  with patch.object(sync,'usage',return_value=(0,0,0,0,0)),patch.object(sync,'gate_due',return_value=0):
   with self.assertRaises(APIError):sync.control(self.database,True)
 def test_paid_gate_removes_daily_reset_wait_but_keeps_initial_authorization_time(self):
  with patch.object(sync,'P',{'policy':{}}),patch.object(sync,'now_ms',return_value=sync.START_AT+1):self.assertEqual(sync.gate_due(),0)
  with patch.object(sync,'P',{'policy':{}}),patch.object(sync,'now_ms',return_value=sync.START_AT-1):self.assertEqual(sync.gate_due(),sync.START_AT)
if __name__=='__main__':unittest.main()
