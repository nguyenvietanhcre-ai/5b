import copy,io,json,unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from backend import practice_assessment as a,school_catalogue as c,practice_ai as ai

class AnswerFlowTests(unittest.TestCase):
 def test_reasoning_only_ignores_correct_hidden_final_answer(self):
  q={'writingOnly':True,'answerFields':[{'id':'part1','kind':'short'},{'id':'explanation','kind':'explanation'}]}
  self.assertEqual(a.school_answer_state(q,json.dumps({'part1':'13','explanation':''})),(False,''))
  self.assertEqual(a.school_answer_state(q,json.dumps({'part1':'13','explanation':'Bài trình bày'})),(False,'Bài trình bày'))
  self.assertEqual(a.presentation_text(q,'13'),'')
 def test_format_scores_and_exact_recurring_weight(self):
  for value,want in [('1.00','1'),('0.60','0.6'),('10.00','10'),('1.235','1.24'),('0','0')]:self.assertEqual(a.display_points(value),want)
  self.assertEqual(a.point_label('.333333'),'1/3');self.assertEqual(a.point_label('.333334'),'1/3')
 @unittest.skipUnless((c.D/'catalogue-all.json').exists(),'Private archive required')
 def test_archimedes_new_and_old_draft_choices_without_mutation(self):
  packs=json.loads((c.D/'catalogue-all.json').read_text(encoding='utf-8'))
  source=next(p for p in packs if p['id']=='archimedes-2022');before=copy.deepcopy(source)
  p=c.learning_paper(source)
  self.assertEqual(source,before);self.assertEqual(len(p['questions']),50)
  for q in p['questions']:
   self.assertEqual(q['responseMode'],'choice');self.assertEqual(len(q['options']),4);self.assertIsNone(q.get('answerFields'))
  raw=source['questions'][1];profile=c.learning_manifest()['questions'][raw['id']]
  old={**p,'questions':[{**p['questions'][1],'responseMode':'typed','options':[],'answerFields':profile['fields'],'grading':{'mode':'fields'}}]}
  original=copy.deepcopy(old);restored=c.restore_choices(old)
  self.assertEqual(old,original);q=restored['questions'][0]
  self.assertEqual(q['responseMode'],'choice')
  legacy=json.dumps({f['id']:str(f['expected'])for f in profile['fields']})
  self.assertTrue(c.response_result(q,legacy)[0]);self.assertTrue(c.response_result(q,raw['grading']['expected'])[0])
  self.assertIsNone(c.response_result({**q,'grading':{'mode':'manual'}},legacy)[0])
 def test_pdf_uniform_and_variable_labels_in_both_downloads(self):
  from backend.practice_pdf import render_pdf
  from pypdf import PdfReader
  frontend=Path(__file__).resolve().parents[1]/'frontend'
  def item(i,points):return {'code':'QA-'+str(i),'maxPoints':points,'payload':{'topicTitle':'','prompt':[{'type':'text','text':'Bài kiểm tra tổng hợp.'}],'text':'','assets':{},'responseMode':'typed','options':[],'answer':'1','thinking':[],'steps':[]}}
  for solutions in (False,True):
   for weights,expected in [([1,1],['Mỗi câu 1 điểm.']),([.5,1.5],['Câu 1 (0.5 điểm)','Câu 2 (1.5 điểm)'])]:
    doc={'title':'QA','examCode':'QA','grade':5,'questions':[item(i,v)for i,v in enumerate(weights)]}
    raw=render_pdf(doc,include_solutions=solutions,frontend=frontend)
    text='\n'.join(p.extract_text()for p in PdfReader(io.BytesIO(raw)).pages)
    for want in expected:self.assertIn(want,text)
   grouped=item(1,2);grouped['payload']['answerGroups']=[{'label':'a','group_weight_ratio':1},{'label':'b','group_weight_ratio':3}]
   raw=render_pdf({'title':'QA','examCode':'QA','grade':5,'questions':[grouped]},include_solutions=solutions,frontend=frontend)
   text='\n'.join(p.extract_text()for p in PdfReader(io.BytesIO(raw)).pages)
   self.assertIn('a: 0.5 điểm',text);self.assertIn('b: 1.5 điểm',text);self.assertNotIn('Mỗi câu',text)
 @unittest.skipUnless((c.D/'catalogue-all.json').exists(),'Private archive required')
 def test_selectable_official_archive_keeps_questions_choices_and_known_weights(self):
  from backend import practice_schools
  # School scope is the same nine choices the learner can export.
  from backend.cdnc_school import resolve_school
  sources=json.loads((c.D/'catalogue-all.json').read_text(encoding='utf-8'))
  checked=0;skipped=0;unavailable=0
  for source in sources:
   if source['kind']!='official':continue
   try:code=resolve_school(source.get('school'))
   except Exception:skipped+=1;continue
   if code not in {s[0]for s in practice_schools.SCHOOLS}:skipped+=1;continue
   if not c.source_completeness(source)['exportableSource']:unavailable+=1;continue
   p=c.learning_paper(source);scored=a.school_paper(p,writing_only=True)
   self.assertEqual(len(p['questions']),len(source['questions']),source['id'])
   self.assertEqual(scored['scorePolicy']['state'],'ready',source['id'])
   self.assertEqual(Decimal(scored['scorePolicy']['maximum']),10,source['id'])
   for original,current in zip(source['questions'],p['questions']):
    if original.get('responseMode')=='choice':self.assertEqual(current['options'],original['options'])
   checked+=1
  self.assertGreater(checked,20);print('OFFICIAL_AUDIT',json.dumps({'checked':checked,'outsideSelectableSchools':skipped,'unexportableSource':unavailable}))

