"""F01 through the real request replay adapter, using SQLite fake storage."""
import sqlite3,unittest
from sqlite_storage import StorageDatabase,REQUEST_SCOPE
from test_storage import FakeStorage
from backend.learning_journey import evidence

class JourneyDirtyAdapterTests(unittest.TestCase):
 def setUp(self):
  self.storage=FakeStorage();self.addCleanup(self.storage.db.close)
  self.database=StorageDatabase(self.storage);self.database.initialize()
  def seed():
   with self.database.connect(True)as db:
    db.execute("INSERT INTO students(id,student_code,full_name,grade_level)VALUES(1,'F01-ADAPTER','Synthetic',5)")
    for k in ('qa-a','qa-b'):db.execute("INSERT INTO learning_skills(id,title,grade,updated_at)VALUES(?,?,5,'2026-12-19')",(k,k))
    db.execute('DELETE FROM student_journey_dirty')
  self.database.run(seed)
 def proof(self,score):
  with self.database.connect(True)as db:
   for i in range(50):evidence(db,1,'context:'+str(i),'manual:qa',score,1,True,'none','','2026-12-19','/',skills=['qa-a','qa-b'])
 def test_changed_upserts_replay_and_reinitialize_without_extra_writes(self):
  self.database.run(lambda:self.proof(1));self.database.run(lambda:self.proof(0))
  raw=self.storage.db
  self.assertEqual(raw.execute('SELECT count(*),sum(earned)FROM learning_evidence').fetchone(),(100,0))
  self.assertEqual(set(raw.execute('SELECT *FROM student_journey_dirty')),{(1,'skill','qa-a'),(1,'skill','qa-b')})
  before=raw.total_changes;self.database.run(lambda:self.proof(0));self.database.initialize()
  self.assertEqual(raw.total_changes,before);self.assertIsNone(REQUEST_SCOPE.get())
 def test_failure_after_changed_upsert_rolls_back_entire_request(self):
  self.database.run(lambda:self.proof(1));raw=self.storage.db
  before=list(raw.execute('SELECT *FROM learning_evidence ORDER BY source_key,skill_id'))
  def failed():self.proof(0);raise RuntimeError('synthetic failure')
  with self.assertRaises(RuntimeError):self.database.run(failed)
  self.assertEqual(list(raw.execute('SELECT *FROM learning_evidence ORDER BY source_key,skill_id')),before)
  self.assertIsNone(REQUEST_SCOPE.get())
