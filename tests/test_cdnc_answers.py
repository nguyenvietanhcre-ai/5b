import copy,json,unittest
from fractions import Fraction
from backend import answers,cdnc_answers as native,practice_assessment as assessment
from backend.practice_export import safe_question

def field(i,expected,kind='number',**extra):
    return {'input_id':i,'label':i,'input_type':kind,'expected_value':expected,'suffix_unit':'',**extra}

def rule(*groups):return {'nativeGroups':list(groups),'essay':True,'answer':'legacy-only'}

def group(i,inputs,weight=1,mode='ordered'):
    return {'group_id':i,'label':i,'inputs':inputs,'group_weight_ratio':weight,'match_mode':mode}

def submission(**values):return json.dumps(values,ensure_ascii=False)

class NativeAnswerTests(unittest.TestCase):
    def test_exact_numeric_fraction_and_mixed_formats(self):
        r=rule(group('a',[field('a','3/2')]))
        for v in ('1,5','1.50','1 1/2','6/4'):
            self.assertTrue(answers.matches(v,r),v)
        self.assertFalse(answers.matches('1.49',r));self.assertFalse(answers.matches('1.51',r))
        self.assertEqual(native.numeric('-1 1/2'),Fraction(-3,2))
        self.assertEqual(native.numeric('180 000'),180000)

    def test_units_expressions_and_invalid_numeric_rejected(self):
        r=rule(group('a',[field('a',2,suffix_unit='cm')]))
        for v in ('2 m','2 cm','1+1','2e0','NaN','Infinity','1/0','1,2,3'):
            self.assertFalse(answers.matches(v,r),v)

    def test_each_named_group_has_own_weight_and_partial_credit(self):
        r=rule(group('a',[field('a',10)],'.25'),group('b',[field('b',20)],'.75'))
        self.assertEqual(native.score_ratio(submission(a='10',b='19'),r),Fraction(1,4))
        self.assertEqual(native.score_ratio(submission(a='20',b='10'),r),0)
        self.assertTrue(answers.matches(submission(a='10',b='20'),r))

    def test_compound_time_all_components_and_bounds(self):
        r=rule(group('time',[field('h',8,suffix_unit='giờ',min=0),field('m',20,suffix_unit='phút',min=0,max=59)]))
        self.assertTrue(answers.matches(submission(h='8',m='20'),r))
        for values in ({'h':'7','m':'80'},{'h':'8','m':''},{'h':'20','m':'8'}):
            self.assertEqual(native.score_ratio(json.dumps(values),r),0)

    def test_unordered_matches_multiset_not_duplicate_or_wrong_units(self):
        r=rule(group('set',[field('a',1),field('b',2)],mode='unordered'))
        self.assertTrue(answers.matches(submission(a='2',b='1'),r))
        r['nativeGroups'][0]['match_mode']='unordered_set'
        self.assertTrue(answers.matches(submission(a='2',b='1'),r))
        self.assertFalse(answers.matches(submission(a='1',b='1'),r))
        bad=copy.deepcopy(r);bad['nativeGroups'][0]['inputs'][1]['suffix_unit']='m'
        self.assertFalse(answers.matches(submission(a='2',b='1'),bad))

    def test_select_not_defaulted_and_literal_choice_required(self):
        r=rule(group('yes',[field('a','Không thể','select',options=['Có thể','Không thể'])]))
        self.assertFalse(answers.matches('',r));self.assertFalse(answers.matches('false',r))
        self.assertTrue(answers.matches('Không thể',r))

    def test_submission_tamper_duplicate_and_shape(self):
        r=rule(group('a',[field('a',1),field('b',2)]))
        for value in ('{"a":"1","a":"2","b":"2"}','{"a":"1","b":2}','{"a":"1","b":"2","expected_value":"1"}','["1","2"]'):
            self.assertFalse(answers.matches(value,r))
        self.assertEqual(native.values('{"a":"1"}',r['nativeGroups'],partial=True),{'a':'1','b':''})

    def test_legacy_rules_do_not_change(self):
        self.assertTrue(answers.matches('2;1',{'answer':'1;2','answerKind':'unordered'}))
        self.assertFalse(answers.matches('2;1',{'answer':'1;2','answerKind':'ordered'}))
        self.assertEqual(assessment.main_rule({'essay':True},'typed'),'essay')
        self.assertEqual(assessment.main_rule({'answerKind':'text'},'typed'),'typed')

    def test_school_native_explanation_is_preserved_for_ai(self):
        r=rule(group('a',[field('a',13)]))
        correct,text=assessment.school_answer_state({'nativeGroups':r['nativeGroups']},'{"a":"12","explanation":"8 + 5 = 12"}')
        self.assertFalse(correct);self.assertEqual(text,'8 + 5 = 12')

    def test_lookup_does_not_leak_reference_or_solution_assets(self):
        payload={'provider':'main','revision':1,'grade':5,'topicTitle':'Test','text':'Question','prompt':[{'type':'media','sha256':'prompt'}],'responseMode':'typed','options':[],
                 'answerFields':[{'id':'a','kind':'number','unit':'cm'}],'answerGroups':[{'group_id':'a'}],'answer':'private','steps':['private'],
                 'thinking':[],'lesson':{'sections':[]},'nativeSummary':'private-summary','assets':{'prompt':{'data':'public-image'},'solution':{'data':'private-image'}}}
        public=safe_question(payload,'5B-test')
        self.assertNotIn('answer',public);self.assertNotIn('nativeSummary',public);self.assertNotIn('lesson',public)
        self.assertEqual(set(public['assets']),{'prompt'})
        self.assertIn('solution',safe_question(payload,'5B-test',True)['assets'])

    def test_rubric_uses_native_group_weights_and_prompt_images(self):
        r=rule(group('a',[field('a',10)],'.25'),group('b',[field('b',20)],'.75'))
        q={'id':'source','problem':'Calculate','steps':['Source solution'],'gradingRule':r,'nativeDiagrams':[{'dataUrl':'data:image/png;base64,AA=='}]}
        rubric=assessment.rubric(q)
        self.assertEqual([x['points']for x in rubric['rubric']],[2.5,7.5])
        self.assertEqual(rubric['contextImages'],['data:image/png;base64,AA=='])
        self.assertIn('teacher-review-pending',rubric['review'])

if __name__=='__main__':unittest.main()
