import json,secrets,unittest
from pathlib import Path
from unittest.mock import patch
import test_question_feedback as fixture
from backend import platform_api as api,practice_review as review,practice_history,school_exams,video_exercises,dictionary_videos,boss_core

class LearningReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):fixture.FeedbackTests.setUpClass();cls.base=fixture.FeedbackTests.base
    @classmethod
    def tearDownClass(cls):fixture.FeedbackTests.tearDownClass()
    setUp=fixture.FeedbackTests.setUp
    exam=fixture.FeedbackTests.exam
    report=fixture.FeedbackTests.report
    decision=fixture.FeedbackTests.decision
    balance=fixture.FeedbackTests.balance

    def test_retake_exact_paper_without_debit_despite_another_draft_and_retry(self):
        ref=self.exam();other=self.exam(submit=False);before=self.balance();body={'requestKey':secrets.token_hex(12)}
        created=self.client.call('exams/'+ref['attemptId']+'/retake',body)['exam']
        again=self.client.call('exams/'+ref['attemptId']+'/retake',body)['exam'];self.assertEqual(again['id'],created['id']);self.assertEqual(self.balance(),before)
        self.assertTrue(created.get('aiEligible'),'A retry preserves eligibility from the original paid source')
        with api.connect(self.path)as db:
            old=list(db.execute('SELECT position,question_version_id,options_json FROM exam_items WHERE exam_id=?',(ref['attemptId'],)))
            new=list(db.execute('SELECT position,question_version_id,options_json FROM exam_items WHERE exam_id=?',(created['id'],)))
            self.assertEqual([tuple(x)for x in old],[tuple(x)for x in new]);self.assertEqual(api.owned_attempt(db,self.session,other['attemptId'])['status'],'in_progress')

    def test_perfect_root_cannot_be_retried_from_an_older_low_score(self):
        ref=self.exam();retry=self.client.call('exams/'+ref['attemptId']+'/retake',{'requestKey':secrets.token_hex(12)})['exam']
        with api.connect(self.path,True)as db:
            a=api.owned_attempt(db,self.session,retry['id']);api.submit(db,a);db.execute('UPDATE exam_attempts SET earned_points=total_points WHERE exam_id=?',(retry['id'],))
        before=self.balance()
        with self.assertRaisesRegex(api.APIError,'Em đã làm đúng hết'):self.client.call('exams/'+ref['attemptId']+'/retake',{'requestKey':secrets.token_hex(12)})
        self.assertEqual(before,self.balance())

    def test_history_prioritizes_nonperfect_across_all_cursor_pages(self):
        for i in range(15):
            ref=self.exam('sgk')
            if i%3==0:
                with api.connect(self.path,True)as db:db.execute('UPDATE exam_attempts SET earned_points=total_points WHERE exam_id=?',(ref['attemptId'],))
        rows=[];cursor=''
        while True:
            with api.connect(self.path,True)as db:value=practice_history.page(db,self.session,'completed',cursor)
            rows.extend(value['items']);cursor=value['nextCursor']
            if not cursor:break
        self.assertEqual(len(rows),15);self.assertEqual(len({r['id']for r in rows}),15)
        self.assertEqual([r['perfect']for r in rows],[False]*10+[True]*5)

    def test_pending_history_uses_draft_progress_and_paused_clock(self):
        ref=self.exam(submit=False)
        with api.connect(self.path,True)as db:
            attempt=api.owned_attempt(db,self.session,ref['attemptId'])
            rule=json.loads(db.execute('SELECT v.grading_rule_json FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE i.exam_id=?AND i.position=1',(attempt['exam_id'],)).fetchone()[0])
            answer=api.packed({f['id']:'12'for f in rule['answerFields']})if rule.get('answerFields')else'12'
            db.execute('INSERT INTO exam_draft_answers(attempt_id,exam_id,position,answer,saved_at)VALUES(?,?,1,?,?)',(attempt['id'],attempt['exam_id'],answer,api.stamp()))
            value=practice_history.page(db,self.session,'pending')['items'][0]
        self.assertEqual(value['answeredCount'],1);self.assertEqual(value['totalQuestions'],1);self.assertEqual(value['runState'],'paused');self.assertGreater(value['remainingMs'],0)

    def test_video_source_not_ready_never_falls_back_to_paid_bank(self):
        before=self.balance();catalog={'videos':[{'id':'g5-qa-video','grade':5,'dictionaryTypeCode':'L5_CD01_D01','title':'QA'}]}
        with patch.object(dictionary_videos,'_permissions',return_value=(5,'VIP')),patch.object(dictionary_videos,'_root',return_value=Path('/qa')),patch.object(dictionary_videos,'_catalogue',return_value=catalog):
            with api.connect(self.path,True)as db:
                count=db.execute('SELECT count(*)FROM exams').fetchone()[0]
                with self.assertRaisesRegex(api.APIError,'Bài tập đang được bổ sung'):video_exercises.create(self.client,db,self.session,{'dictionaryVideo':'g5-qa-video','requestKey':secrets.token_hex(12)})
                self.assertEqual(count,db.execute('SELECT count(*)FROM exams').fetchone()[0])
        self.assertEqual(before,self.balance())

    def test_free_and_zero_have_no_followup_eligibility(self):
        from backend import question_feedback
        ref=self.exam('sgk')
        with api.connect(self.path)as db:
            with patch.object(question_feedback,'resolve',return_value={'topicKey':'CD01_01','level':'0','sourceKind':'native','sourceKey':'x','topicTitle':'QA','walletKind':None}):
                value=question_feedback.context(db,self.session,ref)
        self.assertFalse(value['practiceEligible']);self.assertFalse(value['canPractice'])
        with api.connect(self.path)as db:
            with patch.object(question_feedback,'resolve',return_value={'topicKey':'CD01_01','level':'+1','isFree':True,'sourceKind':'native','sourceKey':'x','topicTitle':'QA','walletKind':None}):
                value=question_feedback.context(db,self.session,ref)
        self.assertFalse(value['practiceEligible']);self.assertFalse(value['canPractice'])

    @unittest.skipUnless((Path(api.__file__).parent/'school-exam-data/catalogue-all.json').exists(), 'Private school papers require release QA.')
    def test_school_retry_exact_snapshot_no_wallet_debit_and_foreign_denied(self):
        with api.connect(self.path,True)as db:
            paper=school_exams.papers()[0];identity=secrets.token_hex(16)
            db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at)VALUES(?,?,?,?,?,?,?,?)',(identity,self.session['student_id'],secrets.token_hex(12),paper['id'],api.packed(paper),api.packed(['']*len(paper['questions'])),api.stamp(),'2099-01-01T00:00:00Z'))
            original=school_exams.visible(school_exams.owned(db,self.session['student_id'],identity),db)
        self.client.call('school-exams/attempts/'+original['attemptId']+'/submit',{'answers':['']*len(original['questions']),'revision':original['revision']})
        before=self.balance();body={'requestKey':secrets.token_hex(12)}
        retry=self.client.call('school-exams/attempts/'+original['attemptId']+'/retake',body)['exam'];again=self.client.call('school-exams/attempts/'+original['attemptId']+'/retake',body)['exam']
        self.assertEqual(retry['attemptId'],again['attemptId']);self.assertEqual(before,self.balance())
        alias={'requestKey':secrets.token_hex(12)}
        self.assertEqual(self.client.call('school-exams/attempts/'+original['attemptId']+'/retake',alias)['exam']['attemptId'],retry['attemptId'])
        self.client.call('school-exams/attempts/'+retry['attemptId']+'/submit',{'answers':['']*len(retry['questions']),'revision':retry['revision']})
        self.assertEqual(self.client.call('school-exams/attempts/'+original['attemptId']+'/retake',alias)['exam']['attemptId'],retry['attemptId'])
        with api.connect(self.path,True)as db:
            self.assertEqual(school_exams.owned(db,self.session['student_id'],original['attemptId'])['snapshot'],school_exams.owned(db,self.session['student_id'],retry['attemptId'])['snapshot'])
            with self.assertRaises(api.APIError):review.school_retake(db,{'student_id':-1},original['attemptId'],body)

    @unittest.skipUnless((Path(api.__file__).parent/'school-exam-data/catalogue-all.json').exists(), 'Private school papers require release QA.')
    def test_school_perfect_score_blocks_retry_without_creating_an_attempt(self):
        question={'id':'qa-perfect-one','label':'Câu 1','problem':'1 + 1 = ?','options':['2','3','4','5'],'answer':'2','method':'Cộng hai số.','steps':['1 + 1 = 2.'],'responseMode':'choice','grading':{'mode':'auto','expected':'2'}}
        paper={**school_exams.papers()[0],'id':'qa-perfect-paper','kind':'simulation','questions':[question]}
        identity=secrets.token_hex(16)
        with api.connect(self.path,True)as db:
            db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at,submitted_at)VALUES(?,?,?,?,?,?,?,?,?)',(identity,self.session['student_id'],secrets.token_hex(12),paper['id'],api.packed(paper),api.packed(['2']),api.stamp(),'2099-01-01T00:00:00Z',api.stamp()))
            value=school_exams.visible(school_exams.owned(db,self.session['student_id'],identity),db);self.assertEqual(value['reviewScore'],10)
            before=db.execute('SELECT count(*)FROM school_exam_attempts').fetchone()[0]
            with self.assertRaisesRegex(api.APIError,'Em đã làm đúng hết'):review.school_retake(db,self.session,identity,{'requestKey':secrets.token_hex(12)})
            self.assertEqual(db.execute('SELECT count(*)FROM school_exam_attempts').fetchone()[0],before)

    def test_boss_hp_transition_keeps_damage_and_closed_events(self):
        event={'id':'qa-boss-100','boss':'QA','day':'2026-12-14','slot':'qa-a','opens_at':1,'closes_at':9999999999}
        with api.connect(self.path,True)as db:
            boss_core.ensure_event(db,event,3,'qa');db.execute('UPDATE boss_events SET hp=2 WHERE id=?',(event['id'],))
            row=boss_core.ensure_event(db,event,100,'qa');self.assertEqual((row['max_hp'],row['hp']),(100,99));self.assertEqual(boss_core.ensure_event(db,event,100,'qa')['hp'],99)
            event={**event,'id':'qa-boss-closed','slot':'qa-b'};boss_core.ensure_event(db,event,3,'qa');db.execute("UPDATE boss_events SET hp=0,status='defeated' WHERE id=?",(event['id'],));row=boss_core.ensure_event(db,event,100,'qa');self.assertEqual((row['hp'],row['status']),(0,'defeated'))
