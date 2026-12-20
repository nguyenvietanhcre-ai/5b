"""Golden F05 main/school/AI providers with existing synthetic API fixtures."""
import json,secrets,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from backend import platform_api as api,journey_projection as model,journey_source_work as source,practice_ai as ai
import test_journey_projection_v3 as common
import test_practice_cursor as main_fixture
import test_legacy_school_history as school_fixture

def activate(case):
 case.db=sqlite3.connect(case.path);case.db.row_factory=sqlite3.Row;case.db.execute('PRAGMA foreign_keys=ON');case.addCleanup(case.db.close)
 while not source.backfill(case.db):pass
 case.db.execute('UPDATE journey_control_v3 SET enabled=1');case.db.commit()

class JourneyMainProviderTests(unittest.TestCase):
 drain=common.JourneyProjectionTests.drain
 golden=common.JourneyProjectionTests.golden
 equal_golden=common.JourneyProjectionTests.equal_golden
 def setUp(self):
  root=Path(__file__).resolve().parents[1]/'work/f05-test-databases';root.mkdir(parents=True,exist_ok=True)
  with patch.object(tempfile,'tempdir',str(root)):main_fixture.PracticePersistenceTests.setUp(self)
  self.sid=self.session['student_id'];activate(self)
 def submit(self):
  self.client.call('exams/'+str(self.exam['id'])+'/submit',{})
 def test_main_draft_submit_answers_and_retained_ledger(self):
  self.submit()
  before=[tuple(r)for r in self.db.execute('SELECT *FROM exam_attempts')]
  value=self.equal_golden(self.sid);self.assertTrue(value['history']);self.assertEqual(before,[tuple(r)for r in self.db.execute('SELECT *FROM exam_attempts')])
 def test_main_revision_correction_and_answer_retraction(self):
  self.submit();self.equal_golden(self.sid)
  row=self.db.execute('SELECT id FROM exam_attempts WHERE exam_id=?',(self.exam['id'],)).fetchone()
  self.db.execute('UPDATE exam_attempts SET earned_points=total_points WHERE id=?',(row[0],));self.db.commit();self.assertIsNone(model.read(self.db,self.sid,5));self.equal_golden(self.sid)
  self.db.execute('DELETE FROM exam_answers WHERE attempt_id=?',(row[0],));self.db.commit();self.equal_golden(self.sid)
 def test_main_question_policy_updates_require_complete_rebuild(self):
  self.submit();self.equal_golden(self.sid)
  q=self.db.execute('SELECT question_version_id FROM exam_items WHERE exam_id=?LIMIT 1',(self.exam['id'],)).fetchone()[0]
  self.db.execute('INSERT INTO learning_question_tags VALUES(?,?,?,?,?,NULL,?)',('version:'+str(q),'f05-main-canonical','[]','','',api.stamp()));self.db.commit();self.assertIsNone(model.read(self.db,self.sid,5));self.equal_golden(self.sid)
 def test_draft_exposure_change_reuses_complete_fragments_when_no_event_is_affected(self):
  self.equal_golden(self.sid);generation=self.db.execute('SELECT published_generation FROM journey_build_v3 WHERE student_id=?',(self.sid,)).fetchone()[0]
  self.db.execute("UPDATE exam_attempts SET started_at='2026-01-01T00:00:00Z'WHERE exam_id=?",(self.exam['id'],));self.db.commit();self.equal_golden(self.sid)
  self.assertEqual(self.db.execute('SELECT published_generation FROM journey_build_v3 WHERE student_id=?',(self.sid,)).fetchone()[0],generation)

class JourneySchoolProviderTests(unittest.TestCase):
 setUpClass=classmethod(school_fixture.LegacySchoolHistoryTests.setUpClass.__func__)
 tearDownClass=classmethod(school_fixture.LegacySchoolHistoryTests.tearDownClass.__func__)
 student=school_fixture.LegacySchoolHistoryTests.student
 legacy=school_fixture.LegacySchoolHistoryTests.legacy
 drain=common.JourneyProjectionTests.drain
 golden=common.JourneyProjectionTests.golden
 equal_golden=common.JourneyProjectionTests.equal_golden
 def setUp(self):
  self.client,self.sid,self.identity,self.paper=self.legacy();activate(self)
 def test_legacy_school_snapshot_answers_and_cached_ai_are_preserved(self):
  before=tuple(self.db.execute('SELECT snapshot,answers,submitted_at FROM school_exam_attempts WHERE id=?',(self.identity,)).fetchone())
  jobs=[tuple(r)for r in self.db.execute('SELECT *FROM practice_ai_jobs')]
  with patch.object(ai,'paid',side_effect=AssertionError('projection may not call paid AI')):self.equal_golden(self.sid)
  self.assertEqual(before,tuple(self.db.execute('SELECT snapshot,answers,submitted_at FROM school_exam_attempts WHERE id=?',(self.identity,)).fetchone()));self.assertEqual(jobs,[tuple(r)for r in self.db.execute('SELECT *FROM practice_ai_jobs')])
 def test_school_same_timestamp_firstness_and_history_order(self):
  self.db.execute('UPDATE journey_control_v3 SET capture_enabled=0')
  for identity in('f'*32,'1'*32):self.db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at,submitted_at)SELECT ?,student_id,?,paper_id,snapshot,answers,created_at,due_at,submitted_at FROM school_exam_attempts WHERE id=?',(identity,identity,self.identity))
  self.db.execute('UPDATE journey_control_v3 SET capture_enabled=1');source.enqueue(self.db,self.sid,'rebuild','ties');self.db.commit();self.equal_golden(self.sid)
 def test_school_withdrawal_and_pending_retake_do_not_rewrite_old_submission(self):
  self.equal_golden(self.sid);before=tuple(self.db.execute('SELECT snapshot,answers,submitted_at FROM school_exam_attempts WHERE id=?',(self.identity,)).fetchone())
  self.client.call('school-exams/attempts/'+self.identity+'/retake',{'requestKey':secrets.token_hex(12)});self.equal_golden(self.sid)
  self.assertEqual(before,tuple(self.db.execute('SELECT snapshot,answers,submitted_at FROM school_exam_attempts WHERE id=?',(self.identity,)).fetchone()))

if __name__=='__main__':unittest.main()
