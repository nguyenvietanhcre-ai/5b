import json,secrets,unittest
from datetime import timedelta
from backend import platform_api as api,practice_ai
from backend.exam_summary_batch import SummaryBatch
import test_practice_unlocks_v2 as fixtures

class SummaryBatchTests(unittest.TestCase):
 def setUp(self):fixtures.PracticeUnlockTests.setUp(self)
 def create_history(self,db,count=30):
  sid=self.session['student_id'];year=db.execute('SELECT id FROM academic_years LIMIT 1').fetchone()[0]
  versions=[r[0]for r in db.execute("SELECT v.id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE q.grade_id=5 AND v.status='published' LIMIT 2")]
  for n in range(count):
   eid=db.execute("INSERT INTO exams(exam_code,title,grade_level,duration_minutes,status,academic_year_id,owner_student_id,mode,created_at,response_mode)VALUES(?,?,5,20,'published',?,?,'practice',?,'typed')",('BATCH-'+secrets.token_hex(8),'Bài đã nộp',year,sid,api.stamp())).lastrowid
   for position,vid in enumerate(versions,1):db.execute('INSERT INTO exam_items VALUES(?,?,?,?,?)',(eid,position,vid,1,'[]'))
   db.execute("INSERT INTO exam_attempts(exam_id,student_id,started_at,due_at,status,total_points,earned_points,submitted_at)VALUES(?,?,?,?,'submitted',2,?,?)",(eid,sid,api.stamp(),api.stamp(api.now()+timedelta(minutes=20)),n%3,api.stamp()))
  return db.execute('SELECT a.*,e.title,e.exam_code,e.grade_level,e.response_mode FROM exam_attempts a JOIN exams e ON e.id=a.exam_id WHERE a.student_id=?ORDER BY a.id',(sid,)).fetchall(),versions
 def test_full_legacy_payload_parity_including_zero_score_and_ai_override(self):
  with api.connect(self.path,True)as db:
   attempts,_=self.create_history(db)
   expected=[api.exam_view(db,a,summary=True)for a in attempts]
   batch=SummaryBatch(db,attempts,{})
   self.assertEqual([batch.view(a)for a in attempts],expected)
   override={str(attempts[0]['exam_id']):{'score':None,'aiStatus':{'state':'grading','label':'Đang chấm'}}}
   batch=SummaryBatch(db,attempts,override);self.assertIsNone(batch.view(attempts[0])['score']);self.assertEqual(batch.view(attempts[0])['aiStatus'],override[str(attempts[0]['exam_id'])]['aiStatus'])
 def test_shared_withdrawn_draft_and_withdrawn_root_keep_old_retake_rules(self):
  with api.connect(self.path,True)as db:
   attempts,versions=self.create_history(db,5)
   db.execute('UPDATE exams SET owner_student_id=NULL WHERE id=?',(attempts[0]['exam_id'],))
   db.execute("UPDATE exams SET status='hidden'WHERE id=?",(attempts[1]['exam_id'],))
   db.execute('INSERT INTO study_retakes VALUES(?,?,?,?,?)',(attempts[2]['exam_id'],attempts[1]['exam_id'],attempts[1]['exam_id'],self.session['student_id'],api.stamp()))
   from backend.mcq_import import TABLES
   for statement in TABLES:db.execute(statement)
   db.execute('INSERT INTO mcq_versions VALUES(?,?,?,?,?,?,?,?,?)',(versions[0],'qa-draft',1,'qa','qa',1,'qa','qa','{"servingStatus":"qa-trial"}'))
   for status in ['published','draft','retired']:
    with self.subTest(status=status):
     db.execute('UPDATE question_versions SET status=?WHERE id=?',(status,versions[0]))
     expected=[api.exam_view(db,a,summary=True)for a in attempts];batch=SummaryBatch(db,attempts,{})
     self.assertEqual([batch.view(a)for a in attempts],expected)
 def test_statement_count_is_bounded_by_batches_not_history_length(self):
  with api.connect(self.path,True)as db:
   attempts,_=self.create_history(db,100);sql=[];db.raw_connection.set_trace_callback(sql.append)
   batch=SummaryBatch(db,attempts,{})
   self.assertEqual(len([batch.view(a)for a in attempts]),100)
   self.assertLessEqual(len(sql),8);self.assertFalse(any('OFFSET'in q.upper()for q in sql))
 def test_empty_batch_does_not_query_source(self):
  with api.connect(self.path,True)as db:
   sql=[];db.raw_connection.set_trace_callback(sql.append);self.assertEqual(SummaryBatch(db,[],{}).lineage,{});self.assertEqual(sql,[])
