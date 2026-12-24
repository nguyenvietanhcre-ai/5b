"""Regression coverage for F01; fixtures contain no real accounts or submissions."""
import collections,json,sqlite3,tempfile,unittest
from pathlib import Path
from backend.database import initialize,execute_sql
from backend.learning_journey import evidence

MIGRATION='0099_journey_dirty_conflict_safe.sql'

class JourneyDirtyConflictTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  root=Path('/qa/test-databases') if Path('/qa').exists() else Path(__file__).resolve().parents[2]/'test-databases'
  root.mkdir(exist_ok=True);cls.tmp=tempfile.TemporaryDirectory(dir=root)
  cls.base=Path(cls.tmp.name)/'base.sqlite3';initialize(cls.base)
  cls.migration=Path(__file__).resolve().parents[1]/'backend/migrations'/MIGRATION
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def setUp(self):
  self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
  src=sqlite3.connect(self.base);src.backup(self.db);src.close();self.db.execute('PRAGMA foreign_keys=ON')
  for sid in (1,2):self.db.execute("INSERT INTO students(id,student_code,full_name,grade_level) VALUES(?,?,?,5)",(sid,'F01-'+str(sid),'Synthetic '+str(sid)))
  for skill in ('qa-a','qa-b'):self.db.execute("INSERT INTO learning_skills(id,title,grade,updated_at) VALUES(?,?,5,'2026-12-19')",(skill,skill))
  self.db.execute('DELETE FROM student_journey_dirty');self.db.commit()
 def queue(self):return set(self.db.execute('SELECT * FROM student_journey_dirty'))
 def proof(self,source='context:0',earned=1,skills=('qa-a','qa-b'),attempt='manual:qa'):
  evidence(self.db,1,source,attempt,earned,1,True,'none','','2026-12-19','/',skills=skills)
 def test_changed_upsert_multiskill_many_questions_pending_or_empty(self):
  for n in (1,2,10,50,200,1000):
   for pending in (False,True):
    with self.subTest(n=n,pending=pending):
     self.db.execute('DELETE FROM learning_evidence');self.db.execute('DELETE FROM student_journey_dirty')
     for i in range(n):self.proof('context:'+str(i))
     if not pending:self.db.execute('DELETE FROM student_journey_dirty')
     for i in range(n):self.proof('context:'+str(i),0)
     self.assertEqual(self.db.execute('SELECT count(*),sum(earned) FROM learning_evidence').fetchone(),(2*n,0))
     self.assertEqual(self.queue(),{(1,'skill','qa-a'),(1,'skill','qa-b')})
 def test_unchanged_upsert_does_not_write_or_enqueue(self):
  self.proof();self.db.execute('DELETE FROM student_journey_dirty');before=self.db.total_changes
  self.proof();self.assertEqual(self.db.total_changes,before);self.assertFalse(self.queue())
 def test_update_old_new_owner_skill_and_delete_preserve_exact_queue(self):
  self.proof(skills=['qa-a']);self.db.execute('DELETE FROM student_journey_dirty')
  self.db.execute("UPDATE learning_evidence SET student_id=2,skill_id='qa-b' WHERE student_id=1")
  self.assertEqual(self.queue(),{(1,'skill','qa-a'),(2,'skill','qa-b')})
  self.db.execute("UPDATE learning_evidence SET source_key='context:moved',earned=0")
  self.db.execute('DELETE FROM learning_evidence');self.assertEqual(self.queue(),{(1,'skill','qa-a'),(2,'skill','qa-b')})
 def test_outer_conflict_policies_do_not_replace_or_duplicate_queue(self):
  self.proof();original=self.queue()
  for policy in ('','OR ABORT','OR FAIL','OR IGNORE','OR REPLACE','OR ROLLBACK'):
   with self.subTest(policy=policy):
    self.db.execute('UPDATE '+policy+' learning_evidence SET earned=1-earned')
    self.assertEqual(self.queue(),original)
 def test_transaction_and_nested_savepoint_rollback_preserve_source_and_queue(self):
  self.proof();self.db.commit();before=list(self.db.execute('SELECT * FROM learning_evidence'));queue=self.queue()
  self.db.execute('BEGIN');self.proof(earned=0);self.db.execute('SAVEPOINT nested')
  self.proof('context:second',0);self.db.execute('ROLLBACK TO nested');self.db.execute('RELEASE nested');self.db.rollback()
  self.assertEqual(list(self.db.execute('SELECT * FROM learning_evidence')),before);self.assertEqual(self.queue(),queue)
 def test_assistance_upsert_owner_change_and_invalid_provider(self):
  columns=[r[1] for r in self.db.execute('PRAGMA table_info(learning_assistance)')]
  # Exercise the actual trigger bodies through the table's real constraints.
  self.assertIn('attempt_key',columns)
  self.db.execute("INSERT INTO learning_assistance(student_id,attempt_key,source_key,kind,created_at)VALUES(1,'main:7','qa','visual','2026-12-19')")
  self.db.execute("UPDATE OR ABORT learning_assistance SET kind='visual'")
  self.db.execute("UPDATE learning_assistance SET student_id=2,attempt_key='school:8'")
  self.assertEqual(self.queue(),{(1,'main','7'),(2,'school','8')})
  self.db.execute("UPDATE learning_assistance SET attempt_key='unsupported:9'")
  self.assertEqual(self.queue(),{(1,'main','7'),(2,'school','8')})
 def test_policy_fanout_upsert_and_grade_scope(self):
  for sid in (1,2):self.db.execute('INSERT INTO student_journey_state VALUES(?,1,NULL,?)',(sid,json.dumps({'_projectionGrade':5})))
  self.db.execute("INSERT INTO learning_skills(id,title,grade,updated_at)VALUES('qa-a','Changed',5,'2026-12-19')ON CONFLICT(id)DO UPDATE SET title=excluded.title")
  self.db.execute("INSERT INTO learning_skills(id,title,grade,updated_at)VALUES('qa-a','Again',5,'2026-12-19')ON CONFLICT(id)DO UPDATE SET title=excluded.title")
  self.assertEqual(self.queue(),{(1,'skill','policy'),(2,'skill','policy')})
 def test_constraint_failures_are_not_swallowed(self):
  self.proof();self.db.commit();before=self.queue()
  with self.assertRaises(sqlite3.IntegrityError):self.db.execute("UPDATE learning_evidence SET student_id=999")
  self.assertEqual(self.queue(),before)
 def test_migration_recreation_is_atomic_and_preserves_every_row(self):
  self.proof();self.db.commit()
  rows=lambda:{r[0]:collections.Counter(map(repr,self.db.execute('SELECT * FROM "'+r[0]+'"'))) for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
  schema=lambda:list(self.db.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' ORDER BY name"))
  before=rows();triggers=schema();self.db.execute('BEGIN')
  execute_sql(self.db,self.migration.read_text());self.db.rollback()
  self.assertEqual(schema(),triggers);self.assertEqual(rows(),before)
  self.db.execute('BEGIN');execute_sql(self.db,self.migration.read_text());self.db.commit()
  self.assertEqual(rows(),before);self.assertEqual(schema(),triggers)
  self.assertEqual(self.db.execute('PRAGMA integrity_check').fetchone()[0],'ok');self.assertFalse(list(self.db.execute('PRAGMA foreign_key_check')))
 def test_every_queue_trigger_is_guarded_and_queue_shape_is_unchanged(self):
  # Match the write target, not AFTER INSERT ON student_journey_dirty: F04
  # observes that queue and writes its separate scheduler row.
  import re
  triggers=[(name,sql)for name,sql in self.db.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger'")if re.search(r'\bINSERT\s+(?:OR\s+\w+\s+)?INTO\s+student_journey_dirty\b',sql,re.I)]
  self.assertEqual(len(triggers),54)
  for name,sql in triggers:
   with self.subTest(trigger=name):self.assertNotIn('INSERT OR IGNORE',sql);self.assertIn('WHERE NOT EXISTS',sql);self.assertIn('SELECT DISTINCT',sql)
  self.assertEqual([r[1] for r in self.db.execute('PRAGMA table_info(student_journey_dirty)')],['student_id','provider','attempt_id'])

if __name__=='__main__':unittest.main()
