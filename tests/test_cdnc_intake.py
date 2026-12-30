"""Synthetic-only RAM fixtures. No user database or production accounts are read."""
import copy,sqlite3,unittest
from pathlib import Path
from backend import cdnc_bank as bank,cdnc_intake as intake,cdnc_variants
from backend.database import BACKEND,execute_sql

class CDNCIntakeTests(unittest.TestCase):
 def setUp(self):
  self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row;self.db.execute('PRAGMA foreign_keys=ON');self.addCleanup(self.db.close)
  self.db.execute('CREATE TABLE schema_migrations(name TEXT PRIMARY KEY,applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)')
  for p in sorted((BACKEND/'migrations').glob('*.sql')):execute_sql(self.db,p.read_text(encoding='utf-8'));self.db.execute('INSERT INTO schema_migrations(name)VALUES(?)',(p.name,))
  self.db.commit();self.manifest={'batchId':'synthetic-intake-v1','authorization':'user_authorized_import','cutoffExclusive':'2026-12-27T00:00:00+07:00'}
 def prepared(self,grade=5,identity=None,kind='FILL',active=True):
  q={'question_id':identity or'qa-source-'+str(grade),'grade':grade,'sub_topic_code':'L'+str(grade)+'_CD01_D01'if grade<5 else'CD01_01','question_type':kind,'level':'+1','thinking_tag':None,'web_practice_mode':'short_answer_proxy'if kind=='ESSAY'else'auto_gradable','stem_markdown':'Tính 3 + 4.','solution_markdown':'Cộng hai số đã cho.\n\n$3+4=7$\n\n**Đáp số: 7.**','answer_groups':[{'group_id':'G1','match_mode':'ordered','group_weight_ratio':1,'inputs':[{'input_id':'I1','input_type':'number','expected_value':7,'suffix_unit':'','default_value':None}]}],'pdf_layout':{'show_inline_box':True,'answer_lines':0,'require_drawing_box':False}}
  if kind=='MCQ':q['answer_groups'][0]['inputs'][0].update(input_type='select',expected_value='III',options=['I','II','III','IV'])
  if not active:q.update(web_practice_mode='teacher_review_only',answer_groups=[])
  bank.validate_question(q,q['sub_topic_code']);payload,assets=bank.prepare_question(q,{'active_core':active,'pending_reasons':[]if active else['manual_fixture']},Path('/synthetic'),Path('/synthetic/virtual.json'),{});payload['topicTitle']='Nhóm số lớp '+str(grade)
  return q,payload,assets
 def test_all_five_grades_keep_their_own_pins_and_titles(self):
  with self.db:r=intake.import_prepared(self.db,self.manifest,(self.prepared(g)for g in range(1,6)))
  self.assertEqual(r['inserted'],5)
  for grade in range(1,6):
   rows=bank.candidate_metadata(self.db,grade);self.assertEqual(len(rows),1);self.assertEqual(rows[0]['grade'],grade);self.assertEqual(bank.info(self.db,rows[0]['versionId'])['grade'],grade)
   if grade<5:self.assertEqual(rows[0]['topicTitle'],'Nhóm số lớp '+str(grade))
 def test_append_is_idempotent_and_never_changes_old_defaults_or_sources(self):
  with self.db:intake.import_prepared(self.db,self.manifest,[self.prepared(identity='qa-old')])
  old=bank.candidate_ids(self.db,5)[0]
  with self.db:cdnc_variants.set_default(self.db,'qa-old',old)
  before=tuple(self.db.execute('SELECT * FROM question_versions WHERE id=?',(old,)).fetchone());defaults=cdnc_variants.default_ids(self.db);second={**self.manifest,'batchId':'synthetic-intake-v2'}
  with self.db:first=intake.import_prepared(self.db,second,[self.prepared(1)])
  with self.db:again=intake.import_prepared(self.db,second,[self.prepared(1)])
  self.assertEqual((first['inserted'],again['inserted'],again['unchanged']),(1,0,1));self.assertEqual(defaults,cdnc_variants.default_ids(self.db));self.assertEqual(before,tuple(self.db.execute('SELECT * FROM question_versions WHERE id=?',(old,)).fetchone()))
 def test_native_source_mcq_keeps_four_choices_and_private_answer(self):
  from backend.cdnc_school import school_question
  from backend.school_catalogue import response_result
  with self.db:intake.import_prepared(self.db,self.manifest,[self.prepared(kind='MCQ')])
  vid=bank.candidate_ids(self.db,5)[0];q=school_question(self.db,vid,1,1);self.assertEqual(q['responseMode'],'choice');self.assertEqual(q['options'],['I','II','III','IV']);self.assertEqual(q['answer'],'III');self.assertNotIn('answerFields',q)
  self.assertTrue(response_result(q,'III')[0]);self.assertFalse(response_result(q,'II')[0])
  public=bank.annotate(self.db,vid,{'answer':'private'});self.assertNotIn('answer',public);self.assertNotIn('expected_value',bank.packed(public));self.assertNotIn('answerFields',public);self.assertEqual(public['responseMode'],'choice')
 def test_manual_and_historical_sources_are_drafts(self):
  with self.db:r=intake.import_prepared(self.db,self.manifest,[self.prepared(2,active=False)])
  self.assertEqual((r['eligible'],r['draft']),(0,1));self.assertEqual(bank.candidate_ids(self.db,2),[]);self.assertEqual(self.db.execute('SELECT status FROM question_versions').fetchone()[0],'draft')
 def test_object_choices_preserve_source_values_and_grade_the_supplied_text(self):
  q=self.prepared(kind='MCQ')[0];f=q['answer_groups'][0]['inputs'][0];f.update(expected_value='C',options=[{'value':v,'text':'Bộ '+v}for v in 'ABCD'])
  original=copy.deepcopy(q);bank.validate_question(q,q['sub_topic_code']);p,a=bank.prepare_question(q,{'active_core':True},Path('/synthetic'),Path('/synthetic/virtual.json'),{});p['topicTitle']='Dạng kiểm thử'
  self.assertEqual(q,original);self.assertEqual(p['nativeChoice'],{'options':['Bộ A','Bộ B','Bộ C','Bộ D'],'expected':'Bộ C'})
  with self.db:intake.import_prepared(self.db,self.manifest,[(q,p,a)])
  vid=bank.candidate_ids(self.db,5)[0];from backend.cdnc_school import school_question;from backend.school_catalogue import response_result
  paper=school_question(self.db,vid,1,1);self.assertTrue(response_result(paper,'Bộ C')[0]);self.assertFalse(response_result(paper,'Bộ A')[0]);self.assertEqual(bank.info(self.db,vid)['rawQuestion'],original)
 def test_ambiguous_object_choices_are_rejected(self):
  f={'input_type':'select','expected_value':'A','options':[{'value':v,'text':'Bộ '+v}for v in 'ABCD']}
  for changes in [[{'value':'A','text':'x'}]*4,[{'value':v,'text':'same'}for v in 'ABCD']]:
   with self.assertRaisesRegex(ValueError,'four distinct'):bank.source_choice({**f,'options':changes})
 def test_batch_mismatch_and_unapproved_cutoff_rejected(self):
  with self.db:intake.import_prepared(self.db,self.manifest,[self.prepared()])
  with self.assertRaisesRegex(ValueError,'Immutable'):
   with self.db:intake.import_prepared(self.db,{**self.manifest,'extra':'changed'},[])
  with self.assertRaisesRegex(ValueError,'cutoff'):
   with self.db:intake.import_prepared(self.db,{**self.manifest,'cutoffExclusive':'2026-12-28'},[])
 def test_new_authorized_delivery_has_its_own_valid_cutoff(self):
  with self.db:r=intake.import_prepared(self.db,{**self.manifest,'cutoffExclusive':'2026-12-28T00:00:00+07:00'},[self.prepared()])
  self.assertEqual(r['inserted'],1)
  for value in ['2026-02-30T00:00:00+07:00','2026-12-28T00:00:00Z','2026-12-28T01:00:00+07:00']:
   with self.assertRaisesRegex(ValueError,'cutoff'):
    with self.db:intake.import_prepared(self.db,{**self.manifest,'cutoffExclusive':value},[])
 def test_failed_stream_rolls_back_all_new_rows(self):
  def broken():yield self.prepared(1);raise ValueError('synthetic failure')
  before=self.db.execute('SELECT count(*)FROM question_versions').fetchone()[0]
  with self.assertRaisesRegex(ValueError,'synthetic failure'):
   with self.db:intake.import_prepared(self.db,self.manifest,broken())
  self.assertEqual(before,self.db.execute('SELECT count(*)FROM question_versions').fetchone()[0]);self.assertEqual(self.db.execute('SELECT count(*)FROM cdnc_bank_batches_v1').fetchone()[0],0)
 def test_invalid_grade_and_incomplete_mcq_are_rejected(self):
  q=self.prepared()[0]
  for grade in [0,6,True]:
   with self.assertRaises(ValueError):bank.validate_question({**q,'grade':grade},q['sub_topic_code'])
  q=self.prepared(kind='MCQ')[0];q['answer_groups'][0]['inputs'][0]['options']=['I','II']
  with self.assertRaisesRegex(ValueError,'four distinct'):bank.validate_question(q,q['sub_topic_code'])

if __name__=='__main__':unittest.main()
