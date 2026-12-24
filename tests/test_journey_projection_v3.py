"""F05 atomic publication, revision capture and bounded recovery, fake data only."""
import json,sqlite3,unittest
from datetime import timedelta
from unittest.mock import patch
from backend import platform_api as api,student_skill_summary as old
from backend import journey_projection as model,journey_source_work as source
import test_student_skill_summary as fixtures

class JourneyProjectionTests(unittest.TestCase):
 setUpClass=classmethod(fixtures.StudentSkillSummaryTests.setUpClass.__func__)
 tearDownClass=classmethod(fixtures.StudentSkillSummaryTests.tearDownClass.__func__)
 event=fixtures.StudentSkillSummaryTests.event
 proof=fixtures.StudentSkillSummaryTests.proof
 def setUp(self):
  fixtures.StudentSkillSummaryTests.setUp(self)
  self.db=sqlite3.connect(self.path);self.db.row_factory=sqlite3.Row;self.db.execute('PRAGMA foreign_keys=ON');self.addCleanup(self.db.close)
  self.db.execute('UPDATE journey_control_v3 SET capture_enabled=1')
  while not source.backfill(self.db):pass
  self.db.execute('UPDATE journey_control_v3 SET enabled=1');self.db.commit()
 def drain(self,sid=1,limit=4000):
  for i in range(limit):
   result=model.tick(self.db);self.db.commit()
   self.assertLessEqual(result.get('references',0),10);self.assertLessEqual(result.get('questions',0),200)
   self.assertLessEqual((result.get('aggregation')or{}).get('units',0),200)
   if result.get('failed'):self.fail('consumer backed off in valid fixture: '+str(result))
   if result.get('idle'):break
  else:self.fail('did not converge')
  return model.read(self.db,sid,source.grade(self.db,sid))
 def golden(self,sid=1):
  self.db.commit();oracle=sqlite3.connect(':memory:');oracle.row_factory=sqlite3.Row;self.db.backup(oracle)
  try:
   oracle.execute('UPDATE journey_control_v3 SET enabled=0')
   old.refresh(oracle,sid,source.grade(oracle,sid),finalize_due=False)
   value=old._render(oracle,sid,source.grade(oracle,sid),oracle.execute('SELECT *FROM student_journey_state WHERE student_id=?',(sid,)).fetchone());value.pop('revision');return value
  finally:oracle.close()
 def equal_golden(self,sid=1):
  expected=self.golden(sid);value=self.drain(sid);self.assertIsNotNone(value);actual=dict(value);actual.pop('revision');actual.pop('updating',None);self.assertEqual(actual,expected);return value
 def test_cold_read_never_projects_or_returns_empty_success(self):
  before=self.db.total_changes
  with self.assertRaises(api.APIError)as failure:old.read(self.handler,self.db,1,5)
  self.assertEqual(failure.exception.status,503);self.assertEqual(failure.exception.code,'learning_journey_building');self.assertEqual(before,self.db.total_changes)
  self.equal_golden()
 def test_same_key_source_revision_and_transaction_rollback(self):
  self.proof();r=self.db.execute("SELECT revision FROM journey_work_v3 WHERE provider='evidence'").fetchone()[0]
  self.proof(earned=1);self.assertGreater(self.db.execute("SELECT revision FROM journey_work_v3 WHERE provider='evidence'").fetchone()[0],r)
  self.db.commit();r=self.db.execute('SELECT clock FROM journey_control_v3').fetchone()[0]
  self.db.execute('BEGIN');self.db.execute('UPDATE learning_evidence SET earned=0');self.db.rollback()
  self.assertEqual(self.db.execute('SELECT clock FROM journey_control_v3').fetchone()[0],r);self.equal_golden()
 def test_hard_withdrawal_invalidates_prior_published_and_content_seal(self):
  self.proof();before=self.equal_golden();self.assertTrue(model.valid_result(self.db,before))
  self.proof(earned=1);self.assertIsNone(model.read(self.db,1,5));self.assertFalse(model.valid_result(self.db,before));self.assertFalse(self.equal_golden()['tasks'])
 def test_task_patch_replay_conflict_and_foreign_owner(self):
  self.proof();value=self.equal_golden();task=value['tasks'][0]['id'];body={'taskId':task,'state':'done','revision':value['revision'],'patch':True}
  first=model.update_task(self.db,1,5,body);writes=self.db.total_changes;self.assertEqual(model.update_task(self.db,1,5,body),first);self.assertEqual(self.db.total_changes,writes)
  with self.assertRaises(api.APIError)as conflict:model.update_task(self.db,1,5,{**body,'state':'todo'})
  self.assertEqual(conflict.exception.status,409)
  with self.assertRaises(api.APIError):model.update_task(self.db,2,5,body)
 def test_policy_grade_and_academic_seal(self):
  self.proof();before=self.equal_golden()
  self.db.execute("UPDATE learning_skills SET title='Changed'WHERE id='qa-a'");self.assertFalse(model.valid_result(self.db,before));self.assertIsNone(model.read(self.db,1,5));self.equal_golden()
  self.db.execute('UPDATE students SET grade_level=4 WHERE id=1');self.db.commit();self.assertIsNone(model.read(self.db,1,4));current=self.equal_golden();self.assertEqual(current['grade'],4)
 def test_crash_rolls_back_stage_and_ack_restart_is_durable(self):
  identity=self.event(api.stamp(api.now()-timedelta(minutes=1)))
  for _ in range(100):
   before=[tuple(r)for r in self.db.execute('SELECT *FROM journey_work_v3')]
   try:model.tick(self.db,fail=True,student_id=1);self.db.commit()
   except RuntimeError:break
  else:self.fail('fault injection did not reach projection')
  self.assertEqual([tuple(r)for r in self.db.execute('SELECT *FROM journey_work_v3')],before)
  self.assertIsNone(model.read(self.db,1,5));self.equal_golden()
 def test_publication_time_edge_is_indexed_and_catches_many_equal_dates(self):
  now=api.now()
  for _ in range(15):self.event(api.stamp(now+timedelta(minutes=2)))
  before=self.equal_golden();self.assertTrue(all(h['score']is None for h in before['history']))
  with patch.object(api,'now',return_value=now+timedelta(minutes=3)):
   self.assertIsNone(model.read(self.db,1,5));after=self.equal_golden();self.assertTrue(all(h['score']is not None for h in after['history']))
  plan=self.db.execute('EXPLAIN QUERY PLAN SELECT MIN(published_at)FROM learning_event_attempts WHERE student_id=1 AND earned IS NOT NULL AND published_at>?',(api.stamp(),)).fetchall();self.assertTrue(any('SEARCH'in r[3]and'student_id=? AND published_at>?'in r[3]for r in plan))
 def test_original_derived_rows_unchanged_and_legacy_dirty_shape_preserved(self):
  self.proof();self.db.commit();tables=('learning_evidence','student_journey_attempts','student_skill_summary','student_journey_state');before={t:[tuple(r)for r in self.db.execute('SELECT *FROM '+t)]for t in tables}
  self.equal_golden();self.assertEqual(before,{t:[tuple(r)for r in self.db.execute('SELECT *FROM '+t)]for t in tables});self.assertEqual(len(self.db.execute('PRAGMA table_info(student_journey_dirty)').fetchall()),3)
 def test_retained_1500_ties_and_canonical_oldest_match_baseline(self):
  self.db.execute('UPDATE journey_control_v3 SET capture_enabled=0')
  for i in range(1600):self.db.execute('INSERT INTO learning_evidence VALUES(?,?,?,?,?,1,1,?,?,?,?)',(1,'context:qa','manual:'+str(i),'qa-a',i%2,'none','','2026-01-01T00:00:00Z','/thi-thu/'))
  self.db.execute('UPDATE journey_control_v3 SET capture_enabled=1');source.enqueue(self.db,1,'rebuild','qa');self.db.commit();self.equal_golden()
 def test_poison_owner_backoff_does_not_starve_other_student(self):
  identity=self.event(api.stamp(api.now()-timedelta(minutes=1)))
  # A large imported source is invalidated, held without ACK and never silently
  # truncated. The valid student still publishes while the poison owner waits.
  self.drain();self.db.execute('UPDATE journey_control_v3 SET enabled=0')
  event=self.db.execute('SELECT event_id FROM learning_event_attempts WHERE id=?',(identity,)).fetchone()[0]
  # Immutable published sources stay immutable: exceed the explicit byte budget
  # with a legitimate draft event before publishing it, using normal constraints.
  spec={'questions':[],'padding':'x'*524289};stamp=api.stamp();key='f05-poison'
  self.db.execute("INSERT INTO learning_events(id,title,kind,grade,month,opens_at,closes_at,results_at,duration_minutes,snapshot_json,status,created_by,created_at)VALUES(?,'Poison','curriculum',5,'2026-12',?,?,?,10,?,'draft',1,?)",(key,stamp,stamp,stamp,api.packed(spec),stamp))
  self.db.execute('INSERT INTO learning_event_attempts(id,event_id,student_id,started_at,due_at,submitted_at,first_attempt,earned,maximum,grading_json,published_at)VALUES(?,?,1,?,?,?,1,0,1,?,?)',('f05-poison-attempt',key,stamp,stamp,stamp,'[]',stamp));self.db.execute('UPDATE journey_control_v3 SET enabled=1');source.enqueue(self.db,2,'rebuild','qa');self.db.commit()
  saw_failure=False
  for _ in range(400):
   result=model.tick(self.db);self.db.commit();saw_failure|=bool(result.get('failed'))
   if saw_failure and model.read(self.db,2,5):break
  self.assertTrue(saw_failure);self.assertIsNotNone(model.read(self.db,2,5));self.assertIsNone(model.read(self.db,1,5))
  pending=self.db.execute("SELECT revision,done_revision FROM journey_work_v3 WHERE student_id=1 AND provider='event'AND attempt_id='f05-poison-attempt'").fetchone();self.assertGreater(pending[0],pending[1])
 def test_source_changes_after_project_cannot_be_acknowledged_by_old_revision(self):
  identity=self.event(api.stamp(api.now()-timedelta(minutes=1)));changed=[]
  def mutate(db,reference):
   if reference['provider']=='event'and not changed:
    db.execute('UPDATE learning_event_attempts SET earned=1,grading_json=?WHERE id=?',(api.packed([{'score':1}]),identity));changed.append(True)
  for _ in range(200):
   result=model.tick(self.db,after_project=mutate);self.db.commit()
   if changed:break
  self.assertTrue(changed)
  row=self.db.execute("SELECT revision,done_revision FROM journey_work_v3 WHERE student_id=1 AND provider='event'AND attempt_id=?",(identity,)).fetchone();self.assertGreater(row[0],row[1]);self.equal_golden()
 def test_source_change_during_aggregation_discards_incomplete_generation(self):
  self.proof()
  for _ in range(200):
   result=model.tick(self.db);self.db.commit()
   if result.get('sid')==1 and result.get('aggregation'):break
  else:self.fail('aggregation was not reached')
  before=self.db.execute('SELECT generation FROM journey_build_v3 WHERE student_id=1').fetchone()[0]
  self.proof(earned=1);self.assertIsNone(model.read(self.db,1,5));self.equal_golden()
  self.assertGreater(self.db.execute('SELECT published_generation FROM journey_build_v3 WHERE student_id=1').fetchone()[0],before)
 def test_last_complete_soft_append_and_recheck(self):
  self.db.execute("INSERT INTO context_math_cores VALUES('qa',1,'{}','qa')")
  self.db.execute("INSERT INTO context_skins VALUES('qa-skin',1,'qa',1,'{}','qa')");self.db.commit()
  before=self.equal_golden()
  self.db.execute("INSERT INTO context_questions(id,student_id,core_id,core_revision,skin_id,skin_revision,a,b,created_at,submitted_at,submitted_answer,correct)VALUES('qa-context',1,'qa',1,'qa-skin',1,32,19,?,?,'13',1)",(api.stamp(),api.stamp()));self.db.commit()
  value=model.read(self.db,1,5);self.assertIsNotNone(value);self.assertTrue(value['updating']);self.assertEqual(value['history'],before['history']);self.assertTrue(model.valid_result(self.db,value));self.equal_golden()
 def test_evidence_owner_move_retracts_both_snapshots(self):
  self.proof();self.equal_golden();self.equal_golden(2)
  self.db.execute('UPDATE learning_evidence SET student_id=2 WHERE student_id=1');self.db.commit();self.assertIsNone(model.read(self.db,1,5));self.assertIsNone(model.read(self.db,2,5));self.assertFalse(self.equal_golden()['tasks']);self.assertTrue(self.equal_golden(2)['tasks'])
 def test_locked_preparation_does_not_finalize_overdue_attempt(self):
  now=api.now();identity=self.event(api.stamp(now+timedelta(minutes=2)),submitted=False)
  with patch.object(api,'now',return_value=now+timedelta(minutes=3)):
   for _ in range(300):
    result=model.tick(self.db,finalize_due=False);self.db.commit()
    if result.get('idle'):break
   self.assertIsNone(self.db.execute('SELECT submitted_at FROM learning_event_attempts WHERE id=?',(identity,)).fetchone()[0])
   self.drain();row=self.db.execute('SELECT submitted_at,due_at FROM learning_event_attempts WHERE id=?',(identity,)).fetchone();self.assertEqual(row[0],row[1])
 def test_bounded_compatibility_handback_preserves_task_and_source_and_owner(self):
  from backend import journey_compatibility as compatibility
  self.proof();value=self.equal_golden();task=value['tasks'][0]['id'];model.update_task(self.db,1,5,{'taskId':task,'state':'done','patch':True});self.db.commit();value=model.read(self.db,1,5)
  names=('students','accounts','learning_event_attempts','school_exam_attempts','practice_ai_jobs','learning_task_states');before={t:[tuple(r)for r in self.db.execute('SELECT *FROM '+t)]for t in names}
  self.db.execute('UPDATE journey_control_v3 SET processing_enabled=0,capture_enabled=0');self.db.commit();release='c'*40
  compatibility.tick(self.db,release);self.db.commit()
  with self.assertRaises(api.APIError):compatibility.tick(self.db,'d'*40)
  for _ in range(100):
   step=compatibility.tick(self.db,release);self.db.commit();self.assertLessEqual(step.get('units',0),200)
   if step['complete']:break
  else:self.fail('compatibility handback did not finish')
  self.assertEqual(before,{t:[tuple(r)for r in self.db.execute('SELECT *FROM '+t)]for t in names})
  self.db.execute('UPDATE journey_control_v3 SET enabled=0');self.db.commit();writes=self.db.total_changes
  self.assertEqual(old.read(self.handler,self.db,1,5),value);self.assertEqual(self.db.total_changes,writes)
 def test_deleted_prior_exposure_replays_only_later_events(self):
  first=self.event(api.stamp(api.now()-timedelta(minutes=1)));second=self.event(api.stamp(api.now()-timedelta(minutes=1)));self.equal_golden()
  self.db.execute('DELETE FROM learning_event_attempts WHERE id=?',(first,));self.db.commit();self.assertIsNone(model.read(self.db,1,5));self.equal_golden()
  rows=self.db.execute("SELECT first_attempt FROM journey_evidence_v3 WHERE student_id=1 AND attempt_key=?",('event:'+second,)).fetchall();self.assertTrue(rows);self.assertTrue(all(r[0]==1 for r in rows))
 def test_batched_duplicate_source_keeps_last_score_and_first_insert_order(self):
  original=self.event(api.stamp(api.now()-timedelta(minutes=1)));old_event=self.db.execute('SELECT e.*FROM learning_events e JOIN learning_event_attempts a ON a.event_id=e.id WHERE a.id=?',(original,)).fetchone();record=dict(old_event);record['id']='qa-batch';spec=json.loads(record['snapshot_json']);spec['questions']*=2;record['snapshot_json']=api.packed(spec)
  columns=list(record);self.db.execute('INSERT INTO learning_events('+','.join(columns)+')VALUES('+','.join('?'for _ in columns)+')',[record[k]for k in columns]);when=api.stamp()
  self.db.execute('INSERT INTO learning_event_attempts(id,event_id,student_id,started_at,due_at,submitted_at,first_attempt,earned,maximum,grading_json,published_at)VALUES(?,?,1,?,?,?,1,1,2,?,?)',('qa-batch','qa-batch',when,'2099-01-01T00:00:00Z',when,api.packed([{'score':0},{'score':1}]),when));self.db.commit();self.equal_golden()
  self.assertEqual(self.db.execute("SELECT earned FROM journey_evidence_v3 WHERE attempt_key='event:qa-batch'").fetchone()[0],1)
 def test_rebuild_reasons_coalesce_without_losing_latest_revision(self):
  self.equal_golden();generation=self.db.execute('SELECT published_generation FROM journey_build_v3 WHERE student_id=1').fetchone()[0]
  for reason in('policy-a','policy-b','manual-review'):source.enqueue(self.db,1,'rebuild',reason)
  rows=self.db.execute("SELECT attempt_id,revision,done_revision FROM journey_work_v3 WHERE student_id=1 AND provider='rebuild'").fetchall();self.assertEqual(len(rows),1);self.assertEqual(rows[0]['attempt_id'],'');self.assertGreater(rows[0]['revision'],rows[0]['done_revision']);self.db.commit();self.equal_golden()
  self.assertEqual(self.db.execute('SELECT published_generation FROM journey_build_v3 WHERE student_id=1').fetchone()[0],generation+1)

if __name__=='__main__':unittest.main()
