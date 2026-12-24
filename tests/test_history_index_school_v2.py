"""Owned school history and AI invalidation; synthetic results, no provider IO."""
import json,secrets,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from backend import platform_api as api,history_projection as history,history_index as index,practice_ai as ai,practice_assessment as assessment
import test_legacy_school_history as legacy_fixtures

class SchoolIndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path(__file__).resolve().parents[1]/'work/f02-test-databases';root.mkdir(parents=True,exist_ok=True)
        with patch.object(tempfile,'tempdir',str(root)):legacy_fixtures.LegacySchoolHistoryTests.setUpClass.__func__(cls)
    tearDownClass=classmethod(legacy_fixtures.LegacySchoolHistoryTests.tearDownClass.__func__)
    student=legacy_fixtures.LegacySchoolHistoryTests.student
    legacy=legacy_fixtures.LegacySchoolHistoryTests.legacy

    def ready(self,db):
        for _ in range(1000):
            index.tick(db,limit=32)
            if db.execute('SELECT ready FROM practice_history_work_v2').fetchone()[0]:break
        db.execute('UPDATE practice_history_work_v2 SET enabled=1')

    def compare(self,db,sid):
        for done in (False,True):
            cursor=None
            while True:
                old,more=history._legacy_page_rows(db,sid,done,cursor)
                new,nmore=index.page_rows(db,sid,done,cursor)
                self.assertEqual(new,old);self.assertEqual(more,nmore)
                if not more:break
                cursor=[new[-1][k]for k in ('priority','time','provider','tie')]

    def test_legacy_scalar_answer_same_title_different_owned_roots(self):
        _,sid,identity,paper=self.legacy()
        with api.connect(self.path,True)as db:
            # Id lexical order is intentionally opposite insertion/rowid order.
            for key in ('f'*32,'1'*32):
                db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at,submitted_at) SELECT ?,student_id,?,paper_id,snapshot,answers,created_at,due_at,submitted_at FROM school_exam_attempts WHERE id=?',(key,key,identity))
            self.ready(db);self.compare(db,sid)
            self.assertEqual(len(index.page_rows(db,sid,True,None)[0]),3)
            # Same title and paper key alone never collapse independent exports.
            self.assertEqual(len({r['root_key']for r in db.execute('SELECT root_key FROM practice_history_index_v2 WHERE student_id=?',(sid,))}),3)

    def test_pending_retake_replaces_completed_and_deleted_latest_restores_previous(self):
        client,sid,identity,paper=self.legacy(answer='0')
        with api.connect(self.path,True)as db:self.ready(db)
        retry=client.call('school-exams/attempts/'+identity+'/retake',{'requestKey':secrets.token_hex(12)})['exam']['attemptId']
        with api.connect(self.path,True)as db:
            index.flush(db,limit=32);self.compare(db,sid)
            self.assertEqual(index.page_rows(db,sid,True,None)[0],[])
            self.assertEqual([r['id']for r in index.page_rows(db,sid,False,None)[0]],[retry])

    def test_ai_payload_changes_without_timestamp_change_and_unknown_stays_null(self):
        client,sid,identity,paper=self.legacy(submitted=False)
        shown=client.call('school-exams/attempts/'+identity)['exam']
        saved=client.call('school-exams/attempts/'+identity+'/submit',{'answers':['{"answer":"0","explanation":"Bài trình bày QA để kiểm tra trạng thái và chỉ mục lịch sử."}'],'revision':shown['revision']})['exam']
        job=saved['aiAssessment']['jobs'][0]['id']
        with patch.object(ai,'paid',side_effect=AssertionError('No paid call')):
            with api.connect(self.path,True)as db:
                self.ready(db)
                for state,score in [('confirm',None),('failed',None),('queued',None),('done',6),('done',10)]:
                    db.execute('UPDATE practice_ai_jobs SET state=?,result_json=? WHERE id=?',(state,api.packed({'score':score,'status':'done'})if score is not None else None,job))
                    index.flush(db,limit=32);self.compare(db,sid)
                    row=index.page_rows(db,sid,True,None)[0][0]
                    self.assertEqual(row['score'],score);self.assertEqual(row['perfect'],score==10)
                # Newer generation, even with no earned score, invalidates perfect.
                columns=[r[1]for r in db.execute('PRAGMA table_info(practice_ai_jobs)')]
                expressions=['?'if c=='id'else"'confirm'"if c=='state'else'NULL'if c=='result_json'else'generation+1'if c=='generation'else c for c in columns]
                db.execute('INSERT INTO practice_ai_jobs('+','.join(columns)+')SELECT '+','.join(expressions)+' FROM practice_ai_jobs WHERE id=?',(secrets.token_hex(16),job))
                index.flush(db,limit=32);self.compare(db,sid)
                self.assertIsNone(index.page_rows(db,sid,True,None)[0][0]['score'])

    def test_time_based_membership_edge_expires_projection_without_source_write(self):
        client,sid,identity,paper=self.legacy()
        with api.connect(self.path,True)as db:
            db.execute("UPDATE accounts SET vip_expires_at='2030-01-01T00:00:00Z' WHERE id=(SELECT account_id FROM students WHERE id=?)",(sid,))
            self.ready(db)
            self.assertTrue(index.usable(db,sid))
            with patch.object(api,'stamp',return_value='2031-01-01T00:00:00Z'):
                self.assertFalse(index.usable(db,sid));index.flush(db,limit=32)
                self.assertTrue(index.usable(db,sid));self.compare(db,sid)

    def test_clock_crossing_during_render_keeps_the_expired_edge_detectable(self):
        _,sid,identity,_=self.legacy()
        with api.connect(self.path,True)as db:
            db.execute("UPDATE accounts SET vip_expires_at='2030-01-01T00:00:00Z'WHERE id=(SELECT account_id FROM students WHERE id=?)",(sid,))
            self.ready(db);clock=['2029-12-31T23:59:59Z']
            def score(*args):clock[0]='2031-01-01T00:00:00Z';return 6,False
            with patch.object(api,'stamp',side_effect=lambda:clock[0]),patch.object(history,'_score',side_effect=score):
                index.refresh(db,sid,'school',identity)
                self.assertFalse(index.usable(db,sid))

    def test_matrix_upgrade_refreshes_old_null_score_without_regrading(self):
        client,sid,identity,paper=self.legacy(submitted=False)
        shown=client.call('school-exams/attempts/'+identity)['exam']
        saved=client.call('school-exams/attempts/'+identity+'/submit',{'answers':['{"answer":"0","explanation":"Bài trình bày QA để kiểm tra trạng thái và chỉ mục lịch sử."}'],'revision':shown['revision']})['exam']
        job=saved['aiAssessment']['jobs'][0]['id']
        from backend import database
        with patch.object(ai,'paid',side_effect=AssertionError('No paid call')):
            with api.connect(self.path,True)as db:
                db.execute("UPDATE practice_ai_jobs SET state='done',snapshot_json=json_set(snapshot_json,'$.assessment.maxPoints',NULL),result_json=? WHERE id=?",(api.packed({'score':6,'summary':'Original feedback'}),job))
                self.ready(db)
                # The old version cached NULL because its AI snapshot had no
                # points, even though the source question has a known weight.
                db.execute("UPDATE practice_history_index_v2 SET score=NULL,source_revision='old-policy' WHERE student_id=?",(sid,))
                before={table:[tuple(r)for r in db.execute('SELECT *FROM '+table)]for table in('school_exam_attempts','practice_ai_jobs')}
                migration=Path(index.__file__).parent/'migrations/0105_school_matrix_score_refresh.sql'
                database.execute_sql(db,migration.read_text(encoding='utf8'))
                self.assertFalse(index.usable(db,sid))
                index.flush(db,limit=32)
                self.assertTrue(index.usable(db,sid));self.assertEqual(index.page_rows(db,sid,True,None)[0][0]['score'],6)
                for table,rows in before.items():self.assertEqual([tuple(r)for r in db.execute('SELECT *FROM '+table)],rows)

class PolicyEdgeLimitsTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.executescript('''CREATE TABLE students(id INTEGER PRIMARY KEY,account_id INTEGER);
          CREATE TABLE accounts(id INTEGER PRIMARY KEY,vip_expires_at TEXT,vip_plus_expires_at TEXT);
          CREATE TABLE access_entitlements(account_id INTEGER,starts_at TEXT,ends_at TEXT);
          CREATE TABLE child_referral_periods(account_id INTEGER,starts_at TEXT,ends_at TEXT);
          CREATE TABLE family_referral_rewards_v4(student_id INTEGER,starts_at TEXT,ends_at TEXT,revoked_at TEXT);
          CREATE TABLE family_signup_trials_v1(student_id INTEGER,starts_at TEXT,ends_at TEXT);
          INSERT INTO students VALUES(1,11),(2,22);INSERT INTO accounts(id)VALUES(11),(22);''')
        self.db.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT,1)
        self.addCleanup(patch.stopall);patch.object(api,'stamp',return_value='2030-01-01T00:00:00Z').start()

    def test_each_of_ten_sources_under_single_term_limit(self):
        with self.assertRaises(sqlite3.OperationalError):self.db.execute('SELECT 1 UNION ALL SELECT 2')
        sources=[('accounts','id',f)for f in('vip_expires_at','vip_plus_expires_at')]
        sources +=[(t,owner,f)for t,owner in(('access_entitlements','account_id'),('child_referral_periods','account_id'),('family_referral_rewards_v4','student_id'),('family_signup_trials_v1','student_id'))for f in('starts_at','ends_at')]
        for table,owner,field in sources:
            with self.subTest(table=table,field=field):
                for t in('access_entitlements','child_referral_periods','family_referral_rewards_v4','family_signup_trials_v1'):self.db.execute('DELETE FROM '+t)
                self.db.execute('UPDATE accounts SET vip_expires_at=NULL,vip_plus_expires_at=NULL')
                if table=='accounts':self.db.execute('UPDATE accounts SET '+field+'=?WHERE id=11',('2030-02-01T00:00:00Z',))
                else:self.db.execute('INSERT INTO '+table+'('+owner+','+field+')VALUES(?,?)',(11 if owner=='account_id'else 1,'2030-02-01T00:00:00Z'))
                self.assertEqual(index.policy_edge(self.db,1),'2030-02-01T00:00:00Z')

    def test_past_rows_do_not_hide_later_boundaries(self):
        for start,end in(('2029-01-01T00:00:00Z','2029-02-01T00:00:00Z'),('2030-05-01T00:00:00Z','2030-06-01T00:00:00Z'),('2030-03-01T00:00:00Z','2030-04-01T00:00:00Z')):
            self.db.execute('INSERT INTO access_entitlements VALUES(11,?,?)',(start,end))
        self.assertEqual(index.policy_edge(self.db,1),'2030-03-01T00:00:00Z')
        with patch.object(api,'stamp',return_value='2030-03-01T00:00:00Z'):
            self.assertEqual(index.policy_edge(self.db,1),'2030-04-01T00:00:00Z')

    def test_foreign_revoked_past_and_null_edges_excluded(self):
        self.db.execute("UPDATE accounts SET vip_expires_at='2030-02-01T00:00:00Z'WHERE id=22")
        self.db.execute("INSERT INTO child_referral_periods VALUES(22,'2030-02-01T00:00:00Z',NULL)")
        self.db.execute("INSERT INTO family_referral_rewards_v4 VALUES(1,'2030-02-01T00:00:00Z',NULL,'2029-01-01T00:00:00Z')")
        self.db.execute("INSERT INTO family_signup_trials_v1 VALUES(1,NULL,'2029-01-01T00:00:00Z')")
        self.assertIsNone(index.policy_edge(self.db,1))

if __name__=='__main__':unittest.main()
