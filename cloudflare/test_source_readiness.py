import unittest
from unittest.mock import patch
from test_storage import FakeStorage
from sqlite_storage import StorageDatabase,Connection
import clean_release

class SourceReadinessTests(unittest.TestCase):
 def setUp(self):
  self.storage=FakeStorage();self.addCleanup(self.storage.db.close);self.database=StorageDatabase(self.storage)
  self.storage.db.executescript("CREATE TABLE clean_release_state(id INTEGER PRIMARY KEY,transfer_sha256 TEXT,ready INTEGER);INSERT INTO clean_release_state VALUES(1,'same-seal',1);CREATE TABLE school_source_chunks(name TEXT,part INTEGER,data BLOB,sha256 TEXT,PRIMARY KEY(name,part))WITHOUT ROWID;INSERT INTO school_source_chunks VALUES('qa',0,x'','same'),('qa',1,x'','same');")
 def test_exact_count_survives_insert_delete_replace_and_rollback_without_rescanning(self):
  self.database.transaction(lambda:clean_release.install_count_guard(self.database,Connection(self.database)))
  with patch.object(clean_release,'MANIFEST',{'chunks':2}):
   sql=[];self.storage.db.set_trace_callback(sql.append);self.assertTrue(clean_release.is_ready(self.database));self.storage.db.set_trace_callback(None)
   self.assertFalse(any('count(*)'in q.lower()for q in sql));self.assertEqual(tuple(self.storage.db.execute('SELECT id,transfer_sha256,ready FROM clean_release_state').fetchone()),(1,'same-seal',1))
   self.storage.db.execute("DELETE FROM school_source_chunks WHERE part=1");self.assertFalse(clean_release.is_ready(self.database))
   self.storage.db.execute("INSERT INTO school_source_chunks VALUES('qa',1,x'','same')");self.assertTrue(clean_release.is_ready(self.database))
   self.storage.db.execute("INSERT OR REPLACE INTO school_source_chunks VALUES('qa',1,x'01','new')");self.assertTrue(clean_release.is_ready(self.database))
   def abort():self.storage.db.execute("DELETE FROM school_source_chunks WHERE part=0");raise ValueError('rollback')
   with self.assertRaises(ValueError):self.database.transaction(abort)
   self.assertTrue(clean_release.is_ready(self.database))
 def test_missing_unsealed_and_legacy_counter_fallback_remain_closed_correctly(self):
  with patch.object(clean_release,'MANIFEST',{'chunks':2}):self.assertTrue(clean_release.is_ready(self.database))
  self.storage.db.execute('UPDATE clean_release_state SET ready=0')
  with patch.object(clean_release,'MANIFEST',{'chunks':2}):self.assertFalse(clean_release.is_ready(self.database))
