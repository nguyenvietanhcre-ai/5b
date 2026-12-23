import base64,hashlib,json,unittest
from unittest.mock import patch
from test_storage import FakeStorage
from sqlite_storage import StorageDatabase
from backend.platform_api import APIError
import content_release as release

class ContentReleaseTests(unittest.TestCase):
 def setUp(self):
  self.storage=FakeStorage();self.addCleanup(self.storage.db.close)
  self.database=StorageDatabase(self.storage);self.database.initialize()
  self.body=json.dumps({'action':'part','index':0,'rows':[{'table':'local_lesson_assets','values':['a'*64,'image/svg+xml',{'base64':base64.b64encode(b'<svg/>').decode()}],
       'sha256':release.digest(['text','a'*64,'text','image/svg+xml','blob',b'<svg/>'.hex().upper()])}]},sort_keys=True,separators=(',',':')).encode()
  rowhash=release.digest(['text','a'*64,'text','image/svg+xml','blob',b'<svg/>'.hex().upper()])
  self.manifest={'tables':{'local_lesson_assets':{'columns':['sha256','mime','payload'],'pk':['sha256'],'beforeCount':0,'count':1,'sha256':hashlib.sha256(rowhash.encode()).hexdigest()}},
   'parts':[{'bytes':len(self.body),'sha256':hashlib.sha256(self.body).hexdigest()}],'maxInsertRows':100}
  self.seal();p=patch.object(release,'MANIFEST',self.manifest);p.start();self.addCleanup(p.stop)
 def seal(self):
  self.id=hashlib.sha256(json.dumps({k:v for k,v in self.manifest.items()if k!='id'},sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest();self.manifest['id']=self.id
 def call(self,body):return release.dispatch(self.database,self.id,json.dumps(body).encode())
 def test_append_exact_retry_audit_and_finalize_preserve_schema_and_roots(self):
  old=self.storage.db.execute("SELECT type,name,sql FROM sqlite_master WHERE tbl_name NOT IN('_content_release_v1','_content_release_audits_v1') ORDER BY type,name").fetchall()
  self.call({'action':'begin'});first=release.dispatch(self.database,self.id,self.body)
  self.assertEqual(first['inserted'],1);self.assertEqual(first['next'],1)
  self.assertTrue(release.dispatch(self.database,self.id,self.body)['replayed'])
  with self.assertRaises(APIError):self.call({'action':'finalize'})
  self.call({'action':'audit','table':'local_lesson_assets'})
  self.assertEqual(self.call({'action':'finalize'})['complete'],1)
  self.assertEqual(self.storage.db.execute("SELECT type,name,sql FROM sqlite_master WHERE tbl_name NOT IN('_content_release_v1','_content_release_audits_v1') ORDER BY type,name").fetchall(),old)
  self.assertFalse(self.storage.db.execute('PRAGMA foreign_key_check').fetchall())
  for table in ['family_accounts','accounts','students']:self.assertEqual(self.storage.db.execute('SELECT COUNT(*)FROM '+table).fetchone()[0],0)
 def test_disabled_unpinned_and_learner_table_manifest_are_rejected(self):
  with self.assertRaises(APIError):release.dispatch(self.database,'',b'{"action":"begin"}')
  with self.assertRaises(APIError):release.dispatch(self.database,'e'*64,b'{"action":"begin"}')
  self.manifest['tables']['accounts']=self.manifest['tables']['local_lesson_assets']
  self.seal()
  with self.assertRaises(APIError):self.call({'action':'begin'})
  self.assertIsNone(release.state(self.database))
 def test_part_conflict_never_overwrites_and_rolls_back_cursor(self):
  self.call({'action':'begin'})
  self.storage.db.execute('INSERT INTO local_lesson_assets VALUES(?,?,?)',('a'*64,'image/svg+xml',b'<svg>different</svg>'))
  with self.assertRaises(APIError):release.dispatch(self.database,self.id,self.body)
  self.assertEqual(release.state(self.database)['next'],0)
  self.assertEqual(self.storage.db.execute('SELECT payload FROM local_lesson_assets').fetchone()[0],b'<svg>different</svg>')
 def test_invalid_digest_and_invalid_part_order_have_no_side_effect(self):
  self.call({'action':'begin'})
  with self.assertRaises(APIError):release.dispatch(self.database,self.id,self.body+b' ')
  bad=json.loads(self.body);bad['index']=1
  with self.assertRaises(APIError):self.call(bad)
  self.assertEqual(self.storage.db.execute('SELECT COUNT(*)FROM local_lesson_assets').fetchone()[0],0)
  self.assertEqual(release.state(self.database)['next'],0)
 def test_existing_learner_stops_begin_without_creating_control_state(self):
  self.storage.db.execute("INSERT INTO students(student_code,full_name,grade_level)VALUES('QA-ONLY','Synthetic learner',5)")
  with self.assertRaises(APIError):self.call({'action':'begin'})
  self.assertIsNone(release.state(self.database))
 def test_later_conflict_rolls_back_the_entire_part(self):
  body=json.loads(self.body);second=dict(body['rows'][0]);second['values']=['b'*64,*second['values'][1:]]
  second['sha256']=release.digest(['text','b'*64,'text','image/svg+xml','blob',b'<svg/>'.hex().upper()]);body['rows'].append(second)
  raw=json.dumps(body,sort_keys=True,separators=(',',':')).encode()
  self.manifest['parts']=[{'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}]
  self.seal()
  self.call({'action':'begin'})
  self.storage.db.execute('INSERT INTO local_lesson_assets VALUES(?,?,?)',('b'*64,'image/svg+xml',b'different'))
  with self.assertRaises(APIError):release.dispatch(self.database,self.id,raw)
  self.assertEqual(release.state(self.database)['next'],0)
  self.assertFalse(self.storage.db.execute('SELECT 1 FROM local_lesson_assets WHERE sha256=?',('a'*64,)).fetchone())
  self.assertEqual(self.storage.db.execute('SELECT payload FROM local_lesson_assets WHERE sha256=?',('b'*64,)).fetchone()[0],b'different')

if __name__=='__main__':unittest.main()
