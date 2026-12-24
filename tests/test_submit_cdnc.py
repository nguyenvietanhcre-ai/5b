"""Frozen CĐNC baseline vs bulk grading: real import, SQL state, clock and AI queue."""
import hashlib,json,secrets,time,unittest
from unittest.mock import patch
import test_cdnc_main_integration as fixture
from backend import platform_api as api,practice_ai,practice_exports

# The exact submit function from deployed CĐNC image72781, frozen before merge.
REFERENCE_SHA256='b84933c488a662b7fef045d7489ed482081b7644093aeb96434514f9e1b7cfd9'
REFERENCE=r'''def submit(db, attempt):
    if attempt['status'] == 'submitted':
        return
    from .practice_sessions import finish
    finish(db,'main',attempt['exam_id'])
    from .practice_ai import wallet_eligible
    weighted=wallet_eligible(db,'main',attempt['id'],attempt['student_id'])
    earned = 0;total = 0
    rows = db.execute('SELECT i.position,i.max_points,v.grading_rule_json,d.answer FROM exam_items i '
                       'JOIN question_versions v ON v.id=i.question_version_id LEFT JOIN exam_draft_answers d '
                       'ON d.attempt_id=? AND d.position=i.position WHERE i.exam_id=? ORDER BY i.position',
                       (attempt['id'],attempt['exam_id'])).fetchall()
    for row in rows:
        answer = row['answer'] or ''
        from .answers import matches, response_mode
        rule = json.loads(row['grading_rule_json'])
        from .practice_catalogue import item_pin
        pin=item_pin(db,attempt['exam_id'],row['position'])
        mode=pin['response_mode'] if pin else response_mode(rule,attempt['response_mode'])
        from .practice_assessment import main_rule
        mode=main_rule(rule,mode)
        from .practice_assessment import answer_correct
        correct = int(answer_correct(rule,answer)) if mode=='essay' else int(matches(answer, rule) if mode == 'typed' else answer == str(rule['answer']))
        from .practice_assessment import points
        maximum=float(points(rule.get('maxPoints',row['max_points']))or row['max_points'])if weighted else 1
        ratio=None
        if rule.get('nativeGroups'):
            from .cdnc_answers import score_ratio
            ratio=score_ratio(answer,rule)
            if weighted:maximum=float(points(row['max_points'])or row['max_points'])
        award=maximum*(float(ratio) if ratio is not None else correct)
        total+=maximum;earned+=award
        db.execute('INSERT INTO exam_answers VALUES (?,?,?,?,?)',
                   (attempt['id'],attempt['exam_id'],row['position'],packed({'answer':answer}),award))
    db.execute('UPDATE exam_attempts SET status=\'submitted\',submitted_at=?,earned_points=?,total_points=? WHERE id=?',
               (stamp(),earned,total,attempt['id']))
    from .practice_ai import main_enqueue
    main_enqueue(db,attempt)
'''


def reference():
    if hashlib.sha256(REFERENCE.encode()).hexdigest()!=REFERENCE_SHA256:
        raise AssertionError('Frozen CĐNC submit reference changed')
    namespace=dict(vars(api));exec(compile(REFERENCE,'frozen-cdnc-72781-submit','exec'),namespace)
    return namespace['submit']


class SubmitCDNCParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.iterations=patch.object(api,'ITERATIONS',1000);cls.iterations.start()
        cls.addClassCleanup(cls.iterations.stop)
        fixture.CDNCMainIntegration.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):fixture.CDNCMainIntegration.tearDownClass.__func__(cls)

    student=fixture.CDNCMainIntegration.student

    def exam(self,answer=None,explain=False):
        client,sid=self.student()
        shown=client.call('practice-exports',{'kind':'question_advanced','level':'+1','count':2,'topic':'CD04_02','requestKey':secrets.token_hex(10)})['exam']
        for question in shown['questions']:
            if answer is not None:client.call('exams/'+shown['id']+'/answers',{'position':int(question['id']),'answer':answer})
        if explain:
            with api.connect(self.path,True)as db:
                attempt=api.owned_attempt(db,{'student_id':sid},int(shown['id']))
                position=db.execute("SELECT i.position FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE i.exam_id=? AND json_extract(v.grading_rule_json,'$.essay')=1",(shown['id'],)).fetchone()[0]
                db.execute('INSERT INTO practice_essay_drafts VALUES(?,?,?,?)',(attempt['id'],position,'Em cộng từng cặp số rồi giữ đúng nhãn kết quả.',api.stamp()))
        return client,sid,shown

    def snapshot(self,db,attempt):
        result={
            'attempt':tuple(db.execute('SELECT status,submitted_at,earned_points,total_points FROM exam_attempts WHERE id=?',(attempt['id'],)).fetchone()),
            'answers':[tuple(r)for r in db.execute('SELECT position,response_json,awarded_points FROM exam_answers WHERE attempt_id=? ORDER BY position',(attempt['id'],))],
            'clock':tuple(db.execute("SELECT *FROM practice_sessions_v3 WHERE provider='main'AND attempt_key=?",(str(attempt['exam_id']),)).fetchone()),
            'jobs':[tuple(r)for r in db.execute('SELECT provider,attempt_id,student_id,position,question_id,snapshot_json,submission_text,state,generation,created_at,updated_at FROM practice_ai_jobs WHERE provider=\'main\'AND attempt_id=? ORDER BY position',(str(attempt['id']),))],
            'spends':[tuple(r)for r in db.execute('SELECT *FROM entitlement_spends_v1 WHERE student_id=? ORDER BY rowid',(attempt['student_id'],))],
        }
        return result

    def compare(self,client,sid,shown,*,writing_only=False):
        instant=api.now();epoch=time.time();old=reference()
        with patch.object(api,'now',return_value=instant),patch('time.time',return_value=epoch),api.connect(self.path,True)as db:
            attempt=api.owned_attempt(db,{'student_id':sid},int(shown['id']))
            db.execute('SAVEPOINT frozen_reference')
            old(db,attempt);before=self.snapshot(db,attempt)
            db.execute('ROLLBACK TO frozen_reference');db.execute('RELEASE frozen_reference')
            api.submit(db,attempt);after=self.snapshot(db,attempt)
            if writing_only:
                # The source reference stays frozen. Only new paid essay awards
                # intentionally stop using the proxy final answers.
                positions={row[3]+1 for row in before['jobs']}
                removed=sum(row[2]for row in before['answers']if row[0]in positions)
                before['attempt']=(*before['attempt'][:2],before['attempt'][2]-removed,before['attempt'][3])
                before['answers']=[(*row[:2],0)if row[0]in positions else row for row in before['answers']]
                self.assertEqual(db.execute('SELECT count(*) FROM main_submission_policy_v1 WHERE attempt_id=?',(attempt['id'],)).fetchone()[0],1)
            self.assertEqual(after,before)
            api.submit(db,api.owned_attempt(db,{'student_id':sid},int(shown['id'])))
            self.assertEqual(self.snapshot(db,attempt),after)
        return after

    def test_native_groups_full_partial_and_blank_have_exact_persisted_parity(self):
        for value,earned in [('{"a":"10","b":"20"}',2),('{"a":"10","b":"19"}',.5),('{"a":"9","b":"20"}',1.5),(None,0)]:
            with self.subTest(answerCase='blank'if value is None else value):
                client,sid,shown=self.exam(value);state=self.compare(client,sid,shown)
                self.assertEqual(state['attempt'][2:],(earned,2))
                self.assertEqual(len(state['answers']),2);self.assertEqual(len(state['jobs']),0)
                self.assertTrue(all(json.loads(row[1])['answer']==(value or'')for row in state['answers']))

    def test_wrong_native_essay_with_explanation_queues_once_in_same_transaction(self):
        client,sid,shown=self.exam('{"a":"10","b":"19"}',explain=True)
        with api.connect(self.path,True)as db:
            db.execute("UPDATE accounts SET vip_expires_at='2099-01-01T00:00:00Z' WHERE id=(SELECT account_id FROM students WHERE id=?)",(sid,))
        state=self.compare(client,sid,shown,writing_only=True)
        self.assertEqual(state['attempt'][2:],(.25,2));self.assertEqual(len(state['jobs']),1)
        snapshot=json.loads(state['jobs'][0][5]);self.assertTrue(snapshot['question']['gradingRule']['essay'])
        self.assertIn('5+5=10','\n'.join(snapshot['question']['steps']))
        self.assertEqual(state['jobs'][0][7],'queued')

    def test_free_correct_native_essay_with_explanation_keeps_automatic_score(self):
        client,sid,shown=self.exam('{"a":"10","b":"20"}',explain=True)
        state=self.compare(client,sid,shown);self.assertEqual(state['attempt'][2:],(2,2));self.assertEqual(state['jobs'],[])

    def test_cached_native_review_does_not_expose_answers_in_another_student_draft(self):
        from backend.practice_bootstrap import reader
        client,sid,shown=self.exam('{"a":"10","b":"20"}')
        self.compare(client,sid,shown)
        with reader(client)as db:
            review=api.exam_view(db,api.owned_attempt(db,{'student_id':sid},int(shown['id'])))
        self.assertTrue(all('nativeLesson'in question for question in review['questions']))
        other,other_sid,draft=self.exam()
        with reader(other)as db:
            fresh=api.exam_view(db,api.owned_attempt(db,{'student_id':other_sid},int(draft['id'])))
        for question in fresh['questions']:
            encoded=json.dumps(question,ensure_ascii=False)
            self.assertNotIn('expected_value',encoded);self.assertNotIn('"expected"',encoded)
            for private in ('answer','nativeLesson','nativeSummary','nativeSolutionDiagrams','earnedPoints'):
                self.assertNotIn(private,question)
        self.assertEqual(fresh['answers'],{})


if __name__=='__main__':unittest.main()
