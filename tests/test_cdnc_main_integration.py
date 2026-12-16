import copy,hashlib,json,secrets,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from backend import database,platform_api as api,cdnc_bank,practice_exports,practice_ai
from backend.arena import Arena
from backend import entitlement_ledger as ledger
from test_platform_api import Client

class CDNCMainIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Path('work').mkdir(exist_ok=True)
        cls.temp=tempfile.TemporaryDirectory(dir=Path('work'));cls.root=Path(cls.temp.name);cls.path=cls.root/'qa.sqlite3'
        database.initialize(cls.path);api.seed_catalog(cls.path)
        q={'question_id':'qa-native-1','grade':5,'sub_topic_code':'CD04_02','question_type':'FILL','level':'+1','thinking_tag':None,'web_practice_mode':'auto_gradable',
           'stem_markdown':'Tính hai kết quả trong bài kiểm thử: 5 + 5 và 10 + 10.','image_file':None,'solution_markdown':'**Định hướng tư duy:** Thực hiện hai phép cộng.\n\n$5+5=10$.\n\n$10+10=20$.\n\n**Đáp số: 10; 20.**\n\n**Điểm mấu chốt:** Giữ đúng nhãn từng kết quả.',
           'answer_groups':[{'group_id':'A','label':'Ý a','match_mode':'ordered','group_weight_ratio':.25,'inputs':[{'input_id':'a','input_type':'number','label':'Ý a','expected_value':10,'suffix_unit':'cm','default_value':None}]},
                            {'group_id':'B','label':'Ý b','match_mode':'ordered','group_weight_ratio':.75,'inputs':[{'input_id':'b','input_type':'number','label':'Ý b','expected_value':20,'suffix_unit':'cm','default_value':None}]}],
           'pdf_layout':{'show_inline_box':False,'answer_lines':4,'require_drawing_box':False}}
        essay=copy.deepcopy(q);essay.update(question_id='qa-native-essay-2',question_type='ESSAY',web_practice_mode='short_answer_proxy',stem_markdown='Tính 5 + 5 và 10 + 10 rồi giải thích cách cộng.')
        bundle=cls.root/'bundle';bundle.mkdir();files=[]
        index={'samples':[{'original_id':q['question_id'],'family_id':'qa-shared-method','branch_id':'branch-a','active_core':True},
                          {'original_id':essay['question_id'],'family_id':'qa-shared-method','branch_id':'branch-b','active_core':True}]}
        for name,value in [('questions.json',[q,essay]),('index.json',index)]:
            data=json.dumps(value,ensure_ascii=False).encode();(bundle/name).write_bytes(data);files.append({'path':name,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()})
        manifest={'schemaVersion':1,'authorization':'user_authorized_import','independentTeacherReview':'pending','batchId':'qa-native-bank','files':files,
                  'topics':[{'code':'CD04_02','title':'Phương pháp khử','question_file':'questions.json','index_file':'index.json','question_count':2}]}
        (bundle/'manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
        with api.connect(cls.path,True)as db:cls.import_result=cdnc_bank.import_bundle(db,bundle)
        cls.server=SimpleNamespace(database_path=cls.path,review_upgrades=True,arena=Arena(),native_python_backend=True)
    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()
    def student(self):
        c=Client(self.server);c.call('auth/register',{'login':'native-'+secrets.token_hex(5),'password':secrets.token_urlsafe(14),'name':'QA','birthYear':api.academic()[0]-10})
        with api.connect(self.path,True)as db:
            session=api.read_session(c,db);sid=session['student_id'];ledger.grant(db,sid,'question_advanced','qa-grant:'+str(sid),5,api.stamp())
        return c,sid
    def test_import_pool_and_owned_public_fields(self):
        c,sid=self.student();body={'kind':'question_advanced','level':'+1','count':2,'topic':'CD04_02','requestKey':secrets.token_hex(10)}
        exam=c.call('practice-exports',body)['exam']
        self.assertEqual(len(exam['questions']),2)
        for q in exam['questions']:
            self.assertEqual([f['id']for f in q['answerFields']],['a','b'])
            public=json.dumps(q,ensure_ascii=False)
            self.assertNotIn('expected_value',public);self.assertNotIn('"expected"',public);self.assertNotIn('nativeLesson',q);self.assertNotIn('answer',q)
        self.assertEqual(c.call('practice-exports',body)['exam']['id'],exam['id'])
        with api.connect(self.path)as db:self.assertEqual(db.execute('SELECT sum(quantity)FROM entitlement_spends_v1 WHERE student_id=?',(sid,)).fetchone()[0],2)
    def test_native_partial_grading_draft_retry_and_private_review(self):
        c,sid=self.student();exam=c.call('practice-exports',{'kind':'question_advanced','level':'+1','count':2,'topic':'CD04_02','requestKey':secrets.token_hex(10)})['exam']
        for i in range(1,3):c.call('exams/'+exam['id']+'/answers',{'position':i,'answer':'{"a":"10","b":"19"}'})
        review=c.call('exams/'+exam['id']+'/submit',{})['exam']
        self.assertEqual(review['score'],2.5)
        for q in review['questions']:
            self.assertFalse(q['correct']);self.assertIn('nativeLesson',q);self.assertEqual(q['earnedPoints'],'0.25')
        again=c.call('exams/'+exam['id']+'/submit',{})['exam'];self.assertEqual(again['score'],2.5)
        with api.connect(self.path)as db:
            self.assertEqual(db.execute('SELECT count(*)FROM exam_answers WHERE attempt_id=(SELECT id FROM exam_attempts WHERE exam_id=?)',(exam['id'],)).fetchone()[0],2)
            self.assertEqual(db.execute('SELECT count(*)FROM practice_ai_jobs WHERE student_id=?',(sid,)).fetchone()[0],0)
    def test_native_tampered_answer_is_rejected_before_save(self):
        c,sid=self.student();exam=c.call('practice-exports',{'kind':'question_advanced','level':'+1','count':1,'topic':'CD04_02','requestKey':secrets.token_hex(10)})['exam']
        with self.assertRaises(api.APIError):c.call('exams/'+exam['id']+'/answers',{'position':1,'answer':'{"a":"10","b":"20","expected":"999"}'})
        with api.connect(self.path)as db:self.assertEqual(db.execute('SELECT count(*)FROM exam_draft_answers WHERE exam_id=?',(exam['id'],)).fetchone()[0],0)
    def test_ai_reference_uses_actual_essay_solution(self):
        c,sid=self.student();exam=c.call('practice-exports',{'kind':'question_advanced','level':'+1','count':2,'topic':'CD04_02','requestKey':secrets.token_hex(10)})['exam']
        with api.connect(self.path)as db:
            a=api.owned_attempt(db,api.read_session(c,db),int(exam['id']));questions=practice_ai.main_questions(db,a)
        essay=next(q for q in questions if q['responseMode']=='essay')
        self.assertIn('5+5=10','\n'.join(essay['steps']));self.assertTrue(essay['gradingRule']['essay'])
        self.assertIn('Giữ đúng nhãn','\n'.join(essay['steps']))
    def test_private_ai_reference_includes_source_key_and_solution_images(self):
        from backend import practice_assessment
        groups=[{'group_id':'a','group_weight_ratio':1,'inputs':[{'input_id':'a','input_type':'number','expected_value':10}]}]
        prompt='data:image/png;base64,cHJvbXB0';solutions=['data:image/png;base64,c29sdXRpb24'+str(i)for i in range(5)]
        source={'id':'source-private-qa','problem':'Tính 5 + 5.','nativeGroups':groups,'responseMode':'essay','steps':['Legacy detail'],
                'nativeLesson':{'sections':[{'key':'thinking','blocks':[{'type':'text','text':'Tách hai số hạng.'}]},{'key':'key','blocks':[{'type':'text','text':'Đủ hai số hạng bằng nhau.'}]},{'key':'detail','blocks':[{'type':'text','text':'5 + 5 = 10.'}]}]},
                'nativeDiagrams':[{'sha256':'prompt','src':prompt}],
                'nativeSolutionDiagrams':[{'sha256':'prompt','src':prompt}]+[{'sha256':'solution-'+str(i),'src':url}for i,url in enumerate(solutions)]}
        original=copy.deepcopy(source);private=practice_ai.native_reference(source)
        self.assertEqual(source,original)
        self.assertIn('Đủ hai số hạng bằng nhau.','\n'.join(private['steps']))
        self.assertEqual(len(private['nativeDiagrams']),6)
        self.assertEqual(private['nativeDiagrams'][1]['referenceRole'],'solution')
        rubric=practice_assessment.rubric(private)
        self.assertEqual(rubric['contextImages'],[prompt,*solutions[:3]])
        self.assertIn('Đủ hai số hạng bằng nhau.','\n'.join(rubric['detail']))
        self.assertIn('Đủ hai số hạng bằng nhau.','\n'.join(rubric['rubric'][0]['reference']))
    def test_inventory_general_count_tracks_native_pool_and_sgk_fallback(self):
        with api.connect(self.path)as db:
            self.assertEqual(len(practice_exports.pool(db,5,'exam_general')),2)
            self.assertEqual(practice_exports.inventory(db,5)['sourceCounts']['exam_general'],2)
            with patch('backend.cdnc_bank.candidate_ids',return_value=[]):
                expected=len(practice_exports.pool(db,5,'exam_general'))
                self.assertEqual(practice_exports.inventory(db,5)['sourceCounts']['exam_general'],expected)
    def test_incompatible_dictionary_source_remains_in_general_bank(self):
        self.assertIn('CD01_04',practice_exports.CDNC_DICTIONARY_EXCLUDED)
        from backend.practice_topics import matches
        self.assertFalse(matches(5,'CD01_04','CD01_04'))
        self.assertTrue(matches(5,'native:CD01_04','CD01_04'))
        self.assertTrue(matches(5,'group:CD01','CD01_04'))
        with api.connect(self.path)as db:
            self.assertEqual(len(practice_exports.pool(db,5,'question_advanced',topic='native:CD04_02')),2)
            self.assertEqual(len(practice_exports.pool(db,5,'question_advanced',topic='group:CD04')),2)
            self.assertEqual(len(practice_exports.pool(db,5,'exam_general')),2)
            self.assertEqual(len(cdnc_bank.candidate_ids(db,5)),2)
    def test_available_counts_deduplicate_source_identity_and_follow_allocated_history(self):
        from backend import learning_identity
        c,sid=self.student()
        with api.connect(self.path)as db:
            ids=practice_exports.pool(db,5,'question_advanced')
            entries=[cdnc_bank.info(db,vid)for vid in ids]
            self.assertEqual({q['familyId']for q in entries},{'qa-shared-method'})
            self.assertEqual({q['sourceIndexMetadata']['branch_id']for q in entries},{'branch-a','branch-b'})
            self.assertEqual(practice_exports.available_counts(db,5,sid)['kindCounts']['question_advanced']['topics']['CD04_02'],2)
            # Supply the identity service contract without depending on its
            # internal SQL/helper layout or editing immutable source revisions.
            original_keys_many=learning_identity.keys_many
            def shared_source(connection,versions):
                result=original_keys_many(connection,versions)
                for vid in ids:
                    if vid in result:result[vid]=frozenset(result[vid])|{'cdnc-source:shared-qa-revision-identity'}
                return result
            with patch.object(learning_identity,'keys_many',side_effect=shared_source):
                self.assertEqual(practice_exports.available_counts(db,5,sid)['kindCounts']['question_advanced']['topics']['CD04_02'],1)
                self.assertEqual(practice_exports.available_counts(db,5,sid)['levelCounts']['+1']['topics']['CD04_02'],1)
        c.call('practice-exports',{'kind':'question_advanced','level':'+1','count':1,'topic':'CD04_02','requestKey':secrets.token_hex(10)})
        with api.connect(self.path)as db:
            values=practice_exports.available_counts(db,5,sid)
            self.assertEqual(values['kindCounts']['question_advanced']['topics']['CD04_02'],1)
            self.assertEqual(values['levelCounts']['+1']['topics']['CD04_02'],1)

if __name__=='__main__':unittest.main()
