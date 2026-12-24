"""Whole report preparation/approval parity; no real email or AI calls."""
import json,os,secrets,sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch
from backend import learning_insights as insights,mail_reports as reports,platform_api as api,practice_ai as ai
from backend.website_legal import VERSION
import test_mail_delivery as mail_fixture
import test_legacy_school_history as school_fixture
from test_progress_read_batch import seed,ORACLE

class ProgressReportPrepareTests(unittest.TestCase):
    setUp=mail_fixture.MailTests.setUp
    count=mail_fixture.MailTests.count
    children=mail_fixture.MailTests.children
    def populate(self,children=2,n=50):
        ids=self.children()
        if children==4:
            self.client.call('children/add',{'requestKey':secrets.token_hex(16),'name':'Con thêm QA','grade':5,'birthYear':api.academic()[0]-10,'mascot':'sprout','pin':'4321','legalConsent':{'accepted':True,'version':VERSION,'name':'Ba mẹ QA','contact':self.email,'role':'parent'}})
            with api.connect(self.path,True)as db:
                # API permits three. The fourth is an explicit retained-data
                # stress fixture, not a claim that four can be registered now.
                db.execute("INSERT INTO accounts(id,account_code,login_identifier,birth_year,invite_code,created_at)VALUES(25001,'FAKE-RETAINED-4','retained4@example.test',2016,'FAKE-RET4',?)",(api.stamp(),))
                db.execute("INSERT INTO students(id,account_id,student_code,full_name,grade_level)VALUES(25001,25001,'FAKE-RETAINED-4','Con giữ lại QA',5)")
                db.execute("INSERT INTO family_children(student_id,family_id,declared_grade,grade_academic_year,actual_birth_year,pin_hash,request_key,request_digest,created_at)SELECT 25001,family_id,declared_grade,grade_academic_year,actual_birth_year,pin_hash,'retained-fake-4','retained-fake-4',created_at FROM family_children WHERE family_id=? LIMIT 1",(self.fid,))
                ids=[r[0]for r in db.execute('SELECT student_id FROM family_children WHERE family_id=? ORDER BY student_id',(self.fid,))]
                for sid in ids:db.execute("UPDATE accounts SET vip_plus_expires_at='2027-01-01T00:00:00Z'WHERE id=(SELECT account_id FROM students WHERE id=?)",(sid,))
        db=sqlite3.connect(self.path,isolation_level=None);db.row_factory=sqlite3.Row;db.execute('PRAGMA foreign_keys=ON')
        try:
            for index,sid in enumerate(ids):seed(db,n,sid=sid,exam_start=10001+index*2000,foreign=False)
            if children==1:db.execute("UPDATE accounts SET vip_plus_expires_at=NULL,vip_expires_at=NULL WHERE id=(SELECT account_id FROM students WHERE id=?)",(ids[-1],))
        finally:db.close()
        return ids
    def clone(self,name):
        path=self.path.with_name(name+'.sqlite3');source=sqlite3.connect(self.path);target=sqlite3.connect(path)
        source.backup(target);target.close();source.close();return path
    def compare(self,children=2,n=50):
        ids=self.populate(children,n);before=self.clone('before');after=self.clone('after')
        with patch.object(insights,'progress_entries',ORACLE.progress_entries):old=reports.prepare(before,self.fid,'2026-12-06',self.server,mail_fixture.AT)
        with patch.dict(os.environ,{'MAM_TOAN_PROGRESS_READ_BATCH_V1':'1'}):new=reports.prepare(after,self.fid,'2026-12-06',self.server,mail_fixture.AT)
        def snapshot(path,identity):
            with api.connect(path)as db:return json.loads(db.execute('SELECT snapshot_json FROM mail_reports WHERE id=?',(identity,)).fetchone()[0])
        a,b=snapshot(before,old),snapshot(after,new);self.assertEqual(a,b);self.assertEqual(reports.render(a),reports.render(b));self.assertEqual(len(b['children']),children)
        self.assertTrue(all(len(c['exercises'])==n for c in b['children']));return after,new,b,ids
    def test_full_prepare_one_eligible_child(self):self.compare(children=1,n=50)
    def test_full_prepare_two_children_and_render(self):self.compare(children=2,n=50)
    def test_full_prepare_four_retained_children_stress_keeps_every_exercise(self):self.compare(children=4,n=10)
    def test_approved_snapshot_and_outbox_survive_new_facts_and_flag_rollback(self):
        path,identity,snapshot,ids=self.compare()
        with api.connect(path,True)as db:job=reports.approve(db,identity,self.admin,'QA approved',mail_fixture.AT)
        with api.connect(path)as db:old=dict(db.execute('SELECT *FROM mail_outbox WHERE id=?',(job,)).fetchone())
        with api.connect(path,True)as db:db.execute('UPDATE exam_attempts SET earned_points=0 WHERE student_id=?',(ids[0],))
        for flag in('0','1'):
            with patch.dict(os.environ,{'MAM_TOAN_PROGRESS_READ_BATCH_V1':flag}):self.assertEqual(reports.prepare(path,self.fid,'2026-12-06',self.server,mail_fixture.AT),identity)
            with api.connect(path,True)as db:self.assertEqual(reports.approve(db,identity,self.admin,'must not replace approved',mail_fixture.AT),job)
        with api.connect(path)as db:
            self.assertEqual(json.loads(db.execute('SELECT snapshot_json FROM mail_reports WHERE id=?',(identity,)).fetchone()[0]),snapshot)
            self.assertEqual(dict(db.execute('SELECT *FROM mail_outbox WHERE id=?',(job,)).fetchone()),old)
    def test_revoked_consent_blocks_approval_without_rewriting_snapshot(self):
        path,identity,snapshot,_=self.compare()
        with api.connect(path,True)as db:db.execute('UPDATE mail_recipients SET opted_in=0 WHERE family_id=?',(self.fid,))
        with self.assertRaises(api.APIError):
            with api.connect(path,True)as db:reports.approve(db,identity,self.admin,'QA',mail_fixture.AT)
        with api.connect(path)as db:
            self.assertEqual(db.execute('SELECT count(*)FROM mail_outbox').fetchone()[0],0)
            self.assertEqual(json.loads(db.execute('SELECT snapshot_json FROM mail_reports WHERE id=?',(identity,)).fetchone()[0]),snapshot)
    def test_sunday_vietnam_boundaries_filter_before_metadata(self):
        ids=self.populate(n=4)
        with api.connect(self.path,True)as db:
            for eid,stamp in zip(range(10001,10005),('2026-12-05T16:59:59Z','2026-12-05T17:00:00Z','2026-12-12T16:59:59Z','2026-12-12T17:00:00Z')):db.execute('UPDATE exam_attempts SET submitted_at=?WHERE id=?',(stamp,eid))
        with patch.dict(os.environ,{'MAM_TOAN_PROGRESS_READ_BATCH_V1':'1'}):identity=reports.prepare(self.path,self.fid,'2026-12-06',self.server,mail_fixture.AT)
        with api.connect(self.path)as db:snapshot=json.loads(db.execute('SELECT snapshot_json FROM mail_reports WHERE id=?',(identity,)).fetchone()[0])
        self.assertEqual([len(c['exercises'])for c in snapshot['children']],[2,4])

