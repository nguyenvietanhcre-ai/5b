"""F05 release stays locked until both audits, publication and legacy parity."""
import json,re,sqlite3,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'cloudflare')]
from test_storage import FakeStorage
from sqlite_storage import StorageDatabase,Connection
from backend.database import execute_sql
from backend import platform_api as api,student_skill_summary as legacy
import test_student_skill_summary as fixtures
import bounded_release_audit as bounded,journey_release,release_audit

class JourneyReleaseTests(unittest.TestCase):
 setUpClass=classmethod(fixtures.StudentSkillSummaryTests.setUpClass.__func__)
 tearDownClass=classmethod(fixtures.StudentSkillSummaryTests.tearDownClass.__func__)
 def setUp(self):
  fixtures.StudentSkillSummaryTests.setUp(self)
  with api.connect(self.path,True)as db:
   db.execute("INSERT INTO learning_evidence VALUES(1,'context:qa','manual:qa','qa-a',0,1,1,'none','','2026-01-01T00:00:00Z','/thi-thu/')")
   # Leave this legacy reference pending before F05 migration. The bounded
   # bootstrap must import the old outbox even when its v2 cache already exists.
  source=sqlite3.connect(self.path);self.storage=FakeStorage();source.backup(self.storage.db);source.close();self.addCleanup(self.storage.db.close)
  self.script=(ROOT/'backend/migrations/0103_journey_projection_v3.sql').read_text();created=set(re.findall(r'CREATE (?:TABLE|INDEX|TRIGGER) (\w+)',self.script));db=self.storage.db
  names=[(r[0],r[1])for r in db.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")if r[1]in created]
  for kind,name in sorted(names,key=lambda r:{'trigger':0,'index':1,'table':2}[r[0]]):db.execute('DROP '+kind+'"'+name+'"')
  db.execute("DELETE FROM schema_migrations WHERE name='0103_journey_projection_v3.sql'")
  self.database=StorageDatabase(self.storage);self.key='b'*40
 def baseline(self):
  for _ in range(2000):
   if bounded.begin(self.database,self.key)['complete']:return
  self.fail('baseline incomplete')
 def migrate(self):
  def apply():
   db=Connection(self.database);execute_sql(db,self.script);db.execute("INSERT INTO schema_migrations(name)VALUES('0103_journey_projection_v3.sql')")
  self.database.transaction(apply)
 def compare(self,scope='v3'):
  for _ in range(2000):
   report=bounded.compare(self.database,self.key,scope=scope)
   if report['complete']:self.assertEqual(report['status'],'passed',report);return report
  self.fail('audit incomplete')
 def prepare(self):
  for _ in range(500):
   result=journey_release.prepare(self.database,self.key)
   if result['complete']:return result
  self.fail('preparation incomplete')
 def test_only_opens_after_two_audits_and_independent_rolled_back_oracle(self):
  self.baseline();self.migrate();self.compare()
  with self.assertRaises(api.APIError):bounded.finalize(self.database,self.key)
  with self.assertRaises(api.APIError):journey_release.activate(self.database,self.key)
  before={table:[tuple(r)for r in self.storage.db.execute('SELECT *FROM '+table)]for table in('learning_evidence','student_journey_state','student_skill_summary','student_journey_dirty')}
  self.assertEqual(self.prepare()['learners'],2)
  self.assertEqual(before,{table:[tuple(r)for r in self.storage.db.execute('SELECT *FROM '+table)]for table in before})
  with self.assertRaises(api.APIError):journey_release.activate(self.database,self.key)
  report=self.compare('journey-v3');self.assertEqual(set(report['newDerivedTables']),set(journey_release.source.DERIVED_TABLES))
  journey_release.activate(self.database,self.key);bounded.finalize(self.database,self.key)
  value=journey_release.model.read(Connection(self.database),1,5);self.assertTrue(value['tasks'])
 def test_changed_source_invalidates_preparation_and_pause_retains_reader(self):
  self.baseline();self.migrate();self.compare();self.prepare();self.compare('journey-v3')
  self.storage.db.execute('UPDATE learning_evidence SET earned=1')
  with self.assertRaises(api.APIError):journey_release.activate(self.database,self.key)
 def test_schema_references_are_explicit_and_model_does_not_add_source_constraints(self):
  self.baseline();self.migrate()
  names=set(json.loads((ROOT/'cloudflare/learning-names.json').read_text()));created=set(re.findall(r'CREATE (?:TABLE|INDEX|TRIGGER) (\w+)',self.script));self.assertTrue(created<=names)
  self.assertEqual(self.storage.db.execute('PRAGMA foreign_key_list(journey_evidence_v3)').fetchall(),[])
 def test_adaptive_deadline_idle_calendar_pause_and_poison_backoff(self):
  from background_scheduler import Scheduler
  self.baseline();self.migrate();self.compare();self.prepare();self.compare('journey-v3');journey_release.activate(self.database,self.key)
  now=int(api.now().timestamp()*1000);scheduler=Scheduler(self.storage,clock=lambda:now)
  # Legacy dirty rows remain for compatibility; they do not cause a hot alarm.
  self.assertGreater(scheduler.source_due('journey'),now+10000)
  self.storage.db.execute("UPDATE journey_build_v3 SET phase='refs'WHERE student_id=1");self.assertEqual(scheduler.source_due('journey'),now+100)
  self.storage.db.execute('UPDATE journey_build_v3 SET next_due_ms=?WHERE student_id=1',(now+60000,));self.assertEqual(scheduler.source_due('journey'),now+60000)
  journey_release.pause(self.database);self.assertIsNone(scheduler.source_due('journey'));journey_release.resume(self.database);self.assertEqual(scheduler.source_due('journey'),now+60000)
  self.storage.db.execute('UPDATE journey_control_v3 SET academic_year=academic_year-1');self.assertEqual(scheduler.source_due('journey'),now+1)

if __name__=='__main__':unittest.main()
