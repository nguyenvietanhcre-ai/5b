import hashlib,json,unittest
from unittest.mock import patch
from test_storage import FakeStorage
from sqlite_storage import StorageDatabase
from backend.platform_api import APIError
import delta_release as delta

class DeltaReleaseTests(unittest.TestCase):
 def setUp(self):
  self.storage=FakeStorage();self.database=StorageDatabase(self.storage)
  self.storage.exec('CREATE TABLE synthetic(id INTEGER PRIMARY KEY,value TEXT)');self.storage.exec("INSERT INTO synthetic VALUES(2,'obsolete')")
  self.rows=[{'index':0,'kind':'rows','rows':[{'table':'synthetic','values':[{'integer':'9007199254740993'},'Mầm'],'sha256':delta.digest(['integer','9007199254740993','text','Mầm'])}]},{'index':1,'kind':'prune','table':'synthetic','keys':[delta.digest(['integer','9007199254740993'])]}]
  self.raw=[json.dumps(x,ensure_ascii=False,separators=(',',':')).encode()for x in self.rows]
  self.manifest={'id':'source-qa','tables':{'synthetic':{'sql':'CREATE TABLE synthetic(id INTEGER PRIMARY KEY,value TEXT)','columns':['id','value'],'pk':['id']}},'indexes':[],'triggers':[],'segments':[{'bytes':len(x),'sha256':hashlib.sha256(x).hexdigest()}for x in self.raw]}
  self.patch=patch.multiple(delta,MANIFEST=self.manifest);self.patch.start();self.init=patch.object(self.database,'initialize',lambda:None);self.init.start();self.book=patch('transfer.bookmark',return_value='local-qa-bookmark');self.book.start()
 def tearDown(self):self.book.stop();self.init.stop();self.patch.stop();self.storage.db.close()
 def test_import_replay_and_prune_preserve_int64_and_unicode(self):
  delta.begin(self.database);delta.apply(self.database,self.raw[0]);self.assertTrue(delta.apply(self.database,self.raw[0])['replayed']);delta.apply(self.database,self.raw[1]);delta.finalize(self.database)
  self.assertEqual(self.storage.db.execute('SELECT * FROM synthetic').fetchall(),[(9007199254740993,'Mầm')]);self.assertTrue(delta.ready(self.database,'source-qa'))
 def test_checksum_and_order_rejections_do_not_advance(self):
  delta.begin(self.database)
  for raw in [self.raw[0]+b' ',self.raw[1]]:
   with self.assertRaises(APIError):delta.apply(self.database,raw)
  self.assertEqual(delta.state(self.database)['next'],0)
 def test_daily_budget_stops_without_writing_payload(self):
  delta.begin(self.database);self.storage.exec('UPDATE _release_delta_state SET writes=75000')
  with self.assertRaises(APIError)as error:delta.apply(self.database,self.raw[0])
  self.assertEqual(error.exception.status,429);self.assertEqual(self.storage.db.execute('SELECT count(*) FROM synthetic').fetchone()[0],1)
 def test_unchanged_row_is_never_updated(self):
  self.storage.exec('DELETE FROM synthetic');self.storage.exec('INSERT INTO synthetic VALUES(?,?)',9007199254740993,'Mầm');delta.begin(self.database)
  result=delta.apply(self.database,self.raw[0]);self.assertEqual(result['changedRows'],0)
