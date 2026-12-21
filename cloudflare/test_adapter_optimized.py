"""Explicit writer/unused-result contracts; no paid provider calls."""
import sqlite3,sys,unittest
from pathlib import Path
sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1])]
import test_storage as original
from sqlite_storage import Connection,REQUEST_SCOPE,NeedsExternal,StorageDatabase
from request_policy import known_writer
from backend import platform_api as api
from backend.sql_commands import discard
from backend.transaction_memo import TransactionMemo
from backend.sql_metrics import scope

class WriterContracts(original.StorageTests):
 def setUp(self):
  super().setUp();self.database.enable_room_journal();self.database.resultless_enabled=True
 def test_known_writer_runs_callback_once_without_a_preflight_read(self):
  calls=[]
  def request():
   calls.append(1)
   with self.database.connect()as db:db.execute('SELECT count(*)FROM ledger').fetchone()
   with self.database.connect(True)as db:db.execute("INSERT OR IGNORE INTO ledger VALUES(1,'written')")
  self.database.metrics.configure(enabled=True,live_cursor=False)
  with scope(self.database.metrics,'http.exam'):self.database.run(request,known_writer=True)
  self.assertEqual(len(calls),1);self.assertEqual(self.rows(),[(1,'written')])
  self.assertEqual(self.database.metrics.snapshot()['series']['http.exam']['replays'],0)
 def test_unknown_writer_keeps_original_preflight_and_replay(self):
  calls=[]
  def request():
   calls.append(1)
   with self.database.connect()as db:db.execute('SELECT count(*)FROM ledger').fetchone()
   with self.database.connect(True)as db:db.execute("INSERT OR IGNORE INTO ledger VALUES(1,'written')")
  self.database.run(request)
  self.assertEqual(len(calls),2);self.assertEqual(self.rows(),[(1,'written')])
 def test_external_preparation_is_outside_transaction_then_rechecked(self):
  calls=[];performed=[];key=('synthetic external preparation',)
  def external():
   performed.append(REQUEST_SCOPE.get().transaction)
   return True
  def request():
   calls.append(1)
   if key not in REQUEST_SCOPE.get().crypto:raise NeedsExternal(key,external)
   with self.database.connect(True)as db:db.execute("INSERT INTO ledger VALUES(1,'once')")
  self.database.run(request,known_writer=True)
  self.assertEqual(performed,[False]);self.assertEqual(len(calls),2);self.assertEqual(self.rows(),[(1,'once')])
 def test_known_writer_commit_boundary_preserves_only_committed_segment(self):
  def request():
   with self.database.connect(True)as db:
    if not db.execute('SELECT 1 FROM ledger WHERE id=1').fetchone():
     db.execute("INSERT INTO ledger VALUES(1,'committed')");db.commit()
    db.execute("INSERT INTO ledger VALUES(2,'rejected')");raise api.APIError('rejected')
  with self.assertRaises(api.APIError):self.database.run(request,known_writer=True)
  self.assertEqual(self.rows(),[(1,'committed')])
 def test_declared_resultless_skips_only_metadata_query(self):
  before=len(self.storage.writes)
  def request():
   with self.database.connect(True)as raw:
    self.assertIsNone(discard(TransactionMemo(raw),"INSERT INTO ledger VALUES(1,'discarded')"))
  self.database.run(request,known_writer=True)
  statements=self.storage.writes[before:]
  self.assertEqual(sum(s.startswith('INSERT INTO ledger')for s in statements),1)
  self.assertFalse(any('last_insert_rowid()'in s for s in statements));self.assertEqual(self.rows(),[(1,'discarded')])
 def test_default_metadata_keeps_changes_and_identity_with_trigger(self):
  self.storage.exec('CREATE TABLE audit(id INTEGER PRIMARY KEY)')
  self.storage.exec('CREATE TRIGGER ledger_audit AFTER INSERT ON ledger BEGIN INSERT INTO audit VALUES(NEW.id);END')
  def request():
   with self.database.connect(True)as db:
    first=db.execute("INSERT INTO ledger VALUES(1,'default')")
    self.assertEqual((first.lastrowid,first.rowcount),(1,1))
    self.assertIsNone(db.execute_discard("INSERT INTO ledger VALUES(2,'discarded')"))
  self.database.run(request,known_writer=True)
  self.assertEqual(self.storage.db.execute('SELECT count(*)FROM audit').fetchone()[0],2)
 def test_metadata_flag_rollback_keeps_resultless_sql_and_legacy_cost(self):
  self.database.resultless_enabled=False;before=len(self.storage.writes)
  self.database.run(lambda:discard(Connection(self.database),"INSERT INTO ledger VALUES(1,'legacy metadata')"),known_writer=True)
  self.assertTrue(any('last_insert_rowid()'in s for s in self.storage.writes[before:]));self.assertEqual(len(self.rows()),1)
 def test_discard_invalidates_request_memo_and_preserves_int64(self):
  def request():
   with self.database.connect(True)as raw:
    memo=TransactionMemo(raw)
    self.assertEqual(memo.execute('SELECT count(*)FROM ledger').fetchone()[0],0)
    discard(memo,'INSERT INTO ledger VALUES(?,?)',(2**63-1,'giữ nguyên'))
    self.assertEqual(memo.execute('SELECT count(*)FROM ledger').fetchone()[0],1)
  self.database.run(request,known_writer=True)
  self.assertEqual(self.rows(),[(2**63-1,'giữ nguyên')])
 def test_resultless_learning_namespace_never_targets_main(self):
  from learning_storage import LearningDatabase,LearningConnection
  self.storage.exec('CREATE TABLE native_learning_accounts(id INTEGER PRIMARY KEY,label TEXT)')
  self.database.run(lambda:LearningConnection(LearningDatabase(self.database)).execute_discard('INSERT INTO accounts(id,label)VALUES(?,?)',(77,'namespace QA')),known_writer=True)
  self.assertEqual(self.storage.db.execute('SELECT label FROM native_learning_accounts WHERE id=77').fetchone()[0],'namespace QA')
  self.assertFalse(self.storage.db.execute('SELECT 1 FROM accounts WHERE id=77').fetchone())
 def test_resultless_select_is_rejected(self):
  with self.assertRaises(ValueError):self.database.run(lambda:discard(TransactionMemo(Connection(self.database)),'SELECT 1'),known_writer=True)
 def test_forwarded_method_never_bypasses_an_interposed_policy_wrapper(self):
  raw=Connection(self.database)
  class Policy:
   def __getattr__(self,name):return getattr(raw,name)
   def execute(self,sql,parameters=()):raise api.APIError('synthetic write policy',403)
  for db in(Policy(),TransactionMemo(Policy())):
   with self.subTest(wrapper=type(db).__name__):
    with self.assertRaises(api.APIError):self.database.run(lambda:discard(db,"INSERT INTO ledger VALUES(1,'forbidden')"),known_writer=True)
  self.assertEqual(self.rows(),[])

class RoutePolicy(unittest.TestCase):
 def test_only_listed_sql_writers_are_selected(self):
  paths=['/api/v1/arena','/api/staff/email/prepare','/api/v1/exams/12/answers',
   '/api/v1/school-exams/attempts/'+'a'*32+'/submit','/api/v1/practice-ai/jobs/'+'a'*32+'/confirm']
  for path in paths:
   with self.subTest(path=path):self.assertTrue(known_writer('POST',path));self.assertFalse(known_writer('GET',path))
 def test_provider_auth_purchase_unknown_and_lookalikes_keep_preflight(self):
  for path in('/api/v1/practice-ai/jobs/'+'a'*32+'/process','/api/family/login','/api/staff/login',
   '/api/family/cart/checkout','/api/webhooks/sepay','/api/v1/arena/extra','/api/staff/email/prepare/','/api/v1/exams/12/answers/extra'):
   with self.subTest(path=path):self.assertFalse(known_writer('POST',path))

if __name__=='__main__':unittest.main()
