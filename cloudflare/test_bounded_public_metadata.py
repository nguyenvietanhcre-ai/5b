import json,sqlite3,unittest
from unittest.mock import patch
from test_storage import FakeStorage
from backend import sgk_free_bank as bank
from backend.question_access import PIN_KEYS
from sqlite_storage import StorageDatabase,Connection
import bounded_public_metadata as bounded

class BoundedSGKTests(unittest.TestCase):
 def setUp(self):
  self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row;self.addCleanup(self.db.close)
  self.db.executescript('CREATE TABLE questions(id INTEGER PRIMARY KEY,grade_id,topic_id);CREATE TABLE question_versions(id INTEGER PRIMARY KEY,question_id,revision,difficulty,curriculum_week,prompt_json,grading_rule_json,solution_steps_json,hints_json,options_json,status);CREATE TABLE sgk_editorial_batches(revision PRIMARY KEY,active);INSERT INTO sgk_editorial_batches VALUES(1,1);CREATE TABLE sgk_editorial_versions(content_key TEXT,revision,edition,grade,status,version_id,metadata_json,image_sha,pin_sha256,source_level,topic_key,PRIMARY KEY(content_key,revision));')
  for n in range(1,231):
   self.db.execute('INSERT INTO questions VALUES(?,?,?)',(n,3,1));self.db.execute('INSERT INTO question_versions VALUES(?,?,?,?,?,?,?,?,?,?,?)',(n,n,1,1,1,'[]','{}','[]','[]','[]','published'))
   pin=dict(zip(PIN_KEYS,(n,1,3,1,1,1,'[]','{}','[]','[]','[]')));metadata=json.dumps({'stem':'Câu '+str(n),'options':['a','b']},ensure_ascii=False)
   self.db.execute('INSERT INTO sgk_editorial_versions VALUES(?,?,?,?,?,?,?,?,?,?,?)',('key-'+str(n).zfill(4),1,1,3,'ready',n,metadata,'',bank.content_pin(pin,metadata,''),n%2,'topic-'+str(n%3)))
  self.enterContext(patch.object(bank,'active',return_value=True));self.enterContext(patch.object(bank,'editorial',return_value=True))
 def test_bounded_join_preserves_exact_source_columns_order_and_filters(self):
  self.db.execute("UPDATE sgk_editorial_versions SET pin_sha256='changed'WHERE version_id=7")
  self.db.execute("UPDATE question_versions SET status='withdrawn'WHERE id=8")
  self.db.execute("UPDATE sgk_editorial_versions SET metadata_json='{"+'"stem":""'+"}'WHERE version_id=9")
  with patch('backend.question_feedback.exclusions',return_value=({4},{5})):
   for level,topic in [(None,''),(1,''),(None,'topic-1'),(1,'topic-1')]:
    with self.subTest(level=level,topic=topic):
     expected=[{k:r[k]for k in r.keys()if k not in{'pin_'+n for n in PIN_KEYS}}for r in bank._rows(self.db,3,level,topic)]
     sql=[];self.db.set_trace_callback(sql.append);actual=bounded.compact_rows(self.db,3,level,topic);self.db.set_trace_callback(None)
     self.assertEqual(actual,expected);self.assertTrue(all('LIMIT 70'in q and'OFFSET'not in q for q in sql if q.startswith('SELECT s.*')))
     self.assertTrue(all('pin_sha256'in r and'pin_prompt_json'not in r for r in actual))
 def test_latest_revision_and_blank_grade_remain_exact(self):
  self.db.execute("INSERT INTO sgk_editorial_versions SELECT content_key,2,edition,grade,'draft',version_id,metadata_json,image_sha,pin_sha256,source_level,topic_key FROM sgk_editorial_versions WHERE version_id=10")
  with patch('backend.question_feedback.exclusions',return_value=(set(),set())):
   self.assertEqual(len(bounded.compact_rows(self.db,3)),229);self.assertEqual(bounded.compact_rows(self.db,4),[])
 def test_one_pass_pin_pages_do_not_accumulate_in_the_request_memo(self):
  from backend.read_memo import ReadMemo
  from backend.transaction_memo import TransactionMemo
  self.db.execute('PRAGMA query_only=ON');memo=ReadMemo(TransactionMemo(self.db))
  with patch('backend.question_feedback.exclusions',return_value=(set(),set())):self.assertEqual(len(bounded.compact_rows(memo,3)),230)
  self.assertFalse(any('SELECT s.*'in k[0]for k in memo.cache));self.assertFalse(any('SELECT s.*'in k[0]for k in memo.db.cache))
 def test_only_sgk_cache_tags_are_versioned_and_old_rows_are_preserved(self):
  storage=FakeStorage();self.addCleanup(storage.db.close);db=StorageDatabase(storage)
  storage.db.execute('CREATE TABLE public_metadata_snapshots_v1(tag TEXT,payload_json TEXT)');storage.db.execute('INSERT INTO public_metadata_snapshots_v1 VALUES(?,?)',('["sgk-rows",3]','old-derived-cache'))
  def operation():
   conn=Connection(db);self.assertIsNone(conn.execute('SELECT payload_json FROM public_metadata_snapshots_v1 WHERE tag=?',('["sgk-rows",3]',)).fetchone())
   conn.execute('INSERT INTO public_metadata_snapshots_v1 VALUES(?,?)',('["sgk-rows",3]','compact'))
   self.assertEqual(conn.execute('SELECT payload_json FROM public_metadata_snapshots_v1 WHERE tag=?',('["sgk-rows",3]',)).fetchone()[0],'compact')
  db.transaction(operation);self.assertEqual(storage.db.execute('SELECT count(*)FROM public_metadata_snapshots_v1').fetchone()[0],2)
  self.assertEqual(bounded.cache_parameters('SELECT ?',('["sgk-rows",3]',)),('["sgk-rows",3]',));self.assertEqual(bounded.cache_parameters('public_metadata_snapshots_v1',('["lessons",3]',)),('["lessons",3]',))
