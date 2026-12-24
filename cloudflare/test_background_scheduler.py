"""F04 deadlines and transaction faults with real migrations, synthetic rows."""
import asyncio,contextvars,json,sqlite3,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime,timezone
from test_storage import FakeStorage
from sqlite_storage import StorageDatabase,REQUEST_SCOPE
from background_scheduler import Scheduler,WATCHDOG
from backend.database import initialize

class AlarmStorage(FakeStorage):
 def __init__(self):super().__init__();self.alarm=None;self.set_calls=[];self.fault=False
 async def transaction(self,callback):
  previous=self.alarm;self.db.execute('SAVEPOINT async_scheduler')
  try:
   if getattr(self,'clear_context',False):
    await asyncio.create_task(callback(self),context=contextvars.Context())
   else:await callback(self)
   self.db.execute('RELEASE async_scheduler')
  except BaseException:
   self.db.execute('ROLLBACK TO async_scheduler');self.db.execute('RELEASE async_scheduler');self.alarm=previous;raise
 async def getAlarm(self):return self.alarm
 async def setAlarm(self,at):
  self.set_calls.append(at);self.alarm=at
  if self.fault:raise RuntimeError('synthetic alarm failure')

class BackgroundSchedulerTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  root=Path('/qa/test-databases')if Path('/qa').exists()else Path(__file__).resolve().parents[2]/'test-databases';root.mkdir(exist_ok=True)
  cls.temp=tempfile.TemporaryDirectory(dir=root);cls.base=Path(cls.temp.name)/'base.sqlite3';initialize(cls.base)
 @classmethod
 def tearDownClass(cls):cls.temp.cleanup()
 def setUp(self):
  self.storage=AlarmStorage();self.addCleanup(self.storage.db.close);db=self.storage.db
  source=sqlite3.connect(self.base);source.backup(db);source.close();db.execute('PRAGMA foreign_keys=ON')
  db.execute("INSERT INTO students(id,student_code,full_name,grade_level)VALUES(1,'F04-QA','Synthetic',5)")
  db.execute("INSERT INTO family_accounts(id,email,password_hash,registration_key,registration_digest,created_at)VALUES(1,'qa@example.test','not-a-login','qa','qa','2026-12-19T00:00:00Z')")
  db.execute('DELETE FROM student_journey_dirty');db.execute('CREATE TABLE qa_marker(id INTEGER PRIMARY KEY)')
  # F04 assertions start with F02's empty backfill completed.
  db.execute('UPDATE practice_history_work_v2 SET phase=2,ready=1,next_due_ms=NULL')
  self.database=StorageDatabase(self.storage);self.now=int(time.time()*1000)
  self.scheduler=Scheduler(self.storage,clock=lambda:self.now,await_sync=asyncio.run);self.database.atomic_transaction=self.scheduler.atomic
  self.database.transaction(lambda:None)
  self.database.transaction(lambda:[self.scheduler.put(job,None)for job in ('boss','ai','trial','mail','journey','metadata')])
  self.storage.alarm=None;self.storage.set_calls=[]
 def sql(self,sql,args=()):
  def write():
   with self.database.connect(True)as db:return db.execute(sql,args)
  return self.database.run(write)
 def due(self,job):return self.storage.db.execute('SELECT next_due_ms FROM background_due_v1 WHERE job=?',(job,)).fetchone()[0]
 def stamp(self,ms=None):return datetime.fromtimestamp((self.now if ms is None else ms)/1000,timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
 def ai(self,identity='ai-qa',state='queued',generation=1):
  self.sql("INSERT INTO practice_ai_jobs(id,provider,attempt_id,student_id,position,question_id,snapshot_json,submission_text,state,created_at,updated_at,generation)VALUES(?,'school','qa',1,1,'qa','{}','',?,?,?,?)",(identity,state,self.stamp(),self.stamp(),generation))
 def boss(self):self.sql("INSERT INTO boss_events(id,boss,day,slot,opens_at,closes_at,max_hp,hp,status,bank_revision)VALUES('qa','qa','2026-12-19','qa',?,?,100,100,'open','qa')",(self.now//1000-1,self.now//1000+600))
 def mail(self,identity='mail-qa'):
  self.sql("INSERT INTO mail_outbox(id,event_key,kind,family_id,recipient,ref,created_at,expires_at,next_at)VALUES(?,?,'reset',1,'qa@example.test','qa',?,?,?)",(identity,identity,self.stamp(),self.stamp(self.now+600000),self.stamp()))
 def test_ai_source_due_and_alarm_commit_together(self):
  self.ai();self.assertIsNotNone(self.due('ai'));self.assertLessEqual(self.storage.alarm,self.now+1200)
 def test_async_sdk_callback_explicitly_restores_existing_request_scope(self):
  self.storage.clear_context=True;self.ai()
  self.assertEqual(self.storage.db.execute('SELECT state FROM practice_ai_jobs').fetchone()[0],'queued')
  self.assertIsNone(REQUEST_SCOPE.get());self.assertLessEqual(self.storage.alarm,self.now+1200)
 def test_existing_non_idempotent_provider_replay_with_durable_atomic_wrapper(self):
  import test_release_bridge as bridge_tests
  for name in ('test_new_upload_and_same_request_retry_create_only_one_remote_video','test_uncertain_reply_keeps_reservation_and_recovers_without_another_post','test_known_provider_rejection_removes_reservation_without_recreating_it'):
   with self.subTest(name=name),patch.object(bridge_tests,'FakeStorage',AlarmStorage):
    case=bridge_tests.BunnyReplayTests(name);case.setUp()
    try:
     case.storage.clear_context=True
     scheduler=Scheduler(case.storage,await_sync=asyncio.run);case.database.atomic_transaction=scheduler.atomic
     getattr(case,name)()
    finally:case.tearDown();case.doCleanups()
 def test_alarm_failure_rolls_back_business_source_and_deadline(self):
  before=list(self.storage.db.execute('SELECT *FROM background_due_v1'));self.storage.fault=True
  with self.assertRaises(RuntimeError):self.ai()
  self.assertEqual(self.storage.db.execute('SELECT count(*)FROM practice_ai_jobs').fetchone()[0],0)
  self.assertEqual(list(self.storage.db.execute('SELECT *FROM background_due_v1')),before);self.assertIsNone(self.storage.alarm)
 def test_callback_failure_rolls_back_source_and_keeps_existing_alarm(self):
  self.storage.alarm=self.now+2000
  def failed():
   with self.database.connect(True)as db:db.execute('INSERT INTO qa_marker VALUES(1)')
   raise RuntimeError('synthetic crash before arm')
  with self.assertRaises(RuntimeError):self.database.run(failed)
  self.assertEqual(list(self.storage.db.execute('SELECT *FROM qa_marker')),[]);self.assertEqual(self.storage.alarm,self.now+2000)
 def test_boss_deadline_never_pushes_earlier_ai_alarm(self):
  self.ai();first=self.storage.alarm;self.boss();self.assertEqual(self.storage.alarm,first)
 def test_reset_advances_a_later_watchdog(self):
  self.storage.alarm=self.now+WATCHDOG;self.mail();self.assertLessEqual(self.storage.alarm,self.now+1200)
 def test_unchanged_update_does_not_write_due_or_alarm(self):
  self.ai();before=list(self.storage.db.execute('SELECT *FROM background_due_v1'));calls=len(self.storage.set_calls)
  self.sql('UPDATE practice_ai_jobs SET state=state,updated_at=updated_at');self.assertEqual(list(self.storage.db.execute('SELECT *FROM background_due_v1')),before);self.assertEqual(len(self.storage.set_calls),calls)
 def test_pending_writes_coalesce_and_running_owner_observes_new_work(self):
  self.mail();first=self.storage.db.execute("SELECT revision FROM background_due_v1 WHERE job='mail'").fetchone()[0]
  self.mail('mail-two');self.assertEqual(self.storage.db.execute("SELECT revision FROM background_due_v1 WHERE job='mail'").fetchone()[0],first)
  self.now+=2000;revision=self.database.transaction(lambda:self.scheduler.claim('mail'))['result'];self.assertIsNotNone(revision)
  self.mail('mail-three');self.assertGreater(self.storage.db.execute("SELECT revision FROM background_due_v1 WHERE job='mail'").fetchone()[0],revision)
 def test_metadata_stale_completion_cannot_clear_new_revision(self):
  self.database.transaction(lambda:self.scheduler.put('metadata',self.now-1));revision=self.database.transaction(lambda:self.scheduler.claim('metadata'))['result']
  self.sql('UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1')
  self.database.transaction(lambda:self.scheduler.finish('metadata',revision,False));self.assertIsNotNone(self.due('metadata'))
 def test_job_failure_retains_retry_without_mutating_other_deadline(self):
  self.database.transaction(lambda:self.scheduler.put('metadata',self.now-1));self.ai();ai=self.due('ai');revision=self.database.transaction(lambda:self.scheduler.claim('metadata'))['result']
  self.database.transaction(lambda:self.scheduler.finish('metadata',revision,False,True));self.assertEqual(self.due('ai'),ai);self.assertEqual(self.due('metadata'),self.now+10000)
 def test_cold_recovery_restores_queued_ai_after_ram_is_lost(self):
  self.ai();expected=self.due('ai');self.storage.alarm=None
  recovered=Scheduler(self.storage,clock=lambda:self.now,await_sync=asyncio.run);self.database.atomic_transaction=recovered.atomic;self.database.transaction(lambda:None)
  self.assertTrue(recovered.started);self.assertEqual(self.storage.alarm,expected)
 def test_cold_recovery_does_not_rewarm_completed_metadata(self):
  recovered=Scheduler(self.storage,clock=lambda:self.now,await_sync=asyncio.run);self.database.atomic_transaction=recovered.atomic
  self.database.transaction(lambda:None);self.assertIsNone(self.due('metadata'))
 def test_cold_recovery_uses_durable_rows_without_boss_source_query(self):
  self.boss();statements=[];self.storage.db.set_trace_callback(statements.append)
  recovered=Scheduler(self.storage,clock=lambda:self.now,await_sync=asyncio.run);self.database.atomic_transaction=recovered.atomic;self.database.transaction(lambda:None)
  self.assertFalse(any('boss_events'in sql.lower()for sql in statements))
 def test_uninitialised_scheduler_reconciles_old_sources_once(self):
  self.boss();self.storage.db.execute("UPDATE background_due_v1 SET next_due_ms=NULL,state='idle',recovery_version=0")
  recovered=Scheduler(self.storage,clock=lambda:self.now,await_sync=asyncio.run);self.database.atomic_transaction=recovered.atomic;self.database.transaction(lambda:None)
  self.assertIsNotNone(self.due('boss'));self.assertEqual(self.storage.db.execute("SELECT recovery_version FROM background_due_v1 WHERE job='metadata'").fetchone()[0],1)
 def test_cold_recovery_preserves_metadata_retry_deadline_and_failure(self):
  self.database.transaction(lambda:self.scheduler.put('metadata',self.now+100000,failure=True))
  before=self.storage.db.execute("SELECT *FROM background_due_v1 WHERE job='metadata'").fetchone()
  recovered=Scheduler(self.storage,clock=lambda:self.now,await_sync=asyncio.run);self.database.atomic_transaction=recovered.atomic;self.database.transaction(lambda:None)
  self.assertEqual(self.storage.db.execute("SELECT *FROM background_due_v1 WHERE job='metadata'").fetchone(),before)
 def test_cold_recovery_reclaims_interrupted_metadata_without_clearing_work(self):
  self.database.transaction(lambda:self.scheduler.put('metadata',self.now-1));self.database.transaction(lambda:self.scheduler.claim('metadata'))
  expected=self.due('metadata')
  recovered=Scheduler(self.storage,clock=lambda:self.now,await_sync=asyncio.run);self.database.atomic_transaction=recovered.atomic;self.database.transaction(lambda:None)
  self.assertEqual(self.due('metadata'),expected);self.assertEqual(self.storage.db.execute("SELECT state FROM background_due_v1 WHERE job='metadata'").fetchone()[0],'pending')
 def test_claim_lease_prevents_immediate_retry_and_preserves_other_due_work(self):
  self.database.transaction(lambda:[self.scheduler.put(job,self.now-1)for job in('metadata','ai')])
  self.database.transaction(lambda:self.scheduler.claim('metadata'))
  self.assertEqual(self.due('metadata'),self.now+10000);self.assertNotIn('metadata',self.scheduler.due_jobs());self.assertIn('ai',self.scheduler.due_jobs())
  self.now+=10000;self.assertIn('metadata',self.scheduler.due_jobs())
 def test_provider_lease_never_hides_an_earlier_new_reset(self):
  self.ai();self.now+=2000;self.storage.alarm=None;self.database.transaction(lambda:self.scheduler.claim('ai'))
  self.assertEqual(self.due('ai'),self.now+181000);self.mail()
  self.assertLess(self.due('mail'),self.due('ai'));self.assertLessEqual(self.storage.alarm,self.now+1200)
 def test_claim_and_lease_roll_back_when_alarm_cannot_commit(self):
  self.database.transaction(lambda:self.scheduler.put('metadata',self.now-1));before=list(self.storage.db.execute('SELECT *FROM background_due_v1'))
  self.storage.alarm=None;self.storage.fault=True
  with self.assertRaises(RuntimeError):self.database.transaction(lambda:self.scheduler.claim('metadata'))
  self.assertEqual(list(self.storage.db.execute('SELECT *FROM background_due_v1')),before);self.assertIsNone(self.storage.alarm)
 def test_running_ai_recovers_at_existing_three_minute_stale_boundary(self):
  self.ai(state='running');due=self.scheduler.source_due('ai');self.assertGreater(due,self.now+179000);self.assertLessEqual(due,self.now+181000)
 def test_superseded_queued_generation_is_not_reprocessed(self):
  self.ai();self.ai('new-generation','done',2);self.assertIsNone(self.scheduler.source_due('ai'))
 def test_trial_clock_is_milliseconds_and_preserves_idle_retention(self):
  self.sql("INSERT INTO trial_browsers(id,secret_hash,csrf,created_at,expires_at)VALUES('qa','qa','qa',?,?)",(self.now,self.now+9999999))
  self.sql("INSERT INTO trial_sessions VALUES('qa-session','qa',1,?,?,?,NULL,'{}')",(self.now,self.now-1799000,self.now+999999))
  self.assertEqual(self.scheduler.source_due('trial'),self.now+1000)
 def test_trial_cleanup_source_is_not_changed_by_scheduler(self):
  self.sql("INSERT INTO trial_browsers(id,secret_hash,csrf,created_at,expires_at)VALUES('qa','qa','qa',?,?)",(self.now,self.now+500000))
  before=list(self.storage.db.execute('SELECT *FROM trial_browsers'));self.database.transaction(self.scheduler.reconcile_all);self.assertEqual(list(self.storage.db.execute('SELECT *FROM trial_browsers')),before)
 def test_vietnam_midnight_keeps_absolute_boss_and_trial_deadlines(self):
  self.now=int(datetime(2026,12,19,16,59,59,tzinfo=timezone.utc).timestamp()*1000)
  self.boss();boss_due=self.scheduler.source_due('boss');self.now+=2000
  self.assertEqual(self.stamp(),'2026-12-19T17:00:01Z');self.assertEqual(self.scheduler.source_due('boss'),boss_due)
  self.sql("INSERT INTO trial_browsers(id,secret_hash,csrf,created_at,expires_at)VALUES('midnight','midnight','qa',?,?)",(self.now,self.now+10000))
  self.assertEqual(self.scheduler.source_due('trial'),self.now+10001)
 def test_idle_alarm_remains_as_recovery_watchdog(self):
  self.database.transaction(lambda:None);self.assertEqual(self.storage.alarm,self.now+WATCHDOG)
 def test_no_provider_io_is_needed_to_arm_or_recover(self):
  self.ai();self.assertIsNone(REQUEST_SCOPE.get());self.assertTrue(self.scheduler.started)
 def test_mail_no_progress_keeps_legacy_retry_cadence_with_active_boss(self):
  self.boss();self.mail();self.now+=2000;revision=self.database.transaction(lambda:self.scheduler.claim('mail'))['result']
  self.database.transaction(lambda:self.scheduler.finish('mail',revision,False));self.assertEqual(self.due('mail'),self.now+10000)
 def test_no_schedule_hook_for_successful_finished_ai(self):
  self.ai(state='done');self.assertIsNone(self.due('ai'));self.assertEqual(self.storage.alarm,self.now+WATCHDOG)

if __name__=='__main__':unittest.main()
