"""F03 release stays closed until source parity and two independent audits pass."""
import json,unittest
from pathlib import Path
from test_storage import FakeStorage
from sqlite_storage import StorageDatabase,Connection
from backend.database import execute_sql
from backend.platform_api import APIError
import bounded_release_audit as bounded,game_results_release as release,release_audit

ROOT=Path(__file__).resolve().parents[1]
class GameResultsReleaseTests(unittest.TestCase):
 def setUp(self):
  self.storage=FakeStorage();self.addCleanup(self.storage.db.close);self.database=StorageDatabase(self.storage);self.key='e'*40
  self.storage.db.executescript('CREATE TABLE schema_migrations(name TEXT PRIMARY KEY);CREATE TABLE students(id INTEGER PRIMARY KEY);CREATE TABLE wallet(id INTEGER PRIMARY KEY,balance INTEGER);INSERT INTO wallet VALUES(1,70);'+(ROOT/'backend/migrations/0021_group_games.sql').read_text())
  for n in range(13):
   self.storage.db.execute('INSERT INTO group_game_rooms VALUES(?,?,?,?,?,?,?)',(str(n),str(n),'capture_flag',5,'finished',json.dumps({'players':[{'studentId':1},{'studentId':-1}],'winnerId':1}),1))
 def baseline(self):
  for _ in range(100):
   if bounded.begin(self.database,self.key,max_rows=4)['complete']:return
  self.fail('baseline incomplete')
 def compare(self,scope='v3'):
  for _ in range(100):
   value=bounded.compare(self.database,self.key,scope=scope,max_rows=4)
   if value['complete']:return value
  self.fail('audit incomplete')
 def migrate(self):
  def apply():
   db=Connection(self.database);execute_sql(db,(ROOT/'backend/migrations/0102_group_game_results_v1.sql').read_text());db.execute("INSERT INTO schema_migrations VALUES('0102_group_game_results_v1.sql')")
  self.database.transaction(apply)
 def prepare(self):
  stages=[]
  for _ in range(100):
   value=release.prepare(self.database,self.key);stages.append(value['stage'])
   if value['complete']:return value,stages
  self.fail('preparation incomplete')
 def ready(self):
  self.baseline();self.migrate();self.assertEqual(self.compare()['status'],'passed');self.prepare()
 def test_two_audits_and_bounded_parity_required_before_activation_and_open(self):
  self.baseline();self.migrate()
  with self.assertRaises(APIError):release.prepare(self.database,self.key)
  self.assertEqual(self.compare()['status'],'passed')
  with self.assertRaises(APIError):bounded.finalize(self.database,self.key)
  result,stages=self.prepare();self.assertEqual(result['rooms'],13);self.assertEqual(result['facts'],26);self.assertIn('backfill',stages)
  with self.assertRaises(APIError):release.activate(self.database,self.key)
  self.assertEqual(self.compare('games-v1')['status'],'passed');self.assertTrue(release.activate(self.database,self.key)['enabled'])
  self.assertEqual(bounded.finalize(self.database,self.key)['status'],'passed');self.assertTrue(release_audit.is_open(self.database,self.key))
 def test_revision_change_blocks_stale_parity_and_restart_rechecks_every_room(self):
  self.ready()
  self.storage.db.execute("UPDATE group_game_rooms SET payload_json=?WHERE id='0'",(json.dumps({'players':[{'studentId':1}],'winnerId':None}),))
  with self.assertRaises(APIError):release.activate(self.database,self.key)
  self.database=StorageDatabase(self.storage);result,_=self.prepare();self.assertEqual(result['facts'],25)
  self.assertEqual(self.compare('games-v1')['status'],'failed')
  with self.assertRaises(APIError):release.activate(self.database,self.key)
 def test_changed_sources_cannot_reuse_a_cached_second_audit(self):
  self.ready();self.compare('games-v1')
  self.storage.db.execute("UPDATE group_game_rooms SET payload_json=?WHERE id='0'",(json.dumps({'players':[{'studentId':1}],'winnerId':None}),))
  with self.assertRaises(APIError):release.activate(self.database,self.key)
  with self.assertRaises(APIError):self.prepare()
 def test_corrupt_derived_fact_fails_independent_parity(self):
  self.baseline();self.migrate();self.compare()
  self.storage.db.execute('UPDATE group_game_result_work_v1 SET ready=1')
  with self.assertRaises(APIError):self.prepare()
  self.assertFalse(release_audit.is_open(self.database,self.key))
 def test_disabled_capture_or_changed_balance_prevents_activation(self):
  self.ready();self.storage.db.execute('UPDATE wallet SET balance=71')
  self.assertEqual(self.compare('games-v1')['status'],'failed')
  with self.assertRaises(APIError):release.activate(self.database,self.key)
  self.storage.db.execute('UPDATE group_game_result_work_v1 SET capture_enabled=0')
  with self.assertRaises(APIError):release.activate(self.database,self.key)
  with self.assertRaises(ValueError):release.prepare(self.database,self.key)

if __name__=='__main__':unittest.main()
