"""Source/matrix policy and immutable cached-AI review, with synthetic data only."""
import copy,json,unittest
from decimal import Decimal
from unittest.mock import patch
from backend import matrix_scoring as matrix,practice_assessment as assessment,practice_ai as ai

def rule(positions,kind,points,parts=None):
    value={'questions':positions,'type':kind,'points_per_question':points,'rule_id':kind+positions,'part_id':kind}
    if parts is not None:value['sub_question_weights']=parts
    return value

def question(index,kind='short',parts=1,difficulty=2,maximum=None,group=None):
    return {'id':'synthetic-'+str(index),'originalPosition':index,'difficulty':difficulty,'source':{'excerptGroup':group or index},
        'assessment':{'classification':kind,'maxPoints':maximum},
        'answerFields':[{'id':'part'+str(i),'kind':'short'}for i in range(parts)]}

def paper(questions,rules,maximum=10,kind='official'):
    return {'kind':kind,'questions':questions,'rubric':{'school_code':'QA','max_score':maximum,'scoring_rules':rules}}

class MatrixScoringTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.object(matrix,'_profiles',return_value={}).start()
        patch.object(assessment,'manifest',return_value={}).start()

    def test_source_points_win_even_when_matrix_differs(self):
        p=paper([question(1,maximum='3'),question(2,maximum='7')],[rule('1-2','FILL',5)])
        original=copy.deepcopy(p);result=matrix.apply(p)
        self.assertEqual([q['assessment']['maxPoints']for q in result['questions']],['3','7'])
        self.assertEqual(result['scorePolicy']['basis'],'saved-points');self.assertEqual(p['questions'],original['questions'])

    def test_null_snapshot_weight_does_not_hide_explicit_source_weight(self):
        with patch.object(assessment,'manifest',return_value={'q':{'maxPoints':'.75'}}):
            self.assertEqual(assessment.metadata({'id':'q','maxPoints':None})['maxPoints'],'0.75')

    def test_cau_giay_subparts_and_partial_explicit_source(self):
        qs=[question(i,maximum='.75')for i in range(1,9)]
        qs +=[question(9,'essay',group=9),question(10,'essay',group=9),question(11,'essay',group=10),question(12,'essay',group=10)]
        p=paper(qs,[rule('1-8','FILL',.75),rule('9-10','ESSAY',2,[1,1])]);result=matrix.apply(p)
        self.assertEqual(result['scorePolicy']['state'],'ready')
        self.assertEqual([Decimal(q['assessment']['maxPoints'])for q in qs[-4:]],[Decimal(1)]*4)
        self.assertEqual(Decimal(result['scorePolicy']['maximum']),Decimal(10))

    def test_ams_easy_single_parts_one_and_two_part_essay_two(self):
        qs=[question(i)for i in range(1,13)]+[question(13,'essay'),question(14,'essay'),question(15,'essay',parts=2,difficulty=3)]
        matrix.apply(paper(qs,[rule('1-12','FILL',.5),rule('13','ESSAY',1),rule('14-15','ESSAY',1.5)]))
        self.assertEqual([Decimal(q['assessment']['maxPoints'])for q in qs[-3:]],[Decimal(1),Decimal(1),Decimal(2)])

    def test_harder_single_essay_gets_remaining_whole_point(self):
        qs=[question(1),question(2,'essay',difficulty=4),question(3,'essay',difficulty=2)]
        matrix.apply(paper(qs,[rule('1','FILL',7),rule('2-3','ESSAY',1.5)]))
        self.assertEqual([Decimal(q['assessment']['maxPoints'])for q in qs],[Decimal(7),Decimal(2),Decimal(1)])

    def test_pinned_school_export_keeps_native_twenty_point_matrix(self):
        qs=[question(1),question(2,'essay')]
        result=matrix.apply(paper(qs,[rule('1','FILL',15),rule('2','ESSAY',5)],20,kind='simulation'))
        self.assertEqual(result['scorePolicy']['maximum'],'20')
        for q in qs:q['correct']=True
        self.assertEqual(matrix.total(qs),10)

    def test_easy_two_part_essay_can_be_one_point(self):
        qs=[question(i)for i in range(1,15)]+[question(15,'essay',parts=2,difficulty=2),question(16,'essay',difficulty=4)]
        result=matrix.apply(paper(qs,[rule('1-14','FILL',.5),rule('15-16','ESSAY',1.5)]))
        self.assertEqual(result['scorePolicy']['state'],'ready')
        self.assertEqual([Decimal(q['assessment']['maxPoints'])for q in qs[-2:]],[Decimal(1),Decimal(2)])

    def test_historical_form_can_infer_a_different_essay_budget(self):
        qs=[question(i)for i in range(1,7)]+[question(i,'essay')for i in range(7,12)]
        result=matrix.apply(paper(qs,[rule('1-12','FILL',.5),rule('13','ESSAY',1),rule('14-15','ESSAY',1.5)]))
        self.assertEqual(result['scorePolicy']['state'],'ready');self.assertEqual(Decimal(result['scorePolicy']['maximum']),10)
        self.assertTrue(all(Decimal(q['assessment']['maxPoints'])in(1,2)for q in qs[6:]))

    def test_missing_school_matrix_stays_explicit(self):
        result=matrix.apply({'kind':'official','school':'not-a-school','questions':[question(1)]})
        self.assertEqual(result['scorePolicy']['state'],'missing');self.assertIsNone(result['questions'][0]['assessment']['maxPoints'])

    def test_malformed_matrix_and_unmatched_source_parts_never_crash(self):
        result=matrix.apply(paper([question(1)],[rule('1','FILL',5),rule('1','FILL',5)]))
        self.assertEqual(result['scorePolicy']['reason'],'matrix-positions')
        self.assertEqual(matrix._positions('1; DROP TABLE x'),[])

    def test_finite_decimal_allocation_sums_to_section_exactly(self):
        result=matrix._split(Decimal(6),[Decimal(1)]*7)
        self.assertEqual(sum(result),Decimal(6));self.assertEqual(result[0],Decimal('.857143'))

