import json,secrets,shutil,sqlite3,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from datetime import timedelta
from unittest.mock import patch
from backend import platform_api as api
from backend.database import initialize
from backend import learning_journey as journey
from backend import student_skill_summary as summary


class StudentSkillSummaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path('/qa/test-databases')if Path('/qa').exists()else Path(__file__).resolve().parents[2]/'test-databases'
        root.mkdir(exist_ok=True);cls.root=root
        cls.tmp=tempfile.TemporaryDirectory(dir=root);cls.base=Path(cls.tmp.name)/'base.sqlite3'
        initialize(cls.base)
        with sqlite3.connect(cls.base)as db:
            db.execute("INSERT INTO students(id,student_code,full_name,grade_level)VALUES(1,'QA-SUMMARY','QA',5)")
            db.execute("INSERT INTO students(id,student_code,full_name,grade_level)VALUES(2,'QA-FOREIGN','QA other',5)")
            db.execute("INSERT INTO staff_users(id,login,full_name,password_hash,role,created_at)VALUES(1,'qa','QA','not-a-login','admin','2026-01-01T00:00:00Z')")
            for key in ('qa-a','qa-b'):
                db.execute('INSERT INTO learning_skills VALUES(?,?,5,\'[]\',\'\',2,80,1,?)',(key,key,api.stamp()))
            db.execute("INSERT INTO learning_question_tags VALUES('context:qa','qa-canonical','[\"qa-a\"]','','',NULL,?)",(api.stamp(),))
        db.close()

    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()

    def setUp(self):
        self.directory=tempfile.TemporaryDirectory(dir=self.root);self.addCleanup(self.directory.cleanup)
        self.path=Path(self.directory.name)/'case.sqlite3'
        source=sqlite3.connect(self.base);target=sqlite3.connect(self.path)
        source.backup(target);target.close();source.close()
        self.handler=SimpleNamespace(server=SimpleNamespace(local_pilot=None))
        with api.connect(self.path,True)as db:summary.flush(db,100)

    def value(self,sid=1):
        with api.connect(self.path,True)as db:return summary.read(self.handler,db,sid,5)

    def proof(self,source='context:qa',attempt='manual:qa',earned=0,assistance='none'):
        with api.connect(self.path,True)as db:
            journey.evidence(db,1,source,attempt,earned,1,True,assistance,'',api.stamp(),'/thi-thu/',skills=['qa-a'])

    def test_stable_reads_are_bounded_and_do_not_write_evidence_or_summary(self):
        self.proof()
        self.value()  # First map read consumes the durable dirty queue.
        with api.connect(self.path,True)as db:
            sql=[];raw=db.raw_connection;raw.set_trace_callback(sql.append);before=raw.total_changes
            value=summary.read(self.handler,db,1,5)
            self.assertEqual(raw.total_changes,before);self.assertLessEqual(len(sql),8)
            self.assertTrue(value['tasks']);self.assertEqual(value['skills'][0]['independentCount'],1)

    def test_evidence_write_queues_projection_without_inline_rebuild_and_map_is_fresh(self):
        with api.connect(self.path)as db:
            before=db.execute('SELECT revision FROM student_journey_state WHERE student_id=1').fetchone()[0]
        self.proof()
        with api.connect(self.path)as db:
            self.assertEqual(db.execute('SELECT revision FROM student_journey_state WHERE student_id=1').fetchone()[0],before)
            self.assertGreater(db.execute('SELECT count(*)FROM student_journey_dirty WHERE student_id=1').fetchone()[0],0)
        self.assertEqual(self.value()['skills'][0]['independentCount'],1)

    def test_grade_switch_rebuilds_only_derived_skills_and_retains_old_evidence(self):
        self.proof();previous=self.value();proof=previous['skills'][0]['evidence']
        with api.connect(self.path,True)as db:
            db.execute("INSERT INTO learning_skills VALUES('qa-grade4','Grade 4',4,'[]','',2,80,1,?)",(api.stamp(),))
            fourth=summary.read(self.handler,db,1,4)
            self.assertEqual([s['id']for s in fourth['skills']],['qa-grade4'])
            self.assertFalse(fourth['tasks'])
            restored=summary.read(self.handler,db,1,5)
            self.assertEqual(restored['skills'][0]['evidence'],proof)
            self.assertEqual(db.execute('SELECT count(*)FROM student_skill_summary WHERE student_id=1').fetchone()[0],2)

    def test_task_patch_replay_conflict_and_foreign_owner(self):
        self.proof();value=self.value();task=value['tasks'][0]['id'];revision=value['revision']
        with api.connect(self.path,True)as db:
            first=summary.update_task(self.handler,db,1,5,{'taskId':task,'state':'done','revision':revision,'patch':True})
            before=db.raw_connection.total_changes
            self.assertEqual(summary.update_task(self.handler,db,1,5,{'taskId':task,'state':'done','revision':revision,'patch':True}),first)
            self.assertEqual(db.raw_connection.total_changes,before)
            with self.assertRaises(api.APIError)as e:summary.update_task(self.handler,db,1,5,{'taskId':task,'state':'todo','revision':revision,'patch':True})
            self.assertEqual(e.exception.status,409)
            with self.assertRaises(api.APIError):summary.update_task(self.handler,db,2,5,{'taskId':task,'state':'done','patch':True})

    def test_old_task_becomes_invalid_after_evidence_changes(self):
        self.proof();task=self.value()['tasks'][0]['id']
        self.proof(earned=1)
        with api.connect(self.path,True)as db:
            with self.assertRaises(api.APIError):summary.update_task(self.handler,db,1,5,{'taskId':task,'state':'done'})
        self.assertFalse(self.value()['tasks'])

    def test_source_write_and_projection_rollback_together(self):
        before=self.value()
        with self.assertRaises(RuntimeError):
            with api.connect(self.path,True)as db:
                journey.evidence(db,1,'context:qa','manual:rollback',0,1,True,'none','',api.stamp(),'/thi-thu/',skills=['qa-a'])
                summary.flush(db);raise RuntimeError('abort test')
        self.assertEqual(self.value(),before)

    def test_external_sql_writer_leaves_durable_work_for_restart(self):
        with sqlite3.connect(self.path)as db:
            db.execute("INSERT INTO learning_evidence VALUES(1,'context:qa','manual:external','qa-a',0,1,1,'none','',?,'/thi-thu/')",(api.stamp(),))
            self.assertEqual(db.execute('SELECT count(*)FROM student_journey_dirty WHERE student_id=1').fetchone()[0],1)
        db.close()

        value=self.value();self.assertEqual(value['skills'][0]['independentCount'],1)
        with sqlite3.connect(self.path)as db:self.assertEqual(db.execute('SELECT count(*)FROM student_journey_dirty').fetchone()[0],0)
        db.close()

    def test_moving_evidence_refreshes_both_old_and_new_owners(self):
        self.proof();self.assertTrue(self.value()['tasks'])
        with api.connect(self.path,True)as db:db.execute('UPDATE learning_evidence SET student_id=2 WHERE student_id=1')
        self.assertFalse(self.value()['tasks']);self.assertTrue(self.value(2)['tasks'])

    def test_repeated_canonical_item_and_assisted_attempt_do_not_inflate_mastery(self):
        self.proof(attempt='manual:first',earned=1)
        self.proof(attempt='manual:repeat',earned=0)
        self.proof(attempt='manual:help',earned=1,assistance='visual')
        item=self.value()['skills'][0]
        self.assertEqual(item['independentCount'],1);self.assertEqual(item['status'],'Chưa đủ dữ liệu')

    def event(self,published,earned=0,submitted=True):
        identity=secrets.token_hex(16);attempt=secrets.token_hex(16);now=api.now();finished=api.stamp(now-timedelta(minutes=5))
        q={'sourceKey':'context:qa','skills':['qa-a'],'rubric':[{'id':'r','label':'Kết quả','maxPoints':1}],
           'mode':'typed','grading':{'answer':'1'},'answer':'1','label':'Câu 1','prompt':[],'options':[],'solution':[]}
        spec=api.packed({'questions':[q],'equivalenceKey':'qa-matrix'})
        with api.connect(self.path,True)as db:
            db.execute("INSERT INTO learning_events(id,title,kind,grade,month,opens_at,closes_at,results_at,duration_minutes,snapshot_json,status,created_by,created_at)VALUES(?,'QA event','curriculum',5,'2026-12',?,?,?,10,?,'published',1,?)",(identity,api.stamp(now-timedelta(hours=1)),api.stamp(now+timedelta(hours=1)),published,spec,finished))
            db.execute('INSERT INTO learning_event_attempts(id,event_id,student_id,started_at,due_at,submitted_at,first_attempt,earned,maximum,grading_json,published_at)VALUES(?,?,1,?,?,?,1,?,1,?,?)',
                       (attempt,identity,api.stamp(now-timedelta(minutes=10)),api.stamp(now+timedelta(minutes=1)),finished if submitted else None,earned if submitted else None,api.packed([{'score':earned}])if submitted else None,published if submitted else None))
        return attempt

    def test_deferred_publication_becomes_visible_at_deadline_and_regrade_can_withdraw(self):
        now=api.now();attempt=self.event(api.stamp(now+timedelta(minutes=2)))
        self.assertFalse(self.value()['skills'][0]['evidence'])
        with patch.object(api,'now',return_value=now+timedelta(minutes=3)):
            self.assertEqual(self.value()['skills'][0]['independentCount'],1)
            with api.connect(self.path,True)as db:db.execute('UPDATE learning_event_attempts SET earned=1,grading_json=?,published_at=NULL,revision=revision+1 WHERE id=?',(api.packed([{'score':1}]),attempt))
            self.assertFalse(self.value()['skills'][0]['evidence']);self.assertIsNone(self.value()['history'][0]['score'])

    def test_due_unsubmitted_event_is_finalized_at_its_original_deadline(self):
        now=api.now();attempt=self.event(api.stamp(now+timedelta(minutes=2)),submitted=False)
        with patch.object(api,'now',return_value=now+timedelta(minutes=3)):
            value=self.value();self.assertTrue(value['history'])
            with api.connect(self.path)as db:
                a=db.execute('SELECT submitted_at,due_at FROM learning_event_attempts WHERE id=?',(attempt,)).fetchone()
                self.assertEqual(a[0],a[1])

    def test_locked_release_preparation_keeps_overdue_exam_unsubmitted_until_normal_read(self):
        now=api.now();attempt=self.event(api.stamp(now+timedelta(minutes=2)),submitted=False)
        with patch.object(api,'now',return_value=now+timedelta(minutes=3)):
            with api.connect(self.path,True)as db:
                db.execute("INSERT OR IGNORE INTO student_journey_dirty VALUES(1,'rebuild','release')")
                summary.flush(db,100,finalize_due=False)
                self.assertIsNone(db.execute('SELECT submitted_at FROM learning_event_attempts WHERE id=?',(attempt,)).fetchone()[0])
            self.assertTrue(self.value()['history'])
            with api.connect(self.path)as db:
                a=db.execute('SELECT submitted_at,due_at FROM learning_event_attempts WHERE id=?',(attempt,)).fetchone()
                self.assertEqual(a[0],a[1])

    def test_policy_rebuild_and_publication_withdrawal_retract_old_evidence(self):
        attempt=self.event(api.stamp(api.now()-timedelta(minutes=1)))
        self.assertTrue(self.value()['tasks'])
        with api.connect(self.path,True)as db:
            db.execute('UPDATE learning_event_attempts SET earned=NULL,published_at=NULL,graded_at=NULL,grading_json=NULL WHERE id=?',(attempt,))
            db.execute("UPDATE learning_question_tags SET canonical_key=canonical_key WHERE source_key='context:qa'")
        current=self.value();self.assertFalse(current['tasks']);self.assertIsNone(current['history'][0]['score']);self.assertFalse(current['skills'][0]['evidence'])

    def test_skill_policy_write_does_not_regrade_attempts_and_only_queues_cached_grade(self):
        self.event(api.stamp(api.now()-timedelta(minutes=1)));before=self.value()
        with api.connect(self.path,True)as db:
            db.execute("INSERT INTO students(id,student_code,full_name,grade_level)VALUES(3,'QA-GRADE4','QA fourth',4)")
            summary.refresh(db,3,4)
        sql=[]
        with api.connect(self.path,True)as db:
            db.raw_connection.set_trace_callback(sql.append)
            db.execute("UPDATE learning_skills SET title='New title',revision=revision+1 WHERE id='qa-a'")
        self.assertFalse(any(q.lstrip().upper().startswith('SELECT')and ('exam_answers'in q or 'FROM learning_event_attempts'in q)for q in sql))
        with api.connect(self.path)as db:
            self.assertEqual([tuple(r)for r in db.execute('SELECT * FROM student_journey_dirty ORDER BY student_id')],[(1,'skill','policy'),(2,'skill','policy')])
        with patch.object(summary,'_event',side_effect=AssertionError('Skill title must not regrade old attempts')):
            # PROJECTORS captures the original function; replace that entry too.
            with patch.dict(summary.PROJECTORS,{'event':lambda *args:(_ for _ in()).throw(AssertionError('Unexpected regrade'))}):
                current=self.value()
        self.assertEqual(current['history'],before['history']);self.assertEqual(current['skills'][0]['title'],'New title')
        self.assertEqual(current['skills'][0]['evidence'],before['skills'][0]['evidence'])

    def test_tag_policy_only_queues_matching_learners_and_survives_restart(self):
        self.proof();before=self.value()
        with api.connect(self.path,True)as db:
            db.execute("UPDATE learning_question_tags SET canonical_key='changed' WHERE source_key='context:qa'")
        with api.connect(self.path)as db:
            self.assertEqual([tuple(r)for r in db.execute('SELECT * FROM student_journey_dirty')],[(1,'rebuild','policy')])
        # A canonical edit with unknown assistance need not change the public
        # result/revision, but its durable invalidation must still be consumed.
        self.assertEqual(self.value(),before)
        with api.connect(self.path)as db:self.assertFalse(db.execute('SELECT 1 FROM student_journey_dirty').fetchone())

    def test_first_context_tag_assignment_finds_untagged_submissions(self):
        with api.connect(self.path,True)as db:
            db.execute("INSERT INTO context_math_cores VALUES('qa-untagged',1,'{}','qa')")
            db.execute("INSERT INTO context_skins VALUES('qa-skin',1,'qa-untagged',1,'{}','qa')")
            db.execute("INSERT INTO context_questions(id,student_id,core_id,core_revision,skin_id,skin_revision,a,b,created_at,submitted_at,submitted_answer,correct)VALUES('qa-context',1,'qa-untagged',1,'qa-skin',1,32,19,?,?,'13',1)",(api.stamp(),api.stamp()))
        self.value()
        with api.connect(self.path)as db:
            self.assertFalse(db.execute("SELECT 1 FROM learning_evidence WHERE attempt_key='context:qa-context'").fetchone())
        with api.connect(self.path,True)as db:
            db.execute("INSERT INTO learning_question_tags VALUES('context:qa-untagged','qa-new','[\"qa-a\"]','','',NULL,?)",(api.stamp(),))
        with api.connect(self.path)as db:
            self.assertEqual([r[0]for r in db.execute('SELECT student_id FROM student_journey_dirty')],[1])
        current=self.value()
        self.assertEqual(current['skills'][0]['evidence'][0]['source_key'],'context:qa-untagged:32:19')

    def test_policy_queue_rolls_back_and_each_background_batch_handles_one_learner(self):
        before=self.value()
        with self.assertRaises(RuntimeError):
            with api.connect(self.path,True)as db:
                db.execute("UPDATE learning_skills SET title='Rollback' WHERE id='qa-a'")
                raise RuntimeError('rollback')
        self.assertEqual(self.value(),before)
        with api.connect(self.path,True)as db:db.execute("UPDATE learning_skills SET title='Both queued' WHERE id='qa-a'")
        with api.connect(self.path,True)as db:
            summary.flush(db)
        with api.connect(self.path)as db:
            self.assertEqual([r[0]for r in db.execute('SELECT DISTINCT student_id FROM student_journey_dirty')],[2])
        with api.connect(self.path,True)as db:summary.flush(db)
        with api.connect(self.path)as db:self.assertFalse(db.execute('SELECT 1 FROM student_journey_dirty').fetchone())

    def test_unrelated_and_noop_tag_edits_do_not_invalidate_cached_learners(self):
        self.proof();before=self.value()
        with api.connect(self.path,True)as db:
            db.execute("UPDATE learning_question_tags SET canonical_key=canonical_key WHERE source_key='context:qa'")
            db.execute("INSERT INTO learning_question_tags VALUES('school:never-attempted','unused','[]','','',NULL,?)",(api.stamp(),))
        with api.connect(self.path)as db:self.assertFalse(db.execute('SELECT 1 FROM student_journey_dirty').fetchone())
        self.assertEqual(self.value(),before)

    def test_retirement_refuses_nonempty_tables_and_rolls_back_the_whole_migration(self):
        from backend.database import execute_sql
        db=sqlite3.connect(':memory:')
        names=['child_referral_order_pins','family_replacement_pin_locks','mascot_variants','source_paper_topics','source_papers']
        for name in names:db.execute('CREATE TABLE '+name+'(value)')
        db.execute("INSERT INTO child_referral_order_pins VALUES('retained')");db.commit()
        sql=(Path(__file__).resolve().parents[1]/'backend/migrations/0091_retire_unused_empty_tables.sql').read_text(encoding='utf-8')
        with self.assertRaises(sqlite3.IntegrityError):
            with db:
                db.execute('BEGIN');execute_sql(db,sql)
        self.assertEqual(db.execute('SELECT value FROM child_referral_order_pins').fetchone()[0],'retained')
        self.assertTrue(set(names)<={r[0]for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")})
        self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='_db_retirement_guard_0091'").fetchone())
        db.close()


if __name__=='__main__':unittest.main()
