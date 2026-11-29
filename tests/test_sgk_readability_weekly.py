import hashlib,json,unittest
from pathlib import Path
from unittest.mock import patch
from backend import sgk_free_bank as bank,sgk_reading as reading,sgk_editorial as editorial,platform_api as api

@unittest.skipUnless((Path(__file__).resolve().parents[1]/'backend/sgk-free-pack.json').exists(), 'Private SGK source: full local release suite required')
class SgkReadingWeeklyTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  # One immutable fixture for all boundary checks; no live or user database.
  import tempfile
  cls.temp=tempfile.TemporaryDirectory();cls.dbpath=Path(cls.temp.name)/'weekly.sqlite3'
  p=Path(bank.__file__).with_name('sgk-free-pack.json');bank.import_pack(cls.dbpath,p,hashlib.sha256(p.read_bytes()).hexdigest())
  p=p.with_name('sgk-editorial-pack.json');cls.pack=json.loads(p.read_bytes());cls.sha=hashlib.sha256(p.read_bytes()).hexdigest();editorial.import_pack(cls.dbpath,p,cls.sha)
  from backend.sgk_source_corrections import import_patch
  p=p.with_name('sgk-corrections-pack.json');import_patch(cls.dbpath,p,hashlib.sha256(p.read_bytes()).hexdigest())
 @classmethod
 def tearDownClass(cls):cls.temp.cleanup()
 def test_statement_lines_and_display_do_not_change_submit_values(self):
  self.assertEqual(reading.lines('Xét (I) 2 + 3; (II) 4 + 5. Chọn kết quả.'),['Xét','(I) 2 + 3','(II) 4 + 5.','Chọn kết quả.'])
  self.assertEqual(reading.option_displays('(I) x. (II) y.',['Đúng; Sai','Sai; Đúng']),['I: Đúng\nII: Sai','I: Sai\nII: Đúng'])
  base=json.loads(Path(bank.__file__).with_name('sgk-free-pack.json').read_bytes())
  for before,q in zip(base['questions'],self.pack['questions']):
   for k in ('answer','options','sourceType','summary','status'):self.assertEqual(before[k],q[k],(q['id'],k))
   for line in q['promptLines']:self.assertLessEqual(len(list(reading.LABEL.finditer(line))),1,q['id'])
 def test_week_boundaries_all_scopes_and_boss(self):
  with api.connect(self.dbpath) as db:
   for week in (1,13,35):
    with patch.object(api,'academic',return_value=(2026,week)):
     for grade in range(1,6):
      eligible=bank.game_rows(db,grade);self.assertTrue(all(r['available_week']<=week for r in eligible))
      future=next((r for r in bank.rows(db,grade) if r['available_week']>week),None)
      if future:self.assertFalse(bank.allowed(db,future['version_id'],purpose='arena',public_game=True));self.assertTrue(bank.allowed(db,future['version_id'],purpose='self-study'))
      if len(eligible)>=40:
       for scope in ('weekly','all'):
        for q in bank.game_questions(db,grade,scope=scope):self.assertLessEqual(q['curriculum']['availableWeek'],week)
      elif week==1 and grade==1:
       with self.assertRaises(api.APIError):bank.game_questions(db,grade)
     _,boss=bank.boss_questions(db)
     self.assertTrue(all(q['curriculum']['availableWeek']<=week for q in boss))
   with patch.object(api,'academic',return_value=(2026,13)):
    source=bank.GroupSource(self.dbpath)
    for g in range(1,6):self.assertTrue(all(q['curriculum']['availableWeek']<=13 for q in source.select(g,'animal_race')))
 def test_sources_prerequisites_and_grade4_correction(self):
  qs=self.pack['questions'];self.assertTrue(self.pack['plan']['grade4References'])
  for q in qs:
   if q['grade']==4 and q['curriculum']['lessonNumbers']==[27]:self.assertEqual(q['curriculum']['availableWeek'],13)
   if q['grade']==4 and q['curriculum']['lessonNumbers']==[60]:self.assertEqual(q['curriculum']['availableWeek'],29)
  matches=[q for q in qs if q['grade']==3 and 'Bài 4–7' in q['sourceType']];self.assertTrue(matches)
  for q in matches:self.assertEqual(q['curriculum']['lessonNumbers'],[4,5,6,7]);self.assertGreaterEqual(q['curriculum']['availableWeek'],3)
 def test_append_only_pins_and_idempotence(self):
  p=Path(bank.__file__).with_name('sgk-editorial-pack.json');self.assertTrue(editorial.import_pack(self.dbpath,p,self.sha)['alreadyImported'])
  with api.connect(self.dbpath) as db:
   self.assertEqual(db.execute('SELECT count(*) FROM question_versions').fetchone()[0],10597)
   self.assertEqual(db.execute('SELECT count(*) FROM sgk_free_source_rows').fetchone()[0],5595)
   old=db.execute('SELECT version_id FROM sgk_free_questions LIMIT 1').fetchone()[0]
   self.assertTrue(bank.info(db,old));self.assertFalse(bank.allowed(db,old,purpose='arena',public_game=True))
   for q in bank.game_rows(db,1)[:10]:self.assertTrue(bank.allowed(db,q['version_id'],purpose='arena',public_game=True))
 def test_order_scene_integrity_and_missing_data_stays_quarantined(self):
  from xml.etree import ElementTree as ET
  figures=[a for a in self.pack['assets'].values() if a['scene']['kind']=='ordered-sequence'];self.assertEqual(len(figures),18)
  for a in figures:
   root=ET.fromstring(a['text']);self.assertEqual(len(a['scene']['items']),len(root.findall('{http://www.w3.org/2000/svg}g')))
  self.assertEqual(next(q for q in self.pack['questions'] if q['id']=='sgk-free-g4-r1062')['status'],'quarantined')
 def test_source_givens_A_colon_are_not_choice_A(self):
  from backend.sgk_source_corrections import import_patch,parse_original
  p=Path(bank.__file__).with_name('sgk-corrections-pack.json');pack=json.loads(p.read_bytes());self.assertTrue(import_patch(self.dbpath,p,hashlib.sha256(p.read_bytes()).hexdigest())['alreadyImported'])
  with api.connect(self.dbpath) as db:
   for grade in range(1,6):
    rows=bank.rows(db,grade);self.assertEqual(len(rows),len({r['content_key'] for r in rows}))
    self.assertTrue(all(json.loads(r['metadata_json'])['stem'].strip() for r in rows))
   for q in pack['questions']:
    r=next(r for r in bank.rows(db,q['grade']) if r['content_key']==q['id']);self.assertEqual(r['revision'],3)
    source=json.loads(db.execute('SELECT source_json FROM sgk_free_source_rows WHERE source_key=?',(q['id'],)).fetchone()[0]);stem,options,index=parse_original(source['original'])
    self.assertEqual(q['options'],options);self.assertEqual(q['answer'],options[index]);self.assertTrue(q['promptLines']);self.assertTrue(q['imageSha'])
