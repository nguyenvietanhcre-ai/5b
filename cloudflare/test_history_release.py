"""F02 operator gate: exact audits, resumable parity and activation failure."""
import json,re,sqlite3,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'cloudflare')]
from test_storage import FakeStorage
from sqlite_storage import StorageDatabase,Connection
from backend.database import execute_sql
from backend import platform_api as api,history_index as index
import test_history_index_v2 as fixtures
import bounded_release_audit as bounded,history_release,release_audit

class HistoryReleaseTests(unittest.TestCase):
 def setUp(self):
  self.fixture=fixtures.HistoryIndexTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
  with api.connect(self.fixture.path,True)as db:
   for _ in range(15):self.fixture.clone(db)
  source=sqlite3.connect(self.fixture.path);self.storage=FakeStorage();source.backup(self.storage.db);source.close();self.addCleanup(self.storage.db.close)
  db=self.storage.db
  created=set(re.findall(r'CREATE (?:TABLE|INDEX|TRIGGER) (\w+)',(ROOT/'backend/migrations/0101_practice_history_index_v2.sql').read_text()))
  names=[(r[0],r[1])for r in db.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")if r[1]in created]
  for kind,name in sorted(names,key=lambda r:{'trigger':0,'index':1,'table':2}[r[0]]):db.execute('DROP '+kind+'"'+name+'"')
  db.execute("DELETE FROM schema_migrations WHERE name='0101_practice_history_index_v2.sql'")
  self.database=StorageDatabase(self.storage);self.key='a'*40

 def baseline(self):
  for _ in range(2000):
   if bounded.begin(self.database,self.key)['complete']:return
  self.fail('baseline did not complete')
 def compare(self,scope='v3'):
  for _ in range(2000):
   report=bounded.compare(self.database,self.key,scope=scope)
   if report['complete']:self.assertEqual(report['status'],'passed');return report
  self.fail('audit did not complete')
 def migrate(self):
  script=(ROOT/'backend/migrations/0101_practice_history_index_v2.sql').read_text()
  def apply():
   db=Connection(self.database);execute_sql(db,script);db.execute("INSERT INTO schema_migrations(name)VALUES('0101_practice_history_index_v2.sql')")
  self.database.transaction(apply)

 def test_release_cannot_open_before_backfill_parity_and_second_audit(self):
  self.baseline();self.migrate();self.compare()
  with self.assertRaises(api.APIError):bounded.finalize(self.database,self.key)
  with self.assertRaises(api.APIError):history_release.activate(self.database,self.key)
  for _ in range(100):
   progress=history_release.prepare(self.database,self.key)
   if progress['complete']:break
  else:self.fail('history preparation did not finish')
  self.assertGreaterEqual(progress['pages'],3)
  with self.assertRaises(api.APIError):history_release.activate(self.database,self.key)
  report=self.compare('history-v2');self.assertIn('practice_history_scores_v1',report['derivedCachesRebuildable'])
  self.assertTrue(history_release.activate(self.database,self.key)['enabled'])
  self.assertEqual(bounded.finalize(self.database,self.key)['status'],'passed')
  self.assertTrue(release_audit.is_open(self.database,self.key))

 def test_source_mutation_invalidates_parity_and_cannot_activate_a_stale_seal(self):
  self.baseline();self.migrate();self.compare()
  for _ in range(100):
   if history_release.prepare(self.database,self.key)['complete']:break
  else:self.fail('history preparation did not finish')
  self.compare('history-v2')
  self.storage.db.execute('UPDATE exam_attempts SET earned_points=2 WHERE status=\'submitted\'')
  with self.assertRaises(api.APIError):history_release.activate(self.database,self.key)
  self.assertFalse(release_audit.is_open(self.database,self.key))

if __name__=='__main__':unittest.main()
