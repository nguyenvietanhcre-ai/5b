"""F02 golden parity and durable capture on synthetic SQLite only."""
import base64,json,secrets,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import test_practice_cursor as fixtures
from backend import platform_api as api,history_projection as old,history_index as index

class HistoryIndexTests(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).resolve().parents[1]/'work/f02-test-databases';root.mkdir(parents=True,exist_ok=True)
        with patch.object(tempfile,'tempdir',str(root)):fixtures.PracticePersistenceTests.setUp(self)

    def ready(self,db):
        for _ in range(2000):
            index.tick(db,limit=64)
            if db.execute('SELECT ready FROM practice_history_work_v2').fetchone()[0]:break
        else:self.fail('bounded backfill did not finish')
        db.execute('UPDATE practice_history_work_v2 SET enabled=1')
        self.assertTrue(index.usable(db,self.session['student_id']))

    def clone(self,db,*,done=True,root=None,started='2026-01-01T00:00:00Z',sid=None):
        sid=self.session['student_id']if sid is None else sid
        columns=[r[1]for r in db.execute('PRAGMA table_info(exams)')if r[1]!='id']
        names=','.join(columns)
        values=','.join('?'if c=='exam_code'else str(sid)if c=='owner_student_id'else c for c in columns)
        cur=db.execute('INSERT INTO exams('+names+')SELECT '+values+' FROM exams WHERE id=?',('F02-QA-'+secrets.token_hex(10),self.exam['id']));eid=cur.lastrowid
        if root is not None:db.execute('INSERT INTO study_retakes VALUES(?,?,?,?,?)',(eid,root,root,sid,api.stamp()))
        aid=db.execute('''INSERT INTO exam_attempts(exam_id,student_id,started_at,due_at,submitted_at,earned_points,total_points,status,request_key)
          VALUES(?,?,?,'2099-01-01T00:00:00Z',?,?,?,?,?)''',(eid,sid,started,started if done else None,1 if done else None,2 if done else None,'submitted'if done else'in_progress',secrets.token_hex(12))).lastrowid
        return eid,aid

    def parity(self,db,sid=None):
        sid=sid or self.session['student_id']
        for done in (False,True):
            cursor=None;seen=[]
            while True:
                expected,more=old._legacy_page_rows(db,sid,done,cursor)
                actual,actual_more=index.page_rows(db,sid,done,cursor)
                self.assertEqual(actual,expected);self.assertEqual(actual_more,more)
                seen.extend((r['provider'],str(r['attemptId']))for r in actual)
                if not more:break
                cursor=[actual[-1][k]for k in ('priority','time','provider','tie')]
            self.assertEqual(len(seen),len(set(seen)))

    def test_latest_sequence_before_tab_with_inverted_times_and_exact_cursor(self):
        with api.connect(self.path,True)as db:
            root,first=self.clone(db,started='2026-12-01T00:00:00Z')
            second,aid=self.clone(db,root=root,started='2025-01-01T00:00:00Z',done=False)
            for i in range(30):self.clone(db,done=i%3!=0)
            self.ready(db);self.parity(db)
            pending=index.page_rows(db,self.session['student_id'],False,None)[0]
            self.assertIn(str(second),[r['id']for r in pending])
            self.assertNotIn(str(root),[r['id']for r in index.page_rows(db,self.session['student_id'],True,None)[0]])
            # Deleting a latest head falls back to the surviving old attempt.
            db.execute('DELETE FROM exam_attempts WHERE id=?',(aid,));index.flush(db,limit=64)
            self.parity(db)

    def test_warm_page_has_no_source_scan_no_score_repair_and_uses_covering_order(self):
        with api.connect(self.path,True)as db:
            for _ in range(1000):self.clone(db)
            self.ready(db);self.parity(db)
            raw=db.raw_connection;statements=[];raw.set_trace_callback(statements.append)
            with patch.object(old,'_repair_scores',side_effect=AssertionError('warm repair')):
                rows,more=index.page_rows(db,self.session['student_id'],True,None)
            raw.set_trace_callback(None)
            self.assertEqual(len(rows),12);self.assertTrue(more)
            self.assertLessEqual(len(statements),2)
            self.assertFalse(any('ROW_NUMBER'in q or 'practice_ai_jobs'in q or 'INSERT 'in q or 'UPDATE 'in q for q in statements))
            plan=list(db.execute('EXPLAIN QUERY PLAN SELECT * FROM practice_history_index_v2 WHERE student_id=?AND completed=1 AND priority=0 ORDER BY sort_time DESC,provider DESC,tie DESC LIMIT 13',(self.session['student_id'],)))
            self.assertTrue(any('practice_history_page_v2'in r[3]for r in plan))
            self.assertFalse(any('TEMP B-TREE'in r[3]for r in plan))

    def test_capture_before_backfill_and_random_school_ids_survive_restart(self):
        with api.connect(self.path,True)as db:
            self.clone(db);index.capture_batch(db,limit=1)
            root,aid=self.clone(db);latest,new_aid=self.clone(db,root=root,done=False)
        with api.connect(self.path,True)as db:
            self.ready(db);self.parity(db)
            # Replaying a bounded batch does not duplicate the owned root.
            index.capture_batch(db,limit=1);self.parity(db)
            state=db.execute('SELECT phase,main_cursor,school_cursor FROM practice_history_work_v2').fetchone()
        with api.connect(self.path)as db:
            self.assertEqual(tuple(db.execute('SELECT phase,main_cursor,school_cursor FROM practice_history_work_v2').fetchone()),tuple(state))
            self.assertTrue(index.usable(db,self.session['student_id']))

    def test_outer_replace_and_ignore_do_not_drop_invalidation(self):
        with api.connect(self.path,True)as db:
            eid,aid=self.clone(db);self.ready(db)
            for prefix in ('UPDATE OR IGNORE','UPDATE OR REPLACE','UPDATE'):
                db.execute(prefix+" exam_attempts SET earned_points=2 WHERE id=?",(aid,))
                self.assertFalse(index.usable(db,self.session['student_id']))
                index.flush(db,limit=64);self.assertTrue(index.usable(db,self.session['student_id']));self.parity(db)

    def test_transaction_rollback_keeps_source_and_projection_together(self):
        with api.connect(self.path,True)as db:self.ready(db)
        with self.assertRaisesRegex(RuntimeError,'rollback'):
            with api.connect(self.path,True)as db:
                self.clone(db);index.flush(db,limit=64);raise RuntimeError('rollback')
        with api.connect(self.path)as db:self.parity(db)

    def test_main_and_school_same_identity_title_and_time_never_collide(self):
        with api.connect(self.path,True)as db:
            eid,aid=self.clone(db)
            title=db.execute('SELECT title FROM exams WHERE id=?',(eid,)).fetchone()[0]
            q={'id':'mixed-qa-q','label':'Câu 1','responseMode':'typed','problem':'Tính 8+5.','answer':'13','steps':['8+5=13.'],'method':'Cộng.'}
            paper={'id':'mixed-qa-paper','title':title,'kind':'simulation','questions':[q],'duration':60,'pages':[],'source':{}}
            db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at,submitted_at)VALUES(?,?,?,?,?,?,?,?,?)',(str(eid),self.session['student_id'],'mixed-qa','mixed-qa-paper',api.packed(paper),'["0"]','2026-01-01T00:00:00Z','2099-01-01T00:00:00Z','2026-01-01T00:00:00Z'))
            # This synthetic question needs no private catalogue profile.
            with patch('backend.school_catalogue.learning_manifest',return_value={'version':'synthetic','questions':{}}):
                self.ready(db);self.parity(db)
            rows=index.page_rows(db,self.session['student_id'],True,None)[0]
            self.assertEqual({(r['provider'],r['id'])for r in rows},{('main',str(eid)),('school',str(eid))})

    def test_small_mutation_flushes_its_root_before_commit_with_older_foreign_queue(self):
        with api.connect(self.path,True)as db:
            eid,aid=self.clone(db);self.ready(db)
            # A backlog belonging to another owner must not consume this write's budget.
            db.execute("INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket)VALUES(-999,'main','orphan',0)")
        with api.connect(self.path,True)as db:db.execute('UPDATE exam_attempts SET earned_points=2 WHERE id=?',(aid,))
        with api.connect(self.path)as db:
            row=db.execute("SELECT score FROM practice_history_index_v2 WHERE student_id=?AND display_exam_id=?",(self.session['student_id'],str(eid))).fetchone()
            self.assertEqual(row[0],10)
            self.assertTrue(db.execute('SELECT 1 FROM practice_history_dirty_v2 WHERE student_id=-999').fetchone())

    def test_projection_failure_defers_without_losing_authoritative_attempt(self):
        with api.connect(self.path,True)as db:
            eid,aid=self.clone(db);self.ready(db)
        with patch.object(index,'refresh',side_effect=ValueError('synthetic projection failure')):
            with api.connect(self.path,True)as db:db.execute('UPDATE exam_attempts SET earned_points=2 WHERE id=?',(aid,))
        with api.connect(self.path,True)as db:
            self.assertEqual(db.execute('SELECT earned_points FROM exam_attempts WHERE id=?',(aid,)).fetchone()[0],2)
            self.assertFalse(index.usable(db,self.session['student_id']))
            index.flush(db,limit=64);self.parity(db)

    def test_persistent_bad_root_does_not_starve_other_owned_roots(self):
        with api.connect(self.path,True)as db:
            broken,aid=self.clone(db);good,gid=self.clone(db);self.ready(db)
        with api.connect(self.path,True)as db:
            # Raw writes exercise durable capture without the epilogue consumer.
            db.raw_connection.execute('UPDATE exam_attempts SET earned_points=2 WHERE id IN(?,?)',(aid,gid))
            original=index.refresh
            def refresh(db,sid,provider,root):
                if root==str(broken):raise ValueError('synthetic bad root')
                return original(db,sid,provider,root)
            with patch.object(index,'refresh',side_effect=refresh):
                self.assertEqual(index.flush(db,limit=4),1)
                self.assertEqual(db.execute('SELECT score FROM practice_history_index_v2 WHERE display_exam_id=?',(str(good),)).fetchone()[0],10)
                self.assertEqual(db.execute('SELECT root_key FROM practice_history_dirty_v2').fetchone()[0],str(broken))
                import time
                before=int(time.time()*1000);index.tick(db)
                self.assertGreaterEqual(db.execute('SELECT next_due_ms FROM practice_history_work_v2').fetchone()[0],before+10000)
            index.flush(db,limit=64);self.parity(db)

    def test_shared_root_separates_owners_and_root_update_captures_both_sides(self):
        with api.connect(self.path,True)as db:
            eid,aid=self.clone(db);other,other_aid=self.clone(db)
            db.execute("INSERT INTO students(id,student_code,full_name,grade_level)VALUES(98765,'F02-OTHER','Synthetic owner',5)")
            # Current schema has UNIQUE(exam_id). Each owned copy has a distinct
            # display id, while the class/root paper can be shared.
            second,second_aid=self.clone(db,root=eid,sid=98765,done=False)
            self.ready(db);self.parity(db);self.parity(db,98765)
            self.assertEqual(db.execute("SELECT COUNT(*)FROM practice_history_index_v2 WHERE provider='main'AND root_key=?",(str(eid),)).fetchone()[0],2)
            db.execute('INSERT INTO study_retakes VALUES(?,?,?,?,?)',(other,eid,eid,self.session['student_id'],api.stamp()))
            index.flush(db,limit=64);self.parity(db);self.parity(db,98765)
            db.execute('DELETE FROM study_retakes WHERE exam_id=?',(other,));index.flush(db,limit=64);self.parity(db)

    def test_wallet_issue_invalidates_only_its_linked_root(self):
        sid=self.session['student_id']
        with api.connect(self.path,True)as db:
            pairs=[self.clone(db)for _ in range(40)];eid,aid=pairs[0]
            db.execute("UPDATE exam_attempts SET request_key='member:linked-qa'WHERE id=?",(aid,));self.ready(db)
            db.raw_connection.execute("INSERT INTO entitlement_issues_v1(student_id,request_key,request_hash,kind,quantity,payload_json,created_at)VALUES(?,'linked-qa','qa','exam_general',1,?,?)",(sid,api.packed({'examId':eid}),api.stamp()))
            roots=[r[0]for r in db.execute('SELECT root_key FROM practice_history_dirty_v2 WHERE student_id=?',(sid,))]
            self.assertEqual(roots,[str(eid)]);index.flush(db,limit=4)
            db.raw_connection.execute("INSERT INTO entitlement_issues_v1(student_id,request_key,request_hash,kind,quantity,payload_json,created_at)VALUES(?,'unrelated-qa','qa','exam_general',1,'{}',?)",(sid,api.stamp()))
            self.assertFalse(db.execute('SELECT 1 FROM practice_history_dirty_v2').fetchone())
            db.raw_connection.execute("UPDATE accounts SET vip_expires_at='2099-01-01T00:00:00Z'WHERE id=?",(self.session['account_id'],))
            self.assertTrue(index.usable(db,sid))

    def test_owner_change_retracts_old_head_and_moves_only_the_derived_cache_owner(self):
        with api.connect(self.path,True)as db:
            eid,aid=self.clone(db);self.ready(db)
            db.execute("INSERT INTO students(id,student_code,full_name,grade_level)VALUES(98766,'F02-OWNER-MOVE','Synthetic moved owner',5)")
            db.execute('UPDATE exams SET owner_student_id=NULL WHERE id=?',(eid,))
            db.execute('UPDATE exam_attempts SET student_id=98766 WHERE id=?',(aid,))
            index.flush(db,limit=64);self.parity(db);self.parity(db,98766)
            self.assertFalse(db.execute('SELECT 1 FROM practice_history_index_v2 WHERE student_id=?AND display_exam_id=?',(self.session['student_id'],str(eid))).fetchone())
            self.assertEqual(db.execute('SELECT student_id FROM practice_history_scores_v1 WHERE provider=?AND attempt_key=?',('main','attempt:'+str(aid))).fetchone()[0],98766)

    def test_page_ai_eligibility_matches_existing_reader_and_retake_permissions(self):
        from backend import practice_ai as ai,entitlement_ledger as ledger
        sid=self.session['student_id']
        with patch.object(ai,'paid',side_effect=AssertionError('No paid call')):
            with api.connect(self.path,True)as db:
                pairs=[self.clone(db)for _ in range(3)];root,aid=pairs[0];retry,rid=self.clone(db,root=root)
                ledger.grant(db,sid,'exam_general','qa-source',10,api.stamp())
                grant=db.execute('SELECT id FROM entitlement_grants_v1 WHERE student_id=?AND kind=?',(sid,'exam_general')).fetchone()[0]
                for n,(eid,attempt)in enumerate(pairs):
                    key='qa-permission-'+str(n);prefix='ordinary:'if n==1 else'member:'
                    db.execute('UPDATE exam_attempts SET request_key=?WHERE id=?',(prefix+key,attempt))
                    if n<2:
                        db.execute('INSERT INTO entitlement_issues_v1(student_id,request_key,request_hash,kind,quantity,payload_json,created_at)VALUES(?,?,?,\'exam_general\',1,?,?)',(sid,key,'qa',api.packed({'examId':eid}),api.stamp()))
                        db.execute('INSERT INTO entitlement_spends_v1(student_id,kind,request_key,grant_id,quantity)VALUES(?,\'exam_general\',?,?,1)',(sid,'export:'+key,grant))
                for eid,attempt in pairs+[(retry,rid)]:
                    db.execute("INSERT INTO practice_ai_jobs(id,provider,attempt_id,student_id,position,question_id,snapshot_json,submission_text,state,result_json,created_at,updated_at)VALUES(?,'main',?,?,0,'qa',?,'Synthetic','done',?,?,?)",(secrets.token_hex(16),str(attempt),sid,api.packed({'assessment':{'maxPoints':'2'}}),api.packed({'score':6,'status':'done'}),api.stamp(),api.stamp()))
                expected=ai.history_states(db,sid,'main')
                actual=ai.history_states(db,sid,'main',[str(eid)for eid,_ in pairs+[(retry,rid)]])
                self.assertEqual(actual,expected);self.assertEqual(set(actual),{str(root),str(retry)})
                self.assertEqual(ai.history_states(db,-999,'main',[str(root),str(retry)]),{})

if __name__=='__main__':unittest.main()
