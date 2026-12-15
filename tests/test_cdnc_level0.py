import copy,json,sqlite3,shutil,unittest
from pathlib import Path
from unittest.mock import patch
from backend import database,cdnc_bank as bank,cdnc_variants as variants,cdnc_combined as combined,practice_topics

class LevelZeroTests(unittest.TestCase):
 def setUp(self):
  import test_cdnc_bank
  self.f=test_cdnc_bank.CDNCBankTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.db=self.f.db
 def test_source0_uses_paid_nc_classification_without_touching_other_levels(self):
  q=copy.deepcopy(self.f.q);q.update(level='0',thinking_tag=None,question_type='FILL',web_practice_mode='auto_gradable')
  with self.db:bank.import_bundle(self.db,self.f.bundle(q))
  vid=bank.candidate_ids(self.db,5,level='0')[0]
  row=self.db.execute('SELECT m.level,m.practice_level,l.tier,l.purposes_json FROM member_bank_levels_v1 m JOIN question_access_labels l ON l.version_id=m.version_id WHERE m.version_id=?',(vid,)).fetchone()
  self.assertEqual(tuple(row[:3]),(4,'0','vip'));self.assertNotIn('arena',row['purposes_json'])
  self.assertEqual(practice_topics.choose(self.db,[vid],1),[vid])
 def test_combined_source_and_choices_are_idempotent_and_preserve_selected_default(self):
  q=copy.deepcopy(self.f.q);q.update(level='0',thinking_tag=None,question_type='FILL',web_practice_mode='auto_gradable')
  original=self.f.bundle(q);folder=original/'sources/CD04_02'
  mcq={'id':'mcq-v1','type':'MCQ','level':'0','status':'ready','review_note':'Test reviewed full source answer vectors.','correct_option_id':'o1','options':[{'id':'o'+str(i+1),'text':str(v)+' đồng','values':[str(v)],'rationale':'Đối chiếu tổng tiền, không bỏ hoặc cộng nhầm phần chênh lệch.'}for i,v in enumerate([180000,149000,56000,31000])]}
  item={'question':q,'response_catalog':{'schema_version':1,'cores':[{'core_id':q['question_id'],'default_variant_id':'mcq-v1','variants':[mcq]}]}}
  path=folder/'combined.json';path.write_text(bank.packed(item),encoding='utf-8');sealed=self.f.root/'sealed';combined.prepare(path,sealed)
  with self.db:first=combined.import_bundle(self.db,sealed)
  child=bank.candidate_ids(self.db,5)[0];self.assertEqual(bank.info(self.db,child)['questionType'],'MCQ')
  source=self.db.execute('SELECT core_version_id FROM cdnc_response_variants_v1 WHERE version_id=?',(child,)).fetchone()[0]
  with self.db:variants.set_default(self.db,q['question_id'],source);again=combined.import_bundle(self.db,sealed)
  self.assertEqual(again['source']['inserted'],0);self.assertEqual(bank.candidate_ids(self.db,5),[source]);self.assertEqual(first['source']['inserted'],1)
 def test_raw_html_line_break_is_normalized_for_display_without_rewriting_source(self):
  q=copy.deepcopy(self.f.q);q['solution_markdown']='Tính tổng tiền:<br>180000 đồng.\n\n**Điểm mấu chốt:** Đối chiếu các đơn.'
  with self.db:bank.import_bundle(self.db,self.f.bundle(q))
  info=bank.info(self.db,bank.candidate_ids(self.db,5)[0]);self.assertIn('<br>',info['rawQuestion']['solution_markdown']);self.assertNotIn('<br>',bank.packed(info['lesson']))
 def test_populated_pre84_schema_keeps_rows_references_pins_and_triggers(self):
  old_backend=self.f.root/'old-backend';(old_backend/'migrations').mkdir(parents=True)
  for p in (database.BACKEND/'migrations').glob('*.sql'):
   if p.name<'0084':shutil.copy2(p,old_backend/'migrations'/p.name)
  old_path=self.f.root/'pre84.sqlite3'
  with patch.object(database,'BACKEND',old_backend):database.initialize(old_path)
  d=sqlite3.connect(old_path);d.row_factory=sqlite3.Row;d.execute('PRAGMA foreign_keys=ON');self.addCleanup(d.close)
  with d:
   bank.import_bundle(d,self.f.bundle());core=bank.candidate_ids(d,5)[0]
   child=variants.append(d,core,{'id':'fill-v1','type':'FILL','level':'+3+','status':'ready','review_note':'Preserve answer group in migration test.'});variants.set_default(d,self.f.q['question_id'],child)
  tables=['cdnc_question_versions_v1','member_bank_levels_v1','cdnc_response_variants_v1','cdnc_response_defaults_v1','cdnc_question_assets_v1','local_lesson_pins','question_versions']
  before={t:[tuple(r)for r in d.execute('SELECT *FROM '+t)]for t in tables}
  definitions=list(d.execute("SELECT type,name FROM sqlite_master WHERE type IN('index','trigger')AND tbl_name IN('cdnc_question_versions_v1','member_bank_levels_v1')"))
  d.execute('BEGIN IMMEDIATE')
  with d:database.execute_sql(d,(database.BACKEND/'migrations/0084_cdnc_level0.sql').read_text(encoding='utf-8'))
  self.assertEqual(before,{t:[tuple(r)for r in d.execute('SELECT *FROM '+t)]for t in tables})
  self.assertEqual({tuple(r)for r in definitions},{tuple(r)for r in d.execute("SELECT type,name FROM sqlite_master WHERE type IN('index','trigger')AND tbl_name IN('cdnc_question_versions_v1','member_bank_levels_v1')")})
  self.assertEqual(d.execute('PRAGMA foreign_key_check').fetchall(),[])
  self.assertTrue(bank.info(d,child)['validPin'])
  with self.assertRaises(sqlite3.IntegrityError):d.execute('UPDATE cdnc_question_versions_v1 SET eligible=0')

if __name__=='__main__':unittest.main()
