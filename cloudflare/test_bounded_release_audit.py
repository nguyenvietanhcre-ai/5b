"""The operator must resume safely across requests before opening the tenant."""
import json,unittest,hashlib
from unittest.mock import patch
from test_storage import FakeStorage
from sqlite_storage import StorageDatabase
from backend.platform_api import APIError
import release_audit as legacy
import bounded_release_audit as audit

class BoundedReleaseTests(unittest.TestCase):
 def setUp(self):
  self.storage=FakeStorage();self.addCleanup(self.storage.db.close);self.database=StorageDatabase(self.storage);self.key='c'*40
  self.storage.db.executescript('CREATE TABLE accounts(id INTEGER PRIMARY KEY,value TEXT);CREATE TABLE schema_migrations(name TEXT PRIMARY KEY);')
  self.storage.db.executemany('INSERT INTO accounts VALUES(?,?)',[(i,'private-'+str(i))for i in range(1,36)])
 def baseline(self):
  for _ in range(1000):
   result=audit.begin(self.database,self.key,max_rows=4)
   self.assertLessEqual(result['rowsThisBatch'],4)
   self.assertNotIn('private',json.dumps(result))
   if result['complete']:return result
  self.fail('baseline did not finish')
 def compare(self):
  for _ in range(1000):
   result=audit.compare(self.database,self.key,max_rows=4)
   if result['complete']:return result
   self.assertLessEqual(result['rowsThisBatch'],4)
  self.fail('comparison did not finish')
 def test_resumes_after_restart_and_never_migrates_or_opens_partial(self):
  first=audit.begin(self.database,self.key,'qa-bookmark',max_rows=4);self.assertFalse(first['complete'])
  with self.assertRaises(APIError):audit.require_complete(self.database,self.key)
  with self.assertRaises(APIError):audit.finalize(self.database,self.key)
  self.database=StorageDatabase(self.storage);self.baseline()
  header=audit.require_complete(self.database,self.key);self.assertEqual(header['tables']['accounts']['rowCount'],35)
  self.assertEqual(self.compare()['status'],'passed');self.assertEqual(audit.finalize(self.database,self.key)['status'],'passed')
  self.assertTrue(legacy.is_open(self.database,self.key));self.assertFalse(any('OFFSET'in s for s in self.storage.writes))
 def test_changed_deleted_or_added_business_rows_prevent_opening(self):
  for operation in ["UPDATE accounts SET value='changed'WHERE id=32",'DELETE FROM accounts WHERE id=32',"INSERT INTO accounts VALUES(100,'added')"]:
   with self.subTest(operation=operation):
    self.key=hashlib.sha256(operation.encode()).hexdigest()[:40];self.baseline()
    self.storage.db.execute('SAVEPOINT corruption');self.storage.db.execute(operation)
    self.assertEqual(self.compare()['status'],'failed')
    with self.assertRaises(APIError):audit.finalize(self.database,self.key)
    self.storage.db.execute('ROLLBACK TO corruption');self.storage.db.execute('RELEASE corruption')
 def test_empty_retirement_added_column_migration_and_derived_refresh(self):
  for name in legacy.RETIRED_EMPTY:self.storage.db.execute('CREATE TABLE '+name+'(value TEXT)')
  self.storage.db.executescript("CREATE TABLE public_metadata_snapshots_v1(value TEXT);INSERT INTO public_metadata_snapshots_v1 VALUES('old');")
  self.baseline()
  for name in legacy.RETIRED_EMPTY:self.storage.db.execute('DROP TABLE '+name)
  self.storage.db.executescript("ALTER TABLE accounts ADD COLUMN mark TEXT DEFAULT '{}';INSERT INTO schema_migrations VALUES('next');DELETE FROM public_metadata_snapshots_v1;INSERT INTO public_metadata_snapshots_v1 VALUES('rebuilt');CREATE TABLE student_journey_external(value TEXT);")
  result=self.compare();self.assertEqual(result['status'],'passed');self.assertEqual(set(result['retiredProvenEmptyTables']),legacy.RETIRED_EMPTY)
 def test_composite_integer_blob_keys_and_int64_are_exact(self):
  self.storage.db.execute('CREATE TABLE keyed(name BLOB,part INTEGER,value REAL,PRIMARY KEY(name,part))WITHOUT ROWID')
  self.storage.db.executemany('INSERT INTO keyed VALUES(?,?,?)',[(b'\x00\xff',i,i/3)for i in range(35)])
  self.storage.db.execute("INSERT INTO accounts VALUES(9223372036854775807,'large')")
  self.baseline();self.assertEqual(self.compare()['status'],'passed')
  root=audit.require_complete(self.database,self.key);self.assertEqual(root['tables']['keyed']['rowCount'],35);self.assertEqual(root['tables']['accounts']['rowCount'],36)
 def test_source_proof_is_required_and_large_assets_stay_inside_tenant(self):
  import clean_release
  data=b'Q'*1048576;sha=hashlib.sha256(data).hexdigest()
  self.storage.db.execute('CREATE TABLE school_source_chunks(name TEXT,part INTEGER,data BLOB,sha256 TEXT,PRIMARY KEY(name,part))WITHOUT ROWID')
  self.storage.db.execute('INSERT INTO school_source_chunks VALUES(?,?,?,?)',('qa',0,data,sha))
  self.storage.db.execute('CREATE TABLE local_lesson_assets(id INTEGER PRIMARY KEY,data BLOB)');self.storage.db.execute('INSERT INTO local_lesson_assets VALUES(1,?)',(data,))
  manifest={'chunks':1,'sourceSha256':'qa-seal','files':{'qa':{'parts':[{'bytes':len(data),'sha256':sha}]}}}
  with patch.object(clean_release,'MANIFEST',manifest):
   self.baseline()
   with self.assertRaises(APIError):audit.finalize(self.database,self.key)
   self.assertFalse(legacy.verify_source_batch(self.database,self.key)['sourceBytesDownloaded'])
   self.assertEqual(self.compare()['status'],'passed');self.assertFalse(audit.finalize(self.database,self.key)['accountRowsDownloaded'])
 def test_many_empty_tables_are_bounded_too(self):
  for i in range(100):self.storage.db.execute('CREATE TABLE empty_'+str(i)+'(id)')
  first=audit.begin(self.database,self.key);self.assertLessEqual(first['tablesDone'],32);self.assertFalse(first['complete'])
  self.baseline();self.assertEqual(self.compare()['status'],'passed')
 def test_failed_batch_rolls_back_cursor_and_slices_for_retry(self):
  original=audit.page;calls=0
  def failing(*args):
   nonlocal calls
   calls+=1
   if calls==3:raise RuntimeError('interrupted')
   return original(*args)
  with patch.object(audit,'page',side_effect=failing),self.assertRaises(RuntimeError):audit.begin(self.database,self.key,max_rows=4)
  self.assertIsNone(legacy.get(self.database,self.key));self.baseline();self.assertEqual(self.compare()['status'],'passed')
