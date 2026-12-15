import random,unittest
from backend import cdnc_school as school

class CdncSchoolTests(unittest.TestCase):
 def test_flexible_slot_does_not_starve_rare_slot(self):
  for seed in range(20):
   chosen=school.match_slots({1:[11,12],2:[11]},random.Random(seed))
   self.assertEqual(chosen,{1:12,2:11})
 def test_shared_candidates_cannot_duplicate_question(self):
  self.assertIsNone(school.match_slots({1:[11],2:[11]}))
 def test_empty_slot_blocks_entire_exam(self):
  self.assertIsNone(school.match_slots({1:[11,12],2:[]}))
 def test_blueprint_rubric_contracts_and_points(self):
  b,r,h=school.configuration();self.assertEqual(len(b['blueprints']),10)
  self.assertEqual(len(h),64)
  for bp in b['blueprints']:
   rub=next(x for x in r['rubrics']if x['school_code']==bp['school_code']);rules={x['rule_id']:x for x in rub['scoring_rules']}
   self.assertEqual(len(bp['slots']),bp['total_questions']);points=0
   for slot in bp['slots']:
    rule=rules[slot['rule_id']];self.assertEqual(slot['type'],rule['type']);self.assertEqual(slot['part_id'],rule['part_id']);points+=rule['points_per_question']
   self.assertAlmostEqual(points,rub['max_score'])
 def test_unknown_school_rejected(self):
  with self.assertRaises(Exception):school.resolve_school('made-up-school')

class CdncSchoolNativeTests(unittest.TestCase):
 def setUp(self):
  import test_cdnc_bank as fixtures
  self.f=fixtures.CDNCBankTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
  from backend.cdnc_bank import import_bundle,candidate_ids
  with self.f.db:import_bundle(self.f.db,self.f.bundle())
  self.vid=candidate_ids(self.f.db,5)[0]
 def test_native_question_fields_and_group_grade(self):
  import json
  from backend import school_catalogue as catalog
  q=school.school_question(self.f.db,self.vid,1,2.5)
  self.assertTrue(q['isBankQuestion']);self.assertEqual(q['responseMode'],'essay')
  self.assertFalse(q['requiresExplanation'])
  from backend.practice_assessment import school_question as assessed
  self.assertFalse(any(f['kind']=='explanation'for f in assessed(q)['answerFields']))
  self.assertEqual(q['assessment']['maxPoints'],'2.5')
  self.assertEqual([s['key']for s in q['nativeLesson']['sections']],['thinking','key','detail'])
  expected={f['id']:str(f['expected'])for f in q['answerFields']}
  self.assertTrue(catalog.response_result(q,json.dumps(expected))[0])
  expected['explanation']='Cộng các nhóm rồi trừ phần chung.'
  self.assertTrue(catalog.response_result(q,json.dumps(expected))[0])
 def test_incomplete_blueprint_does_not_create_exam(self):
  before=self.f.db.execute('SELECT count(*)FROM school_exam_attempts').fetchone()[0]
  with self.assertRaisesRegex(Exception,'Chưa đủ câu'):school.build(self.f.db,'CG',None)
  self.assertEqual(before,self.f.db.execute('SELECT count(*)FROM school_exam_attempts').fetchone()[0])
 def test_build_uses_blueprint_slot_and_rubric_points(self):
  from unittest.mock import patch
  from backend.cdnc_bank import info
  item=info(self.f.db,self.vid)
  blueprint={'school_code':'CG','school_name':'Trường QA','total_questions':1,'duration_minutes':37,'slots':[{'pos':1,'slot_id':'s1','rule_id':'r1','part_id':'p1','type':item['questionType'],'sub_topics':[item['topicKey']],'level':item['practiceLevel']}]}
  rubric={'school_code':'CG','max_score':2.5,'scoring_rules':[{'rule_id':'r1','part_id':'p1','type':item['questionType'],'points_per_question':2.5}]}
  with patch.object(school,'configuration',return_value=({'blueprints':[blueprint]},{'rubrics':[rubric]},'pinned-config')):
   paper=school.build(self.f.db,'CG',None)
  self.assertEqual(paper['duration'],37);self.assertEqual(paper['maxScore'],2.5)
  self.assertEqual(paper['questions'][0]['sourceVersionId'],self.vid)
  self.assertEqual(paper['questions'][0]['maxPoints'],'2.5')
  self.assertEqual(paper['questions'][0]['slotId'],'s1')
  self.assertEqual(paper['source']['blueprintHash'],'pinned-config')
 def test_status_uses_one_verified_source_snapshot_for_all_schools(self):
  from unittest.mock import patch
  with patch.object(school,'candidate_infos',wraps=school.candidate_infos)as read:
   result=school.status(self.f.db,None)
  self.assertEqual(read.call_count,1);self.assertEqual(len(result['schools']),9);self.assertNotIn('AMS',{s['code']for s in result['schools']})
  self.assertEqual(result['questionCount'],1)

if __name__=='__main__':unittest.main()
