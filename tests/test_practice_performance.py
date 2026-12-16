import json,secrets,sqlite3,tempfile,unittest
from pathlib import Path
from contextlib import closing,contextmanager
from unittest.mock import patch
from backend import platform_api as api,practice_exports as practice,practice_inventory_cache as cache,member_entitlements as accounts
from backend.database import initialize
import test_practice_unlocks_v2 as fixtures

class InventoryCacheTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temp=tempfile.TemporaryDirectory();cls.base=Path(cls.temp.name)/'base.sqlite3';initialize(cls.base);api.seed_catalog(cls.base)
 @classmethod
 def tearDownClass(cls):cls.temp.cleanup()
 def setUp(self):
  self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup);self.path=Path(self.folder.name)/'db.sqlite3'
  with closing(sqlite3.connect(self.base)) as a,closing(sqlite3.connect(self.path)) as b:a.backup(b)
 @contextmanager
 def read(self,path=None):
  with api.connect(path or self.path) as db:
   db.execute('PRAGMA query_only=ON');db.execute('BEGIN');yield db
 def test_cache_reuses_only_public_inventory_and_returns_isolated_copies(self):
  with self.read() as db:
   calls=[]
   def build():calls.append(1);return {'topics':[{'id':'one'}]}
   first=cache.get(db,5,build);first['topics'][0]['id']='changed'
   self.assertEqual(cache.get(db,5,build),{'topics':[{'id':'one'}]});self.assertEqual(len(calls),1)
 def test_content_update_invalidates_but_wallet_update_does_not(self):
  calls=[]
  def build():calls.append(1);return {'count':len(calls)}
  with self.read() as db:self.assertEqual(cache.get(db,5,build)['count'],1)
  with api.connect(self.path,True) as db:
   db.execute("UPDATE topics SET title=title||' mới' WHERE id=(SELECT min(id) FROM topics)")
  with self.read() as db:self.assertEqual(cache.get(db,5,build)['count'],2)
  with api.connect(self.path,True) as db:
   db.execute('UPDATE accounts SET vip_expires_at=vip_expires_at')
  with self.read() as db:self.assertEqual(cache.get(db,5,build)['count'],2)
 def test_uncommitted_inventory_cannot_poison_cache_after_rollback(self):
  with api.connect(self.path) as db:
   db.execute('BEGIN');db.execute("UPDATE topics SET title='Nháp' WHERE id=(SELECT min(id) FROM topics)");cache.get(db,5,lambda:{'title':'Nháp'});db.rollback()
  with api.connect(self.path,True) as db:db.execute("UPDATE topics SET title='Đã duyệt' WHERE id=(SELECT min(id) FROM topics)")
  with self.read() as db:self.assertEqual(cache.get(db,5,lambda:{'title':'Đã duyệt'})['title'],'Đã duyệt')
 def test_separate_database_and_grade_do_not_share_cache(self):
  with self.read() as db:
   cache.get(db,5,lambda:{'grade':5});self.assertEqual(cache.get(db,2,lambda:{'grade':2})['grade'],2)
  second=Path(self.folder.name)/'second.sqlite3'
  with closing(sqlite3.connect(self.path)) as a,closing(sqlite3.connect(second)) as b:a.backup(b)
  with self.read(second) as db:self.assertEqual(cache.get(db,5,lambda:{'grade':99})['grade'],99)
 def test_inventory_cache_invalidation_triggers_cover_every_content_table(self):
  with api.connect(self.path) as db:
   triggers=[dict(r)for r in db.execute("SELECT tbl_name,sql FROM sqlite_master WHERE type='trigger' AND name LIKE 'practice_inventory_%'")]
   tables={'questions','question_versions','topics','lessons','sgk_free_batches','sgk_free_questions','sgk_editorial_batches','sgk_editorial_versions','sgk_editorial_patches','member_bank_levels_v1','school_paper_versions','school_paper_items','school_question_versions','lesson_assets','media_assets','sgk_free_assets'}
   for table in tables:
    sql=' '.join(r['sql'].upper()for r in triggers if r['tbl_name']==table)
    for operation in ('INSERT','UPDATE','DELETE'):self.assertIn('AFTER '+operation+' ON '+table.upper(),sql)

 def test_linked_media_changes_invalidate_cache_and_rollback_keeps_old_value(self):
  calls=[]
  def build():calls.append(1);return {'generation':len(calls)}
  with self.read()as db:cache.get(db,('lessons',5),build)
  with api.connect(self.path,True)as db:
   media=db.execute("INSERT INTO media_assets(storage_key,url,mime_type,width,height,byte_size,alt_text)VALUES('qa-media','/qa.svg','image/svg+xml',1,1,1,'QA')").lastrowid
   lesson=db.execute('SELECT min(id)FROM lessons').fetchone()[0];db.execute('INSERT INTO lesson_assets VALUES(?,?)',(lesson,media))
  with self.read()as db:self.assertEqual(cache.get(db,('lessons',5),build)['generation'],2)
  with api.connect(self.path,True)as db:db.execute('DELETE FROM lesson_assets WHERE lesson_id=?AND asset_id=?',(lesson,media));db.rollback()
  with self.read()as db:self.assertEqual(cache.get(db,('lessons',5),build)['generation'],2)
  with api.connect(self.path,True)as db:db.execute("UPDATE media_assets SET alt_text='changed' WHERE id=?",(media,))
  with self.read()as db:self.assertEqual(cache.get(db,('lessons',5),build)['generation'],3)

