import json,unittest
from unittest.mock import patch
from backend import platform_api as api
import test_practice_cursor as fixture

class BulkSubmissionTests(unittest.TestCase):
 setUp=fixture.PracticePersistenceTests.setUp
 def seed_answers(self):
  with api.connect(self.path,True)as db:
   attempt=dict(db.execute('SELECT a.*,e.response_mode FROM exam_attempts a JOIN exams e ON e.id=a.exam_id WHERE a.exam_id=?',(self.exam['id'],)).fetchone())
   items=db.execute('SELECT i.position,i.question_version_id,v.grading_rule_json FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE i.exam_id=? ORDER BY i.position',(self.exam['id'],)).fetchall()
   for item in items:
    rule=json.loads(item['grading_rule_json'])
    if item['position']<3:db.execute('INSERT INTO exam_draft_answers VALUES(?,?,?,?,?)',(attempt['id'],attempt['exam_id'],item['position'],str(rule['answer']),api.stamp()))
   return attempt
 def test_unweighted_scores_blank_answers_and_clock(self):
  self.seed_answers();result=self.client.call('exams/'+self.exam['id']+'/submit',{})['exam']
  self.assertEqual(result['correct'],2);self.assertEqual(result['score'],6.7);self.assertEqual(result['runState'],'submitted')
  with api.connect(self.path)as db:
   rows=db.execute('SELECT position,awarded_points,response_json FROM exam_answers WHERE exam_id=? ORDER BY position',(self.exam['id'],)).fetchall()
   self.assertEqual([r[1]for r in rows],[1,1,0]);self.assertEqual(json.loads(rows[2][2]),{'answer':''})
 def test_weighted_points_and_replay(self):
  attempt=self.seed_answers()
  with patch('backend.practice_ai.wallet_eligible',return_value=True),patch('backend.practice_ai.main_enqueue')as enqueue,patch('backend.practice_assessment.points',side_effect=[2,3,5]):
   with api.connect(self.path,True)as db:api.submit(db,api.owned_attempt(db,{'student_id':attempt['student_id']},attempt['exam_id']))
   with api.connect(self.path,True)as db:api.submit(db,api.owned_attempt(db,{'student_id':attempt['student_id']},attempt['exam_id']))
   self.assertEqual(enqueue.call_count,1)
  with api.connect(self.path)as db:
   final=db.execute('SELECT earned_points,total_points,status FROM exam_attempts WHERE id=?',(attempt['id'],)).fetchone()
   self.assertEqual(tuple(final),(5,10,'submitted'))
   self.assertEqual(db.execute('SELECT count(*)FROM exam_answers WHERE attempt_id=?',(attempt['id'],)).fetchone()[0],3)
 def test_pin_queries_constant_per_exam(self):
  attempt=self.seed_answers();queries=[]
  with api.connect(self.path,True)as db:
   db.set_trace_callback(queries.append);api.submit(db,api.owned_attempt(db,{'student_id':attempt['student_id']},attempt['exam_id']));db.set_trace_callback(None)
  self.assertLessEqual(len([q for q in queries if q.startswith('SELECT position,response_mode FROM practice_exam_items')]),1)
  self.assertFalse(any('table_list'in q.lower()for q in queries))
  self.assertEqual(len([q for q in queries if q=='PRAGMA schema_version']),1)
  structural=[q for q in queries if'sqlite_master'in q]
  self.assertLessEqual(len(structural),1)
  self.assertTrue(all(q=="SELECT name,type FROM sqlite_master WHERE type IN('table','view')"for q in structural))
  self.assertFalse(any('practice_exam_items WHERE exam_id='in q and'AND position='in q for q in queries))
