import hashlib,json,secrets,shutil,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from contextlib import closing
from backend import sgk_free_bank as bank,platform_api as api
from backend.question_access import allowed
from backend.question_bank import arena_questions
from backend.arena import Arena
from test_platform_api import Client

@unittest.skipUnless(Path(bank.__file__).with_name('sgk-free-pack.json').exists(), 'Private SGK package is checked in the authorized release QA, never published in Git.')
class FreeSgkBankTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temp=tempfile.TemporaryDirectory();cls.package=Path(bank.__file__).with_name('sgk-free-pack.json');cls.sha=hashlib.sha256(cls.package.read_bytes()).hexdigest();cls.base=Path(cls.temp.name)/'source.sqlite3'
  cls.receipt=bank.import_pack(cls.base,cls.package,cls.sha);api.initialize_catalog(cls.base)
  from backend.sgk_editorial import import_pack
  p=Path(bank.__file__).with_name('sgk-editorial-pack.json');import_pack(cls.base,p,hashlib.sha256(p.read_bytes()).hexdigest())
  from backend.sgk_source_corrections import import_patch
  p=p.with_name('sgk-corrections-pack.json');import_patch(cls.base,p,hashlib.sha256(p.read_bytes()).hexdigest())
  from unittest.mock import patch
  year=api.academic()[0];cls.calendar=patch.object(api,'academic',return_value=(year,35));cls.calendar.start()
 @classmethod
 def tearDownClass(cls):cls.calendar.stop();cls.temp.cleanup()
 def setUp(self):
  self.path=Path(self.temp.name)/(secrets.token_hex(8)+'.sqlite3');shutil.copy2(self.base,self.path);self.server=SimpleNamespace(database_path=self.path,arena=Arena(),review_upgrades=False);self.client=Client(self.server)
 def learner(self,grade):
  self.client.call('auth/register',{'login':'sgk-'+secrets.token_hex(6),'password':secrets.token_urlsafe(20),'name':'Bạn Toán','birthYear':api.academic()[0]-grade-5})
  return self.client
 def test_batched_public_legacy_stock_matches_existing_policy_for_entire_grade(self):
  from backend import public_metadata
  from backend.read_memo import ReadMemo
  from test_question_source_batch import QuestionSourceBatchTests
  with api.connect(self.path)as db:
   db.execute('PRAGMA query_only=ON');db.execute('BEGIN');queries=[];db.set_trace_callback(queries.append)
   actual=public_metadata.legacy_stock(ReadMemo(db),5);db.set_trace_callback(None)
   self.assertLess(len(queries),60)
   self.assertEqual(actual,QuestionSourceBatchTests.legacy(self,ReadMemo(db),5))
 def test_import_complete_idempotent_and_checksums(self):
  self.assertEqual(self.receipt,{'sourceRows':5595,'canonicalMcq':5295,'ready':5294,'pending':1,'aliases':300,'assets':297})
  self.assertTrue(bank.import_pack(self.path,self.package,self.sha)['alreadyImported'])
  with self.assertRaises(ValueError):bank.import_pack(self.path,self.package,'0'*64)
  with api.connect(self.path) as db:
   self.assertEqual(db.execute("SELECT count(*) FROM sgk_free_source_rows WHERE status='alias'").fetchone()[0],300)
   self.assertEqual(db.execute('SELECT count(*) FROM questions').fetchone()[0],5295)
   self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())
 def test_public_browse_mcq_no_answers_and_check(self):
  for grade,count in ((1,795),(2,990),(3,1260),(4,1169),(5,1080)):
   self.assertEqual(self.client.call('free-sgk/catalogue?grade='+str(grade))['count'],count)
   payload=self.client.call('free-sgk/questions?grade='+str(grade));self.assertEqual(payload['total'],count)
   for q in payload['questions']:
    self.assertEqual(q['responseMode'],'choice');self.assertTrue(2<=len(q['options'])<=4)
    self.assertFalse(set(q)&{'answer','summary','solution','steps','choiceRationales','gradingRule'})
  with self.assertRaises(api.APIError):self.client.call('free-sgk/check',{'id':'sgk-free-g4-r1062','answer':'3'})
  q=self.client.call('free-sgk/questions?grade=1')['questions'][0]
  result=self.client.call('free-sgk/check',{'id':q['id'],'answer':q['options'][0]});self.assertEqual(result['review']['solutionMode'],'summary')

 def test_batched_illustrations_match_individuals_and_fail_on_missing_asset(self):
  with api.connect(self.path)as db:
   rows=[r for r in bank.rows(db,5)if r['image_sha']][:8];self.assertTrue(rows)
   expected=[bank.public_question(db,r,True)for r in rows]
   statements=[];db.set_trace_callback(statements.append)
   assets=bank.load_assets(db,rows);actual=[bank.public_question(db,r,True,assets)for r in rows]
   db.set_trace_callback(None)
   self.assertEqual(actual,expected);self.assertEqual(len(statements),1)
   with self.assertRaises(api.APIError):bank.public_question(db,rows[0],assets={})
 def test_permissions_pin_and_withdrawal_across_consumers(self):
  self.learner(1)
  with api.connect(self.path,True) as db:
   session=api.read_session(self.client,db);r=bank.rows(db,1)[0];vid=r['version_id']
   for purpose in ('practice','premium'):self.assertTrue(allowed(db,vid,session=session,purpose=purpose))
   self.assertFalse(allowed(db,vid,purpose='practice'));self.assertTrue(allowed(db,vid,purpose='arena',public_game=True));self.assertFalse(allowed(db,vid,purpose='exam-sale',public_game=True))
   meta=json.loads(r['metadata_json']);meta['answer']='tampered';db.execute('UPDATE sgk_editorial_versions SET metadata_json=? WHERE version_id=?',(json.dumps(meta),vid))
   self.assertFalse(allowed(db,vid,session=session));self.assertNotIn(vid,[x['version_id'] for x in bank.rows(db,1)])
   db.execute("UPDATE sgk_free_batches SET active=0");self.assertFalse(bank.rows(db,1))
 def test_native_attempt_all_grades_choices_scoring_and_review(self):
  from backend.content_retirement import SCHEMA
  with api.connect(self.path,True) as db:
   db.execute(SCHEMA);db.execute("INSERT INTO content_retirement_policy VALUES(5,1,'{}',?)",(api.stamp(),))
  for grade in range(1,6):
   c=self.learner(grade)
   with api.connect(self.path,True) as db:
    topic=next(r['topic_key'] for r in bank.rows(db,grade,-1));session=api.read_session(c,db)
    if grade in (2,3):db.execute("UPDATE accounts SET "+('vip_expires_at' if grade==2 else 'vip_plus_expires_at')+"='2099-01-01T00:00:00Z' WHERE id=?",(session['account_id'],))
   exam=c.call('free-sgk/exams',{'topic':topic,'difficulty':0,'count':3,'requestKey':secrets.token_hex(12)})['exam']
   self.assertEqual(exam['responseMode'],'choice')
   for q in exam['questions']:self.assertEqual(q['responseMode'],'choice');self.assertNotIn('answer',q);self.assertNotIn('summary',q)
   other=Client(self.server)
   with self.assertRaises(api.APIError):other.call('exams/'+exam['id'])
   with api.connect(self.path) as db:
    answers=[json.loads(r[0])['answer'] for r in db.execute('SELECT v.grading_rule_json FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE i.exam_id=? ORDER BY i.position',(exam['id'],))]
   for i,a in enumerate(answers,1):c.call('exams/'+exam['id']+'/answers',{'position':i,'answer':a})
   result=c.call('exams/'+exam['id']+'/submit',{})['exam'];self.assertEqual(result['score'],10)
   self.assertTrue(all(q['summary'] and q['solutionMode']=='summary' for q in result['questions']))
 def test_retired_grade_five_has_native_pvp_and_group_bot_sources(self):
  from backend.content_retirement import SCHEMA
  with api.connect(self.path,True) as db:
   db.execute(SCHEMA);db.execute("INSERT INTO content_retirement_policy VALUES(5,1,'{}',?)",(api.stamp(),))
  first=self.learner(5);self.client=Client(self.server);second=self.learner(5)
  room=first.call('arena',{'action':'create','scope':'all','requestKey':secrets.token_hex(12)})
  self.assertTrue(first.call('game-claim')['claim']['sourceAvailable'])
  join=second.call('arena',{'action':'join','code':room['code'],'requestKey':secrets.token_hex(12)})
  first.call('arena',{'action':'accept',**room});self.server.arena.rooms[room['code']]['readyAt']=0
  current=first.call('arena',{'action':'state',**room});self.assertEqual(current['status'],'playing')
  self.assertEqual(current['battle']['questions'][0]['responseMode'],'choice');self.assertNotIn('answer',current['battle']['questions'][0])
  first.call('arena',{'action':'leave',**room});second.call('arena',{'action':'leave',**join})
  bank.attach_server(self.server)
  self.assertEqual(first.call('group-games/catalogue')['sourceStatus'],'source-checked-teacher-pending')
  play=first.call('group-games/rooms',{'mode':'capture_flag','playMode':'bot','public':False,'requestKey':secrets.token_hex(12)})
  q=play['room']['question'];self.assertEqual(q['responseMode'],'choice');self.assertNotIn('answer',q)
 def test_export_contains_same_pinned_figure_and_single_summary(self):
  from backend.practice_export import snapshot_item
  with api.connect(self.path) as db:
   row=db.execute("SELECT v.*,q.question_code,t.title topic_title,1 position FROM question_versions v JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id WHERE q.question_code='sgk-free-g5-r815'").fetchone()
   payload=snapshot_item(db,{'exam_id':0,'grade_level':5,'response_mode':'choice'},row,'main',Path(bank.__file__).parents[1]/'frontend')
   self.assertEqual(payload['lesson']['solutionMode'],'summary');self.assertEqual(len(payload['lesson']['sections']),1)
   asset=next(iter(payload['assets'].values()));self.assertIn(b'class="bicycle"',__import__('base64').b64decode(asset['data']))
 def test_games_no_public_answer_leak_and_all_grade_pools(self):
  from backend.group_games import GroupGames
  from backend.boss_core import public_question
  with api.connect(self.path) as db:
   for grade in range(1,6):
    for difficulty in range(3):
     qs=arena_questions(db,grade,difficulty);self.assertEqual(len(qs),20);self.assertTrue(all(q['responseMode']=='choice' and q['grade']==grade and q['answer'] in q['options'] for q in qs))
    source=bank.GroupSource(self.path);qs=source.select(grade,'animal_race');self.assertGreaterEqual(len(qs),20)
    for q in qs:self.assertFalse(set(public_question(q))&{'answer','steps','gradingRule','summary','choiceRationales'})
   revision,qs=bank.boss_questions(db);self.assertTrue(revision);self.assertEqual(len(qs),500)
 def test_image_integrity_and_bicycle_geometry(self):
  from xml.etree import ElementTree as ET
  pack=json.loads(self.package.read_bytes());q=next(q for q in pack['questions'] if q['id']=='sgk-free-g5-r815');a=pack['assets'][q['imageSha']];root=ET.fromstring(a['text']);parts={n.get('class'):n for n in root.iter() if n.get('class')}
  with api.connect(self.path) as db:
   rendered=bank.image(db,q['imageSha']);self.assertEqual(rendered['captionMode'],'compact');self.assertTrue(rendered['caption'])
  self.assertEqual(parts['rear-wheel'].get('cy'),parts['front-wheel'].get('cy'));self.assertEqual(parts['rear-wheel'].get('r'),parts['front-wheel'].get('r'))
  self.assertEqual(parts['fork'].get('d'),'M177 70L200 105');self.assertTrue(parts['rear-triangle'].get('d').endswith('Z'));self.assertTrue(parts['front-triangle'].get('d').endswith('Z'))
  for sha,asset in pack['assets'].items():
   self.assertEqual(hashlib.sha256(asset['text'].encode()).hexdigest(),sha);ET.fromstring(asset['text']);scene=asset['scene']
   if scene['kind']=='pie':self.assertAlmostEqual(sum(v for _,v in scene['values']),100)
   if scene['kind']=='rectangle':self.assertAlmostEqual(scene['a']/scene['b'],scene['ratio'])
 def test_game_batch_matches_individual_access_and_rechecks_withdrawal_and_pin(self):
  with api.connect(self.path) as db:
   db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
   for grade in range(1,6):
    expected={r['version_id'] for level in (-1,0,1) for r in bank.game_rows(db,grade,level) if bank.allowed(db,r['version_id'],purpose='arena',public_game=True)}
    self.assertEqual({r['version_id'] for r in bank.game_candidates(db,grade,(-1,0,1))},expected)
   selected=bank.game_candidates(db,5,(-1,0))[:2];self.assertEqual(len(selected),2)
  with api.connect(self.path,True) as db:
   db.execute("UPDATE question_versions SET status='draft' WHERE id=?",(selected[0]['version_id'],))
   meta=json.loads(selected[1]['metadata_json']);meta['stem']='Nội dung đổi nhưng chưa duyệt lại mã băm'
   db.execute('UPDATE sgk_editorial_versions SET metadata_json=? WHERE version_id=?',(json.dumps(meta),selected[1]['version_id']))
  with api.connect(self.path) as db:
   db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
   ids={r['version_id'] for r in bank.game_candidates(db,5,(-1,0))}
   for row in selected:self.assertNotIn(row['version_id'],ids);self.assertFalse(bank.allowed(db,row['version_id'],purpose='arena',public_game=True))
 def test_game_batch_excludes_live_supplement_collision_after_cache_warm(self):
  with api.connect(self.path) as db:
   db.execute('PRAGMA query_only=ON');db.execute('BEGIN');row=bank.game_candidates(db,5,(-1,0))[0]
  with api.connect(self.path,True) as db:
   db.execute("INSERT INTO sgk_lesson_supplement_batches_v1 VALUES('collision-test','fixture','user-confirmed-localhost','pending','2026-12-07T00:00:00Z')")
   db.execute('INSERT INTO sgk_lesson_supplements_v1 VALUES(?,?,?,?,?,?,?,?,?,?,?)',('collision-test',row['version_id'],5,row['topic_key'],0,'ready',row['pin_sha256'],row['metadata_json'],row['image_sha'],'fixture-lesson','collision-test'))
  with api.connect(self.path) as db:
   db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
   self.assertFalse(bank.allowed(db,row['version_id'],purpose='arena',public_game=True))
   self.assertNotIn(row['version_id'],{r['version_id'] for r in bank.game_candidates(db,5,(-1,0))})