class PracticeSummaryTests(unittest.TestCase):
 def setUp(self):fixtures.PracticeUnlockTests.setUp(self)
 def test_practice_list_omits_questions_but_full_resume_keeps_answers_cursor_clock(self):
  with api.connect(self.path) as db:ids=[r[0] for r in db.execute("SELECT v.id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE q.grade_id=5 AND v.status='published' LIMIT 3")]
  with patch.object(practice,'pool',return_value=ids):exam=self.client.call('practice-exports',{'kind':'sgk','count':3,'requestKey':secrets.token_hex(10)})['exam']
  key=exam['id'];self.client.call('exams/'+key+'/cursor',{'position':2});self.client.call('practice-sessions/main/'+key+'/pause',{})
  before=self.client.call('exams/'+key)['exam'];summary=self.client.call('session?view=practice')['state']['exams'][key]
  self.assertTrue(summary['summaryOnly']);self.assertNotIn('questions',summary);self.assertNotIn('answers',summary);self.assertEqual(summary['remainingMs'],before['remainingMs'])
  after=self.client.call('exams/'+key)['exam'];self.assertEqual(after['index'],2);self.assertEqual(after['answers'],before['answers']);self.assertEqual(after['remainingMs'],before['remainingMs'])
 def test_cached_catalogue_reads_wallet_fresh_for_each_student(self):
  first=self.client.call('practice-catalogue');fixtures.PracticeUnlockTests.grant(self,'exam_general',3);second=self.client.call('practice-catalogue')
  self.assertEqual(second['balances']['exam_general']['remaining'],first['balances']['exam_general']['remaining']+3)
 def test_content_verification_runs_after_writer_commits(self):
  from backend import practice_exports
  original=practice_exports.inventory;flags=[]
  def inspect(db,grade):
   # A distinct writer succeeds while the inventory read snapshot is open.
   with closing(sqlite3.connect(self.path,timeout=.2)) as other:other.execute('BEGIN IMMEDIATE');other.rollback()
   flags.append(db.in_transaction);return original(db,grade)
  with patch.object(practice_exports,'inventory',side_effect=inspect):self.client.call('practice-catalogue')
  self.assertEqual(flags,[True])
 def test_revocation_during_inventory_read_rejects_response(self):
  original=practice.inventory
  def revoke(db,grade):
   with closing(sqlite3.connect(self.path,timeout=.2)) as other:
    other.execute("UPDATE auth_sessions SET expires_at='2000-01-01T00:00:00Z'");other.commit()
   return original(db,grade)
  with patch.object(practice,'inventory',side_effect=revoke),self.assertRaises(api.APIError) as result:self.client.call('practice-catalogue')
  self.assertEqual(result.exception.status,403);self.assertTrue(result.exception.familyAccessChanged)