class ProgressCachedSchoolTests(unittest.TestCase):
    setUpClass=classmethod(school_fixture.LegacySchoolHistoryTests.setUpClass.__func__)
    tearDownClass=classmethod(school_fixture.LegacySchoolHistoryTests.tearDownClass.__func__)
    student=school_fixture.LegacySchoolHistoryTests.student
    legacy=school_fixture.LegacySchoolHistoryTests.legacy
    def test_two_retained_school_attempts_keep_cached_ai_and_answers(self):
        client,sid,identity,_=self.legacy(submitted=False)
        first=client.call('school-exams/attempts/'+identity)['exam']
        result=client.call('school-exams/attempts/'+identity+'/submit',{'answers':['{"answer":"0","explanation":"Bài trình bày QA để kiểm tra kết quả cũ trong báo cáo tuần."}'],'revision':first['revision']})['exam']
        with api.connect(self.path,True)as db:db.execute("UPDATE practice_ai_jobs SET state='done',result_json=?WHERE id=?",(api.packed({'score':6,'provider':'openai','status':'done','earnedPoints':'1.2','maxPoints':'2','summary':'Fake cached feedback'}),result['aiAssessment']['jobs'][0]['id']))
        retry=client.call('school-exams/attempts/'+identity+'/retake',{'requestKey':secrets.token_hex(12)})['exam'];client.call('school-exams/attempts/'+retry['attemptId']+'/submit',{'answers':[''],'revision':retry['revision']})
        handler=type('Handler',(),{'server':type('Server',(),{})()})()
        with api.connect(self.path)as db:
            before=[tuple(r)for r in db.execute('SELECT *FROM practice_ai_jobs')];answers=[tuple(r)for r in db.execute('SELECT snapshot,answers,submitted_at FROM school_exam_attempts')]
            expected=ORACLE.progress_entries(handler,db,sid)
            with patch.dict(os.environ,{'MAM_TOAN_PROGRESS_READ_BATCH_V1':'1'}),patch.object(ai,'paid',side_effect=AssertionError('No paid AI during progress')):actual=insights.progress_entries(handler,db,sid)
            self.assertEqual(actual,expected);self.assertEqual(before,[tuple(r)for r in db.execute('SELECT *FROM practice_ai_jobs')]);self.assertEqual(answers,[tuple(r)for r in db.execute('SELECT snapshot,answers,submitted_at FROM school_exam_attempts')])
            self.assertEqual(len(actual),2)
            cached=[json.loads(r['result_json'])for r in db.execute("SELECT result_json FROM practice_ai_jobs WHERE state='done'")]
            self.assertTrue(any(r['score']==6 for r in cached))

if __name__=='__main__':unittest.main()
