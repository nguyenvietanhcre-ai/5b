"""Core transfer integrity, resume and rollback with synthetic rows only."""
import hashlib,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from test_storage import FakeStorage
from sqlite_storage import StorageDatabase
from backend.platform_api import APIError
import core_import

class CoreImportTests(unittest.TestCase):
 def setUp(self):
  self.storage=FakeStorage();self.database=StorageDatabase(self.storage)
  self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'manifest.json';self.path.write_text('{}')
  self.parts=[{'index':0,'statements':['CREATE TABLE synthetic(id INTEGER PRIMARY KEY,value TEXT)']},
              {'index':1,'statements':[{'sql':'INSERT INTO synthetic VALUES(CAST(? AS INTEGER),?)','params':[{'integer':'9007199254740993'},'đúng dữ liệu']}]}]
  self.raw=[json.dumps(p,ensure_ascii=False,separators=(',',':')).encode() for p in self.parts]
  self.manifest={'tables':{'synthetic':1},'segments':[{'bytes':len(b),'sha256':hashlib.sha256(b).hexdigest()} for b in self.raw]}
  self.patch=patch.multiple(core_import,MANIFEST=self.manifest,MANIFEST_PATH=self.path);self.patch.start()
 def tearDown(self):self.patch.stop();self.temp.cleanup();self.storage.db.close()
 def test_checksum_and_order_rejection_leave_empty_database(self):
  with self.assertRaises(APIError):core_import.apply(self.database,self.raw[0]+b' ')
  with self.assertRaises(APIError):core_import.apply(self.database,self.raw[1])
  self.assertEqual(self.storage.db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0],0)
 def test_resume_is_idempotent_and_preserves_int64_and_unicode(self):
  core_import.apply(self.database,self.raw[0]);result=core_import.apply(self.database,self.raw[0]);self.assertTrue(result['resumed'])
  result=core_import.apply(self.database,self.raw[1]);self.assertTrue(result['complete'])
  self.assertEqual(self.storage.db.execute('SELECT * FROM synthetic').fetchone(),(9007199254740993,'đúng dữ liệu'))
  self.assertTrue(core_import.apply(self.database,self.raw[1])['resumed'])
 def test_final_count_failure_rolls_back_segment_and_resume_cursor(self):
  core_import.apply(self.database,self.raw[0]);self.manifest['tables']['synthetic']=2
  with self.assertRaises(APIError):core_import.apply(self.database,self.raw[1])
  self.assertEqual(core_import.progress(self.database),{'next':1,'complete':False})
  self.assertEqual(self.storage.db.execute('SELECT count(*) FROM synthetic').fetchone()[0],0)
 def test_private_audit_detects_int64_and_unicode_changes_without_returning_rows(self):
  for raw in self.raw:core_import.apply(self.database,raw)
  before=core_import.audit(self.database,'synthetic')
  self.assertEqual(before['rows'],1);self.assertNotIn('đúng dữ liệu',json.dumps(before,ensure_ascii=False))
  self.storage.db.execute('UPDATE synthetic SET id=id+1')
  self.assertNotEqual(before['sha256'],core_import.audit(self.database,'synthetic')['sha256'])
  with self.assertRaises(APIError):core_import.audit(self.database,'synthetic; DROP TABLE synthetic')
 def test_source_extension_stays_unready_until_all_new_pinned_files_arrive(self):
  import clean_release,base64
  for raw in self.raw:core_import.apply(self.database,raw)
  def source(value):return {'bytes':len(value),'sha256':hashlib.sha256(value).hexdigest(),'parts':[{'bytes':len(value),'sha256':hashlib.sha256(value).hexdigest()}]}
  first={'chunks':1,'sourceSha256':'first','files':{'first.png':source(b'first')}}
  second={'chunks':2,'sourceSha256':'second','files':{**first['files'],'second.pdf':source(b'second')}}
  with patch.object(clean_release,'MANIFEST',first):
   clean_release.chunks(self.database,{'chunks':[{'name':'first.png','part':0,'data':base64.b64encode(b'first').decode()}]})
   clean_release.finalize(self.database,{'sourceSha256':'first'});self.assertTrue(clean_release.is_ready(self.database))
  with patch.object(clean_release,'MANIFEST',second):
   self.assertFalse(clean_release.state(self.database)['ready'])
   clean_release.chunks(self.database,{'chunks':[{'name':'second.pdf','part':0,'data':base64.b64encode(b'second').decode()}]})
   clean_release.finalize(self.database,{'sourceSha256':'second'});self.assertTrue(clean_release.is_ready(self.database))