class CachedAIReviewTests(unittest.TestCase):
    def attach(self,score=6,state='done',maximum='1',extra=None):
        row={'id':'cached-job','position':1,'question_id':'q2','provider':'school','attempt_id':'attempt','student_id':1,
            'state':state,'generation':1,'updated_at':'2026-12-22T00:00:00Z','result_json':json.dumps({'score':score,'summary':'Nhận xét được giữ.'}),
            'snapshot_json':json.dumps({'assessment':{'maxPoints':None}}),'error_json':None,'transcript_json':None}
        class DB:
            def execute(self,*_):return self
            def fetchone(self):return {'student_id':1}
        result={'questions':[{'correct':True,'assessment':{'maxPoints':'9'}},{'correct':None,'assessment':{'maxPoints':maximum}}]}
        if extra is not None:result['questions'].append(extra)
        before=copy.deepcopy(row)
        with patch.object(ai,'eligible',return_value=True),patch.object(ai,'jobs',return_value=[row]),patch.object(ai,'paid',side_effect=AssertionError('No provider call')):
            ai.attach(DB(),'school','attempt',result,student_id=1)
        self.assertEqual(row,before)
        return result

    def test_old_unknown_job_uses_matrix_without_regrade_or_mutation(self):
        result=self.attach();a=result['aiAssessment']
        self.assertEqual(a['finalScore'],'9.6');self.assertEqual(a['normalizedScore'],9.6)
        self.assertEqual(result['questions'][1]['aiFeedback']['result']['earnedPoints'],'0.6')
        self.assertEqual(a['jobs'][0]['result']['summary'],'Nhận xét được giữ.')

    def test_zero_valid_and_pending_or_invalid_scores_are_not_final(self):
        self.assertEqual(self.attach(0)['aiAssessment']['normalizedScore'],9)
        for score,state in [(6,'queued'),(6,'confirm'),(6,'needs_review'),(None,'done'),(True,'done'),('6','done'),(float('nan'),'done'),(11,'done')]:
            with self.subTest(score=score,state=state):self.assertIsNone(self.attach(score,state)['aiAssessment']['finalScore'])

    def test_ungraded_question_blocks_total_instead_of_counting_zero(self):
        self.assertIsNone(self.attach(extra={'correct':None,'assessment':{'maxPoints':'2'}})['aiAssessment']['finalScore'])

    def test_unknown_weight_is_not_replaced_by_an_equal_weight(self):
        self.assertEqual(self.attach(maximum=None)['aiAssessment']['weightStatus'],'unverified')
        self.assertIsNone(self.attach(maximum=None)['aiAssessment']['normalizedScore'])

    def test_twenty_and_hundred_point_scales_normalize_to_ten(self):
        for maximum in ('11','91'):
            result=self.attach(10,maximum=maximum)
            self.assertEqual(result['aiAssessment']['normalizedScore'],10)

if __name__=='__main__':unittest.main()
