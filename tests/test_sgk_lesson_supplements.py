import copy,hashlib,json,sqlite3,tempfile,unittest
from pathlib import Path
from backend import database,platform_api as api,sgk_lesson_supplements as supplements,sgk_free_bank as bank

@unittest.skipUnless(Path(supplements.__file__).with_name('sgk-lesson-supplement-v1.json').exists(), 'Private lesson package requires release QA.')
class ExactLessonSupplementTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.db=self.root/'test.sqlite3';database.initialize(self.db)
  source=json.loads((Path(supplements.__file__).with_name('sgk-lesson-supplement-v1.json')).read_text(encoding='utf-8'));self.pack={**source,'questions':[copy.deepcopy(source['questions'][0])],'assets':{}}
  self.q=self.pack['questions'][0]
  with api.connect(self.db,True) as db:
   db.execute('INSERT INTO sgk_free_batches VALUES(?,?,?,?,1,?)',('test-base','base-sha','user-confirmed-localhost','pending',api.stamp()))
   tid=db.execute('INSERT INTO topics(grade_id,title,client_key) VALUES(?,?,?)',(self.q['grade'],self.q['topicTitle'],self.q['topicKey'])).lastrowid
   db.execute("INSERT INTO lessons(grade_id,topic_id,kind,title,client_key,presentation_json) VALUES(?,?,'topic',?,?,?)",(self.q['grade'],tid,self.q['topicTitle'],self.q['lessonKey'],json.dumps({'learningTrack':'sgk'})))
 def install(self,pack=None):
  p=self.root/'pack.json';p.write_text(json.dumps(pack or self.pack,ensure_ascii=False),encoding='utf-8');return supplements.import_pack(self.db,p,hashlib.sha256(p.read_bytes()).hexdigest())
 def test_pinned_free_only_exact_lesson_excludes_games_and_premium(self):
  self.install()
  with api.connect(self.db) as db:
   ids=supplements.versions(db,self.q['grade'],self.q['lessonKey']);self.assertEqual(len(ids),1);vid=ids[0]
   self.assertEqual(supplements.versions(db,2,self.q['lessonKey']),[]);self.assertEqual(supplements.versions(db,1,'another-lesson'),[])
   self.assertTrue(bank.allowed(db,vid,purpose='self-study'));self.assertTrue(bank.allowed(db,vid,purpose='practice',session={'student_id':1}))
   self.assertFalse(bank.allowed(db,vid,purpose='practice'))
   for purpose in ('arena','group-games','premium','exam-sale'):self.assertFalse(bank.allowed(db,vid,purpose=purpose,public_game=True,session={'student_id':1}))
   self.assertEqual(bank.rows(db,1),[])
   self.assertEqual([s['key'] for s in bank.export_lesson(db,vid)['sections']],['thinking','key','detail'])
 def test_reimport_is_idempotent_and_changed_batch_rejected(self):
  self.install();self.assertTrue(self.install()['alreadyImported'])
  changed=copy.deepcopy(self.pack);changed['source']+=' changed'
  with self.assertRaisesRegex(ValueError,'Immutable'):self.install(changed)
  with api.connect(self.db) as db:self.assertEqual(db.execute('SELECT count(*) FROM questions').fetchone()[0],1)
 def test_changed_pin_cannot_be_selected_or_exported(self):
  self.install()
  with api.connect(self.db,True) as db:
   vid=db.execute('SELECT version_id FROM sgk_lesson_supplements_v1').fetchone()[0];db.execute("UPDATE sgk_lesson_supplements_v1 SET pin_sha256='changed'")
   self.assertFalse(bank.allowed(db,vid,purpose='self-study'));self.assertEqual(supplements.versions(db,1,self.q['lessonKey']),[])
   with self.assertRaises(api.APIError):bank.export_lesson(db,vid)
 def test_unknown_lesson_rolls_back_all_new_rows(self):
  changed=copy.deepcopy(self.pack);changed['questions'][0]['lessonKey']='g1-sgk-unknown';changed['questions'][0]['lesson']['source']['lessonKey']='g1-sgk-unknown'
  with self.assertRaisesRegex(ValueError,'Unknown exact'):self.install(changed)
  with api.connect(self.db) as db:
   self.assertEqual(db.execute('SELECT count(*) FROM sgk_lesson_supplement_batches_v1').fetchone()[0],0);self.assertEqual(db.execute('SELECT count(*) FROM questions').fetchone()[0],0)
 def test_missing_local_authorization_or_changed_hash_rejected(self):
  changed=copy.deepcopy(self.pack);changed['authorization']='inferred'
  with self.assertRaisesRegex(ValueError,'authorization'):self.install(changed)
  p=self.root/'bad.json';p.write_text('{}')
  with self.assertRaisesRegex(ValueError,'hash changed'):supplements.import_pack(self.db,p,'wrong')

if __name__=='__main__':unittest.main()
