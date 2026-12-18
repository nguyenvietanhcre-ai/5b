"""AI submit preflight skips private references only when there is no work."""
import base64,hashlib,io,json,secrets,sqlite3,time,unittest
from unittest.mock import patch
from PIL import Image
import test_submit_cdnc as fixture
from backend import platform_api as api,practice_ai as ai,cdnc_bank

REFERENCE_SHA256='c753165217112eef91eb1223b99ffe6de7af9dfd4c534c4ebcf6039a3eee963a'
REFERENCE=r'''def main_enqueue(db,attempt):
 if not wallet_eligible(db,'main',attempt['id'],attempt['student_id']):return
 qs=main_questions(db,attempt)
 if not any(q['responseMode']=='essay'for q in qs):return
 from .wallet_essay_uploads import metadata
 files=[{**f,'position':f['position']-1,'id':'main:'+f['id']}for f in metadata(db,attempt['id'])]
 explanations={str(r['position']):r['explanation']for r in db.execute('SELECT position,explanation FROM practice_essay_drafts WHERE attempt_id=?',(attempt['id'],))}
 answers={str(r['position']):r['answer']for r in db.execute('SELECT position,answer FROM exam_draft_answers WHERE attempt_id=?',(attempt['id'],))}
 for index,q in enumerate(qs):
  if q['responseMode']!='essay':continue
  answer=answers.get(q['id'],'');text=explanations.get(q['id'],'').strip();has_files=any(f['position']==index for f in files)
  if assessment.answer_correct(q['gradingRule'],answer)or not text and not has_files:
   q['responseMode']='typed';continue
  answers[q['id']]=('Đáp số: '+answer+'\n'if assessment.has_final_answer(q['gradingRule'])else'')+'Trình bày cách giải:\n'+text
 enqueue(db,'main',attempt['id'],attempt['student_id'],qs,answers,files)
'''


def reference():
    if hashlib.sha256(REFERENCE.encode()).hexdigest()!=REFERENCE_SHA256:
        raise AssertionError('Frozen preflight baseline changed')
    namespace=dict(vars(ai));exec(compile(REFERENCE,'frozen-preflight-main_enqueue','exec'),namespace)
    return namespace['main_enqueue']


class SubmitAIPreflightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.SubmitCDNCParityTests.setUpClass.__func__(cls)
        # Import a sealed next revision with real prompt/solution PNGs so the
        # preserved private AI context is exercised, including the image roles.
        bundle=cls.root/'ai-images';bundle.mkdir()
        questions=json.loads((cls.root/'bundle/questions.json').read_text(encoding='utf-8'))
        for question in questions:
            question.update(image_file='Prompt.png',solution_image_file='Solution.png')
        for name,color in [('Prompt.png','green'),('Solution.png','white')]:
            data=io.BytesIO();Image.new('RGB',(8,8),color).save(data,format='PNG');(bundle/name).write_bytes(data.getvalue())
        (bundle/'questions.json').write_text(json.dumps(questions,ensure_ascii=False),encoding='utf-8')
        (bundle/'index.json').write_bytes((cls.root/'bundle/index.json').read_bytes())
        manifest=json.loads((cls.root/'bundle/manifest.json').read_text(encoding='utf-8'))
        manifest['batchId']='qa-native-ai-preflight-images'
        manifest['files']=[{'path':p.name,'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}for p in bundle.iterdir()]
        (bundle/'manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
        with api.connect(cls.path,True)as db:cdnc_bank.import_bundle(db,bundle)
        cls.image=(bundle/'Prompt.png').read_bytes()

    @classmethod
    def tearDownClass(cls):fixture.SubmitCDNCParityTests.tearDownClass.__func__(cls)

    def student(self):
        client,sid=fixture.SubmitCDNCParityTests.student(self)
        with api.connect(self.path,True)as db:
            db.execute("UPDATE accounts SET vip_expires_at='2099-01-01T00:00:00Z' WHERE id=(SELECT account_id FROM students WHERE id=?)",(sid,))
        return client,sid
    exam=fixture.SubmitCDNCParityTests.exam
    snapshot=fixture.SubmitCDNCParityTests.snapshot

    def essay_position(self,db,shown):
        return db.execute("SELECT i.position FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE i.exam_id=?AND json_extract(v.grading_rule_json,'$.essay')=1",(shown['id'],)).fetchone()[0]

    def explanation(self,shown,text):
        with api.connect(self.path,True)as db:
            attempt=db.execute('SELECT id FROM exam_attempts WHERE exam_id=?',(shown['id'],)).fetchone()[0]
            db.execute('INSERT INTO practice_essay_drafts VALUES(?,?,?,?)',(attempt,self.essay_position(db,shown),text,api.stamp()))

    def upload(self,client,shown,remove=False):
        with api.connect(self.path)as db:position=self.essay_position(db,shown)
        revision=client.call('exams/'+shown['id'])['exam']['revision']
        result=client.call('practice-ai/exams/'+shown['id']+'/files',{'position':position,'filename':'answer.png','mime':'image/png','data':base64.b64encode(self.image).decode(),'revision':revision,'requestKey':secrets.token_hex(12)})['exam']
        if remove:
            with api.connect(self.path)as db:
                identity=db.execute('SELECT id FROM practice_essay_attachments WHERE attempt_id=(SELECT id FROM exam_attempts WHERE exam_id=?)',(shown['id'],)).fetchone()[0]
            client.call('practice-ai/exams/'+shown['id']+'/files/'+identity+'/remove',{'revision':result['revision']})

    def compare(self,sid,shown,*,skip):
        old=reference();instant=api.now();epoch=time.time()
        with patch.object(api,'now',return_value=instant),patch('time.time',return_value=epoch),api.connect(self.path,True)as db:
            attempt=api.owned_attempt(db,{'student_id':sid},int(shown['id']))
            db.execute('SAVEPOINT original_enqueue')
            with patch.object(ai,'main_enqueue',side_effect=old):api.submit(db,attempt)
            before=self.snapshot(db,attempt)
            db.execute('ROLLBACK TO original_enqueue');db.execute('RELEASE original_enqueue')
            if skip:
                with patch.object(ai,'main_questions',side_effect=AssertionError('No-work submit must not build private references'))as questions:
                    api.submit(db,attempt)
                questions.assert_not_called()
            else:
                with patch.object(ai,'main_questions',wraps=ai.main_questions)as questions:api.submit(db,attempt)
                self.assertEqual(questions.call_count,1)
            after=self.snapshot(db,attempt)
            # The approved AI policy adds jobs even for a correct final answer.
            # The saved answers, clock, wallet spends and auto-score remain identical.
            self.assertEqual({k:v for k,v in after.items()if k!='jobs'},{k:v for k,v in before.items()if k!='jobs'})
            api.submit(db,api.owned_attempt(db,{'student_id':sid},int(shown['id'])))
            self.assertEqual(self.snapshot(db,attempt),after)
        return after

    def test_no_explanation_or_files_skips_reference_build_for_correct_wrong_blank_and_whitespace(self):
        cases=[('blank',None,None),('whitespace-answer',' \t\n',None),('whitespace-explanation',None,' \t\n')]
        for label,answer,text in cases:
            with self.subTest(label=label):
                client,sid,shown=self.exam(answer)
                if text is not None:self.explanation(shown,text)
                state=self.compare(sid,shown,skip=True);self.assertEqual(state['jobs'],[])

    def test_nonblank_explanation_preserves_exact_native_context_and_enqueue_decision(self):
        for answer,count in [('{"a":"10","b":"19"}',1),('{"a":"10","b":"20"}',1)]:
            with self.subTest(expectedJobs=count):
                client,sid,shown=self.exam(answer);self.explanation(shown,'Em trình bày cách cộng từng cặp số.')
                state=self.compare(sid,shown,skip=False);self.assertEqual(len(state['jobs']),count)
                if count:
                    private=json.loads(state['jobs'][0][5])
                    self.assertEqual([image['referenceRole']for image in private['question']['nativeDiagrams']],['prompt','solution'])
                    self.assertEqual(len(private['rubric']['contextImages']),2)

    def test_real_uploaded_files_preserve_exact_native_context_and_enqueue_decision(self):
        for answer,count in [('{"a":"10","b":"19"}',1),('{"a":"10","b":"20"}',1),(None,1)]:
            with self.subTest(expectedJobs=count,blank=answer is None):
                client,sid,shown=self.exam(answer);self.upload(client,shown)
                state=self.compare(sid,shown,skip=False);self.assertEqual(len(state['jobs']),count)
                if count:
                    private=json.loads(state['jobs'][0][5]);self.assertEqual(len(private['files']),1)
                    self.assertTrue(private['files'][0].startswith('main:'))

    def test_removed_file_is_no_work_and_does_not_build_private_references(self):
        client,sid,shown=self.exam(None);self.upload(client,shown,remove=True)
        state=self.compare(sid,shown,skip=True);self.assertEqual(state['jobs'],[])

    def test_wallet_authorization_still_precedes_preflight(self):
        client,sid,shown=self.exam('{"a":"10","b":"19"}')
        with api.connect(self.path,True)as db:
            attempt=api.owned_attempt(db,{'student_id':sid},int(shown['id']));before=self.snapshot(db,attempt)
            with patch.object(ai,'wallet_eligible',return_value=False),patch.object(ai,'main_questions',side_effect=AssertionError('Ineligible')):
                ai.main_enqueue(db,attempt)
            self.assertEqual(self.snapshot(db,attempt),before)

    def test_positive_enqueue_failure_rolls_back_exam_clock_and_job_together(self):
        client,sid,shown=self.exam('{"a":"10","b":"19"}');self.explanation(shown,'Em cộng lần lượt hai cặp số.')
        with api.connect(self.path)as db:
            attempt=api.owned_attempt(db,{'student_id':sid},int(shown['id']));before=self.snapshot(db,attempt)
        original=ai.enqueue
        def enqueue_then_fail(*args,**kwargs):
            original(*args,**kwargs);raise sqlite3.OperationalError('Simulated post-enqueue transaction failure')
        with self.assertRaises(sqlite3.OperationalError),patch.object(ai,'enqueue',side_effect=enqueue_then_fail),api.connect(self.path,True)as db:
            api.submit(db,api.owned_attempt(db,{'student_id':sid},int(shown['id'])))
        with api.connect(self.path)as db:self.assertEqual(self.snapshot(db,attempt),before)


if __name__=='__main__':unittest.main()
