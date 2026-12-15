import copy,json,unittest
from backend import cdnc_bank as bank,cdnc_variants as variants,cdnc_school as school

class ResponseVariantTests(unittest.TestCase):
    def setUp(self):
        import test_cdnc_bank
        self.f=test_cdnc_bank.CDNCBankTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.db=self.f.db
        with self.db:bank.import_bundle(self.db,self.f.bundle())
        self.core=bank.candidate_ids(self.db,5)[0];self.info=bank.info(self.db,self.core)
    def spec(self):
        return {'id':'fill-v1','type':'FILL','level':'+3+','status':'ready','review_note':'Preserve the exact source answer-only proxy.'}
    def test_append_is_immutable_idempotent_and_default_selection_is_core_counted(self):
        original=self.db.execute('SELECT * FROM question_versions WHERE id=?',(self.core,)).fetchone()
        with self.db:
            child=variants.append(self.db,self.core,self.spec())
            self.assertEqual(child,variants.append(self.db,self.core,self.spec()))
        self.assertEqual(tuple(original),tuple(self.db.execute('SELECT * FROM question_versions WHERE id=?',(self.core,)).fetchone()))
        self.assertEqual(bank.candidate_ids(self.db,5),[self.core])
        self.assertEqual(len(bank.candidate_metadata(self.db,5,all_variants=True)),2)
        from backend.practice_preparation import revision
        before_revision=revision(self.db)
        variants.set_default(self.db,self.info['sourceQuestionId'],child)
        self.assertNotEqual(before_revision,revision(self.db))
        self.assertEqual(bank.candidate_ids(self.db,5),[child])
        variants.set_default(self.db,self.info['sourceQuestionId'],self.core)
        self.assertEqual(bank.candidate_ids(self.db,5),[self.core])
        self.assertEqual(bank.info(self.db,child)['lesson'],self.info['lesson'])
        with self.assertRaises(Exception):self.db.execute('UPDATE cdnc_response_variants_v1 SET variant_id=\'other\'')
    def test_different_response_versions_cannot_repeat_the_same_core(self):
        self.assertIsNone(school.match_slots({1:[11],2:[12]},identities={11:'core-a',12:'core-a'}))
        chosen=school.match_slots({1:[11,13],2:[12]},identities={11:'core-a',12:'core-a',13:'core-b'})
        self.assertEqual(chosen,{1:13,2:12})
    def test_fill_preserves_groups_units_and_hides_answers_before_submission(self):
        child=variants.append(self.db,self.core,self.spec());value=bank.info(self.db,child)
        self.assertEqual(value['answerGroups'],self.info['answerGroups'])
        public={};bank.annotate(self.db,child,public)
        self.assertNotIn('expected',bank.packed(public));self.assertNotIn('nativeLesson',public)
        self.assertEqual(public['answerFields'][0]['unit'],'đồng')
        q=school.school_question(self.db,child,1,2)
        self.assertEqual(q['questionType'],'FILL');self.assertEqual(q['responseMode'],'typed');self.assertEqual(q['pdfLayout']['answer_lines'],0)
    def test_response_conversion_cannot_invent_level0_or_change_core_answer(self):
        bad=self.spec();bad['level']='0'
        with self.assertRaises(ValueError):variants.append(self.db,self.core,bad)
        bad=self.spec();bad['answer_groups']=copy.deepcopy(self.info['answerGroups']);bad['answer_groups'][0]['inputs'][0]['expected_value']=999
        with self.assertRaises(ValueError):variants.append(self.db,self.core,bad)
    def test_mcq_requires_complete_distinct_vectors_and_correct_core_answer(self):
        spec={'id':'mcq-v1','type':'MCQ','level':'+3+','status':'ready','review_note':'Reviewed test option vectors.','correct_option_id':'o1','options':[{'id':'o'+str(i+1),'text':str(v)+' đồng','values':[str(v)],'rationale':'Đối chiếu đúng đại lượng; sai khi bỏ bước cộng trừ.'}for i,v in enumerate([180000,149000,56000,31000])]}
        child=variants.append(self.db,self.core,spec);q=school.school_question(self.db,child,1,1)
        self.assertEqual(q['responseMode'],'choice');self.assertNotIn('answerFields',q)
        self.assertIn(q['answer'],q['options']);self.assertEqual(q['correctOptionId'],'o1')
        public={};bank.annotate(self.db,child,public);self.assertNotIn('rationale',bank.packed(public))
        bad=copy.deepcopy(spec);bad['options'][1]['values']=['180000']
        with self.assertRaises(ValueError):variants.append(self.db,self.core,bad)
    def test_progressive_tf_scores_and_blanks_use_pinned_rule(self):
        spec={'id':'tf-v1','type':'TRUE_FALSE','level':'+3+','status':'ready','review_note':'Four separately checked test statements.','statements':[{'id':str(i),'text':'Nhận định số '+str(i),'correct':i%2==0,'rationale':'Lập luận đối chiếu trực tiếp với các dữ kiện nguồn.'}for i in range(4)]}
        child=variants.append(self.db,self.core,spec)
        q=school.school_question(self.db,child,1,1,{'grading_mode':'auto_tf_progressive','points_per_question':1,'sub_rules':{'0_correct':0,'1_correct':0.1,'2_correct':0.25,'3_correct':0.5,'4_correct':1}})
        for count,want in enumerate([0,0.1,0.25,0.5,1]):
            answer={f['id']:str(f['expected'])if i<count else''for i,f in enumerate(q['answerFields'])}
            self.assertEqual(float(variants.school_points(q,json.dumps(answer))),want)
        self.assertEqual(variants.school_points(q,''),0)
    def test_authoring_view_lists_one_default_and_rejects_wrong_core(self):
        child=variants.append(self.db,self.core,self.spec());qid=self.db.execute('SELECT question_id FROM question_versions WHERE id=?',(self.core,)).fetchone()[0]
        view=variants.authoring_view(self.db,qid)
        self.assertEqual(view['availableResponseTypes'],['ESSAY','FILL']);self.assertEqual(view['defaultVersionId'],self.core)
        with self.assertRaises(ValueError):variants.set_default(self.db,'other-core',child)

    def test_invalid_core_pin_removes_all_response_versions_from_future_selection(self):
        child=variants.append(self.db,self.core,self.spec())
        self.db.execute("UPDATE question_versions SET prompt_json='[]'WHERE id=?",(self.core,))
        self.assertEqual(bank.candidate_metadata(self.db,5,all_variants=True),[])
        self.assertIsNone(bank.info(self.db,child))

class ResponseVariantFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_cdnc_main_integration import CDNCMainIntegration
        CDNCMainIntegration.setUpClass();cls.fixture=CDNCMainIntegration
        cls.path=CDNCMainIntegration.path;cls.server=CDNCMainIntegration.server
    @classmethod
    def tearDownClass(cls):cls.fixture.tearDownClass()
    def test_ordinary_export_pins_default_mcq_then_grades_it_after_default_changes(self):
        from backend import platform_api as api
        c,sid=self.fixture.student(self)
        with api.connect(self.path,True)as db:
            source=next(m for m in bank.candidate_metadata(db,5)if m['sourceQuestionId']=='qa-native-1');core=source['versionId']
            vectors=[['10','20'],['10','10'],['20','20'],['20','10']]
            spec={'id':'mcq-v1','type':'MCQ','level':'+1','status':'ready','review_note':'Reviewed complete two-part test vectors.','correct_option_id':'o1','options':[{'id':'o'+str(i+1),'text':'a: '+v[0]+' cm; b: '+v[1]+' cm','values':v,'rationale':'Đối chiếu hai phép cộng; không bỏ ý hoặc đảo nhãn kết quả.'}for i,v in enumerate(vectors)]}
            child=variants.append(db,core,spec);variants.set_default(db,source['sourceQuestionId'],child)
        import secrets
        exam=c.call('practice-exports',{'kind':'question_advanced','level':'+1','count':2,'topic':'CD04_02','requestKey':secrets.token_hex(10)})['exam']
        mcq=next(q for q in exam['questions']if q['responseMode']=='choice')
        self.assertEqual(len(mcq['options']),4);self.assertNotIn('answerFields',mcq);self.assertNotIn('answer',mcq)
        with api.connect(self.path,True)as db:
            rows=db.execute('SELECT i.position,v.grading_rule_json FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE i.exam_id=?ORDER BY i.position',(int(exam['id']),)).fetchall()
            answers={r['position']:json.loads(r['grading_rule_json'])['answer']for r in rows}
            variants.set_default(db,source['sourceQuestionId'],core)
        for pos,answer in answers.items():c.call('exams/'+exam['id']+'/answers',{'position':pos,'answer':answer})
        result=c.call('exams/'+exam['id']+'/submit',{})['exam']
        self.assertEqual(result['score'],10);self.assertEqual(next(q for q in result['questions']if q['responseMode']=='choice')['coreId'],source['sourceQuestionId'])
        with api.connect(self.path)as db:
            self.assertEqual(db.execute('SELECT sum(quantity)FROM entitlement_spends_v1 WHERE student_id=?',(sid,)).fetchone()[0],2)
            self.assertEqual(db.execute('SELECT count(*)FROM practice_ai_jobs WHERE student_id=?',(sid,)).fetchone()[0],0)

if __name__=='__main__':unittest.main()
