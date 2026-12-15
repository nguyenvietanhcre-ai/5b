import unittest,json,hashlib
from pathlib import Path
from xml.etree import ElementTree as ET
from backend import school_native_text as native

class NativeSchoolSourceTests(unittest.TestCase):
 def test_fraction_scripts_and_diacritics_remain_structured(self):
  q=native.formula(r'\dfrac{2}{3}\times 12\text{ cm}^2')
  root=ET.fromstring(q['mathml']);self.assertEqual(len(root.findall('.//{*}mfrac')),1);self.assertEqual(len(root.findall('.//{*}msup')),1)
  self.assertEqual(q['text'].replace(' ',''),'2/3×12cm^2')
 def test_whole_number_next_to_fraction_keeps_its_boundary(self):
  self.assertEqual(native.formula(r'2\frac{1}{3}-\frac{8}{6}')['text'],'2 1/3-8/6')
  self.assertEqual(native.formula(r'\frac{2\frac{1}{3}}{7}')['text'],'(2 1/3)/7')
 def test_unknown_or_unbalanced_syntax_stays_out(self):
  for value in [r'\unknown{1}',r'\frac{1}',r'{12',r'12}',r'^2']:
   with self.assertRaises(ValueError,msg=value):native.formula(value)
  with self.assertRaises(ValueError):native.blocks('Tính $2+3')
 def test_empty_magic_square_cells_and_rows_are_preserved(self):
  value=native.blocks('| x | 21 | 94 |\n|---|---|---|\n| 3 |  |  |\n|  |  |  |')
  table=value[0];self.assertEqual(table['tag'],'table');self.assertEqual(len(table['children']),3);self.assertEqual([len(row['children']) for row in table['children']],[3,3,3])
 @unittest.skipUnless((Path(native.__file__).parent/'school-exam-data/native-text-v1.json').exists(), 'Private school transcription requires release QA.')
 def test_every_native_formula_is_valid_mathml_and_every_diagram_is_pinned(self):
  count=0
  import base64
  for q in native.catalogue().values():
   for line in q['blocks']:
    for b in line:
     if b['type']=='math':
      self.assertEqual(native.formula(b['latex']),b);ET.fromstring(b['mathml']);count+=1
   for d in q.get('diagrams',[]):self.assertEqual(hashlib.sha256(base64.b64decode(d['dataUrl'].split(',',1)[1])).hexdigest(),d['sha256'])
  self.assertGreater(count,900)
 @unittest.skipUnless((Path(native.__file__).parent/'school-exam-data/native-text-v1.json').exists(), 'Private school transcription requires release QA.')
 def test_missing_or_changed_pin_cannot_apply_a_native_source(self):
  key=next(iter(native.catalogue()));q={'id':key}
  with self.assertRaises(ValueError):native.apply(q,'changed-source')
  native.apply(q,native.catalogue()[key]['sourceDigest']);self.assertTrue(q['nativePrompt']);self.assertFalse(any(b['type']=='source-image' for b in q['prompt']))
 @unittest.skipUnless((Path(native.__file__).parent/'school-exam-data/native-text-v1.json').exists(), 'Private school transcription requires release QA.')
 def test_correction_is_not_replaced_by_unamended_native_source(self):
  q=native.catalogue()['onthi-cau-giay-2026-r2-q8'];self.assertIn('cung nhỏ AB',q['preservedClarification']);self.assertEqual(q['blocks'][-1],[{'type':'text','text':'Đề quy định đi theo cung nhỏ AB.'}])
 @unittest.skipUnless((Path(native.__file__).parent/'school-exam-data/native-text-v1.json').exists(), 'Private school transcription requires release QA.')
 def test_pdf_transcription_keeps_source_type_and_numeric_codes(self):
  entry=native.catalogue()['cau-giay-2020-r1-q6'];q={'id':'cau-giay-2020-r1-q6'}
  native.apply(q,entry['sourceDigest']);self.assertEqual(q['nativeSource']['conversion'],'native-source-pdf')
  self.assertTrue(any(b.get('latex')==r'\overline{2x3y}' for line in q['nativePrompt'] for b in line))
  for entry in native.catalogue().values():
   if entry.get('conversion')=='native-source-pdf':
    self.assertEqual(len(entry['pdfSource']['sha256']),64)
    self.assertNotIn('HƯỚNG DẪN GIẢI CHI TIẾT',''.join(b.get('text','') for line in entry['blocks'] for b in line))
 def test_common_pdf_preserves_real_source_warning_and_user_condition(self):
  from unittest.mock import patch
  from backend.school_solution_pdf import render_common
  q={'id':'q','label':'Câu 1','problem':'Bài gốc','status':'source_issue','prompt':[{'type':'text','text':'Bài gốc'}],'source':{'userClarification':'2026-11-23: Người dùng xác nhận đề quy định đi theo cung nhỏ AB.'}}
  with patch('backend.practice_pdf.render_pdf',side_effect=lambda doc,**kwargs:doc):
   doc=render_common({'id':'paper','title':'Đề','questions':[q]},lambda name:None)
  payload=doc['questions'][0]['payload'];text=' '.join(b['text'] for b in payload['prompt'])
  self.assertIn('không chấm tự động',text);self.assertIn('Đề quy định đi theo cung nhỏ AB.',text);self.assertIn('Bài gốc',text)
  self.assertIn('không chấm tự động',payload['lesson']['sections'][1]['blocks'][0]['text'])
 def test_common_pdf_labels_the_existing_editorial_correction(self):
  from unittest.mock import patch
  from backend.school_solution_pdf import render_common
  q={'id':'q','label':'Câu 1','problem':'Đề đã hiệu chỉnh','status':'solved','prompt':[{'type':'text','text':'Đề đã hiệu chỉnh'}],'source':{'editorialCorrection':'Sửa đơn vị theo bản đối chiếu.'}}
  with patch('backend.practice_pdf.render_pdf',side_effect=lambda doc,**kwargs:doc):doc=render_common({'id':'paper','title':'Đề','questions':[q]},lambda name:None)
  self.assertIn('Bản biên tập: Sửa đơn vị theo bản đối chiếu.',str(doc['questions'][0]['payload']['prompt']));self.assertNotIn('không chấm tự động',str(doc['questions'][0]['payload']['prompt']))
 def test_verified_source_ambiguity_cannot_be_automatically_graded(self):
  from unittest.mock import patch
  note={'q':{'sourceDigest':'original-pin','reason':'Thiếu điều kiện hai khối bằng nhau.'}}
  q={'id':'q','prompt':[{'type':'source-image','name':'original.png'}],'grading':{'mode':'fields'},'answerFields':[{'id':'answer','auto':True}]}
  with patch.object(native,'source_notes',return_value=note),patch.object(native,'catalogue',return_value={}):
   with self.assertRaises(ValueError):native.apply(q,'wrong-pin')
   native.apply(q,'original-pin')
  self.assertEqual(q['status'],'source_issue');self.assertEqual(q['grading']['mode'],'manual');self.assertFalse(q['answerFields'][0]['auto']);self.assertEqual(q['prompt'][0]['type'],'source-image');self.assertIn('Thiếu điều kiện',q['source']['sourceNote'])
  self.assertEqual(q['answer'],'Chờ đối chiếu nguồn');self.assertEqual(q['steps'],[note['q']['reason']])
 @unittest.skipUnless((Path(native.__file__).parent/'school-exam-data/native-text-v1.json').exists(), 'Private school transcription requires release QA.')
 def test_original_inline_liter_glyph_keeps_units_including_wrong_option(self):
  entry=native.catalogue()['marie-curie-2022-r1-q8'];text=''.join(b.get('text','') for line in entry['blocks'] for b in line)
  self.assertEqual(text.count('ℓ'),3);self.assertIn('B. 3000 ℓ',text);self.assertIn('D. 3000 chai',text)
  symbols=[s for region in entry['pdfSource']['regions'] for s in region.get('inlineSymbols',[])]
  self.assertEqual(len(symbols),3);self.assertTrue(all(s['objectId']==1509 and len(s['sha256'])==64 for s in symbols))
 @unittest.skipUnless((Path(native.__file__).parent/'school-exam-data/native-text-v1.json').exists(), 'Private school transcription requires release QA.')
 def test_split_geometry_keeps_common_givens_and_does_not_merge_next_problem(self):
  def text(key):return ' '.join(b.get('text','') for line in native.catalogue()[key]['blocks'] for b in line)
  geometry=text('nam-tu-liem-2024-r1-q16');fruit=text('nam-tu-liem-2024-r1-q17')
  self.assertIn('10 cm',geometry);self.assertIn('BO/OM',geometry);self.assertNotIn('quả táo',geometry)
  self.assertIn('quả táo',fruit);self.assertNotIn('BO/OM',fruit)
  for n in [14,15,16]:self.assertEqual(len(native.catalogue()['nam-tu-liem-2024-r1-q'+str(n)]['diagrams']),1)
  self.assertIn('1 giờ 30 phút',text('nam-tu-liem-2024-r1-q13'));self.assertIn('36 km/giờ',text('nam-tu-liem-2024-r1-q13'))
 @unittest.skipUnless((Path(native.__file__).parent/'school-exam-data/native-text-v1.json').exists(), 'Private school transcription requires release QA.')
 def test_editorial_question_preserves_correction_provenance_and_source_issue(self):
  entry=native.catalogue()['ntt-2024-602-r2-q12'];self.assertEqual(entry['conversion'],'checked-editorial-question');self.assertIn('DNP',entry['editorialSource']['existingCorrection'])
  key='ngoi-sao-2025-r1-q5';q={'id':key,'source':{},'answerFields':[{'auto':True}]};native.apply(q,native.catalogue()[key]['sourceDigest'])
  self.assertEqual(q['grading']['mode'],'manual');self.assertEqual(q['answer'],'Chờ đối chiếu nguồn');self.assertIn('152',q['source']['sourceNote']);self.assertFalse(q['answerFields'][0]['auto'])
  formula=' '.join(b.get('latex','') for line in q['nativePrompt'] for b in line);self.assertIn(r'\frac{1}{152}',formula);self.assertNotIn(r'\frac{1}{512}',formula)
  key='ntt-2025-r1-q14';q={'id':key,'source':{}};native.apply(q,native.catalogue()[key]['sourceDigest']);self.assertEqual(q['grading']['mode'],'manual');self.assertIn('thời điểm xuất phát',q['source']['sourceNote'])
 @unittest.skipUnless((Path(native.__file__).parent/'school-exam-data/native-text-v1.json').exists(), 'Private school transcription requires release QA.')
 def test_date_is_not_reformatted_as_a_fraction_and_blank_table_cells_survive(self):
  entry=native.catalogue()['luong-the-vinh-2011-r3-q19'];self.assertFalse(any(b['type']=='math' for line in entry['blocks'] for b in line))
  table=next(b for line in native.catalogue()['cau-giay-2021-r1-q11']['blocks'] for b in line if b.get('tag')=='table')
  self.assertEqual(len(table['children']),6);self.assertEqual(len(table['children'][3]['children']),4);self.assertEqual(table['children'][3]['children'][1]['children'][0]['text'],'')

if __name__=='__main__':unittest.main()
