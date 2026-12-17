import json,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack
from backend import public_metadata as meta,platform_api as api

class PublicMetadataPreparationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.path=Path(self.tmp.name)/'public.sqlite3'
        with sqlite3.connect(self.path)as db:db.executescript("CREATE TABLE practice_inventory_revision_v1(id INTEGER PRIMARY KEY,identity TEXT,generation INTEGER);INSERT INTO practice_inventory_revision_v1 VALUES(1,'test-source',1);CREATE TABLE public_metadata_snapshots_v1(source_identity TEXT,generation INTEGER,tag TEXT,payload_json TEXT,created_at TEXT,PRIMARY KEY(source_identity,generation,tag));")
    def builders(self):
        s=ExitStack();self.addCleanup(s.close)
        for module,name in [('backend.sgk_free_bank','_rows'),('backend.platform_api','published_lessons'),('backend.public_metadata','stock'),('backend.public_metadata','legacy_stock'),('backend.public_metadata','allocation_index'),('backend.practice_exports','inventory'),('backend.practice_options','display')]:
            s.enter_context(patch(module+'.'+name,side_effect=lambda db,grade:[{'grade':grade,'public':'source-only'}]))
        s.enter_context(patch('backend.practice_options._schools',return_value=[{'public':'school-display'}]))
    def test_one_committed_snapshot_per_tick_then_no_writes_and_restart_reuse(self):
        self.builders()
        for n in range(8):
            self.assertEqual(meta.warm(self.path,grades=(5,),limit=1),1)
            with sqlite3.connect(self.path)as db:self.assertEqual(db.execute('SELECT count(*)FROM public_metadata_snapshots_v1').fetchone()[0],n+1)
        self.assertEqual(meta.warm(self.path,grades=(5,),limit=1),0)
        with api.connect(self.path)as db:self.assertEqual(meta.lookup(db,('allocation-index',5)),[{'grade':5,'public':'source-only'}])
        with sqlite3.connect(self.path)as db:db.execute('UPDATE practice_inventory_revision_v1 SET generation=2')
        with api.connect(self.path)as db:self.assertIsNone(meta.lookup(db,('allocation-index',5)))
        self.assertEqual(meta.warm(self.path,grades=(5,),limit=1),1)
    def test_source_revision_change_during_build_does_not_publish_stale_projection(self):
        self.builders()
        def changed(db,grade):
            with sqlite3.connect(self.path)as writer:writer.execute('UPDATE practice_inventory_revision_v1 SET generation=2')
            return []
        # WAL allows the external editor to commit while this read snapshot lives.
        with sqlite3.connect(self.path)as db:db.execute('PRAGMA journal_mode=WAL')
        with patch('backend.sgk_free_bank._rows',side_effect=changed):self.assertEqual(meta.warm(self.path,grades=(5,),limit=1),0)
        with sqlite3.connect(self.path)as db:self.assertEqual(db.execute('SELECT count(*)FROM public_metadata_snapshots_v1').fetchone()[0],0)
