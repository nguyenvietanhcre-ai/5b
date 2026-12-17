import unittest
from unittest.mock import patch
from test_storage import FakeStorage
import sqlite_storage
from sqlite_storage import StorageDatabase
from backend import platform_api as api,practice_inventory_cache as cache


class PublicSourceKeyTests(unittest.TestCase):
    def setUp(self):
        self.stores=[]
        with cache._lock:cache._cache.clear()
        self.addCleanup(cache._cache.clear)
    def database(self):
        storage=FakeStorage();self.addCleanup(storage.db.close);self.stores.append(storage)
        storage.db.executescript("CREATE TABLE practice_inventory_revision_v1(id INTEGER PRIMARY KEY,identity TEXT,generation INTEGER);INSERT INTO practice_inventory_revision_v1 VALUES(1,'same-cloned-source',1);CREATE TABLE public_metadata_snapshots_v1(source_identity TEXT,generation INTEGER,tag TEXT,payload_json TEXT);")
        return StorageDatabase(storage)
    def test_recycled_object_ids_cannot_share_another_tenants_projection(self):
        one,two=self.database(),self.database()
        with patch.object(sqlite_storage,'id',return_value=7,create=True):
            for database,value in((one,'one'),(two,'two')):
                with database.connect()as db:
                    db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
                    self.assertEqual(cache.get(db,('display',5),lambda:{'source':value}),{'source':value})
    def test_ten_tags_share_one_revision_read_in_one_immutable_snapshot(self):
        database=self.database();storage=self.stores[-1]
        with api.connect(database)as db:
            db.execute('PRAGMA query_only=ON');db.execute('BEGIN');storage.writes.clear()
            for n in range(10):self.assertEqual(db.public_inventory_key(('tag',n))[-1],('tag',n))
        self.assertEqual(len([q for q in storage.writes if q.startswith('SELECT identity,generation')]),1)
    def test_source_write_invalidates_revision_before_the_next_key(self):
        database=self.database();storage=self.stores[-1]
        def write():
            with api.connect(database,True)as db:
                before=db.public_inventory_key('tag')
                db.execute('UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1')
                after=db.public_inventory_key('tag')
                self.assertEqual((before[4],after[4]),(1,2))
        database.run(write)
    def test_native_sqlite_does_not_claim_the_cloud_adapter_hook(self):
        with api.connect(':memory:')as db:self.assertFalse(hasattr(db,'public_inventory_key'))