import test_practice_ai as fixtures
import test_legacy_school_history as legacy_fixtures
class WritingSubmissionTests(unittest.TestCase):
 setUpClass=classmethod(fixtures.PracticeAITests.setUpClass.__func__)
 tearDownClass=classmethod(fixtures.PracticeAITests.tearDownClass.__func__)
 student=fixtures.PracticeAITests.student
 legacy=legacy_fixtures.LegacySchoolHistoryTests.legacy
 def test_old_draft_with_only_final_answer_is_zero_without_ai_call_and_snapshot_fixed(self):
  from backend import platform_api as api
  client,sid,identity,_=self.legacy(submitted=False,answer='13')
  with api.connect(self.path)as db:before=db.execute('SELECT snapshot FROM school_exam_attempts WHERE id=?',(identity,)).fetchone()[0]
  opened=client.call('school-exams/attempts/'+identity)['exam']
  result=client.call('school-exams/attempts/'+identity+'/submit',{'answers':['13'],'revision':opened['revision']})['exam']
  self.assertFalse(result['questions'][0]['correct']);self.assertEqual(result['reviewScore'],0);self.assertNotIn('aiAssessment',result)
  with api.connect(self.path)as db:
   self.assertEqual(db.execute('SELECT snapshot FROM school_exam_attempts WHERE id=?',(identity,)).fetchone()[0],before)
   self.assertFalse(ai.jobs(db,'school',identity))
 def test_hidden_final_answer_never_sent_to_ai_or_counted_twice(self):
  from backend import platform_api as api
  client,sid,identity,_=self.legacy(submitted=False,answer='13')
  result=client.call('school-exams/attempts/'+identity+'/submit',{'answers':[json.dumps({'answer':'13','explanation':'Em gộp 8 với 5 được 13.'})],'revision':0})['exam']
  self.assertIsNone(result['reviewScore'])
  with api.connect(self.path)as db:
   jobs=ai.jobs(db,'school',identity);self.assertEqual(len(jobs),1)
   self.assertEqual(jobs[0]['submission_text'],'Em gộp 8 với 5 được 13.')
   self.assertTrue(json.loads(jobs[0]['snapshot_json'])['question']['writingOnly'])

if __name__=='__main__':unittest.main(verbosity=2)
