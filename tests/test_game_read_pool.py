import concurrent.futures
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from backend.game_read_pool import GameReadPool,GameWritePool


class GameReadPoolTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'readers.sqlite3'
        with closing(sqlite3.connect(self.path)) as db:
            with db:db.execute('CREATE TABLE result(value INTEGER)');db.execute('INSERT INTO result VALUES(7)')
        self.pool=GameReadPool(self.path,size=2);self.addCleanup(self.pool.close)

    def test_many_readers_use_exclusive_bounded_leases(self):
        active=set();identities=set();lock=threading.Lock()
        def read(_):
            with self.pool.connect() as db:
                with lock:
                    self.assertNotIn(id(db),active);active.add(id(db));identities.add(id(db))
                value=db.execute('SELECT value FROM result').fetchone()[0]
                time.sleep(.001)
                with lock:active.remove(id(db))
                return value
        with concurrent.futures.ThreadPoolExecutor(max_workers=20) as executor:values=list(executor.map(read,range(100)))
        self.assertEqual(values,[7]*100);self.assertLessEqual(len(identities),2)

    def test_failed_auth_guard_rolls_back_and_does_not_hold_writer(self):
        with self.assertRaises(ValueError):
            with self.pool.connect() as db:
                db.execute('SELECT value FROM result');raise ValueError('Invalid profile')
        with closing(sqlite3.connect(self.path,timeout=.1)) as db:
            with db:db.execute('UPDATE result SET value=8')
        with self.pool.connect() as db:self.assertEqual(db.execute('SELECT value FROM result').fetchone()[0],8)

    def test_snapshot_lease_cannot_modify_durable_results(self):
        with self.assertRaises(sqlite3.OperationalError):
            with self.pool.connect() as db:db.execute('UPDATE result SET value=999')
        with self.pool.connect() as db:self.assertEqual(db.execute('SELECT value FROM result').fetchone()[0],7)

    def test_missing_database_is_not_created_and_write_path_is_rejected(self):
        pool=GameReadPool(self.path.parent/'missing.sqlite3')
        with self.assertRaises(sqlite3.OperationalError):
            with pool.connect():pass
        self.assertFalse(pool.path.exists())
        with self.assertRaises(ValueError):
            with self.pool.connect(write=True):pass

    def test_write_leases_commit_and_rollback_before_reuse(self):
        pool=GameWritePool(self.path);self.addCleanup(pool.close)
        with self.assertRaises(ValueError):
            with pool.connect(True) as db:
                db.execute('UPDATE result SET value=99');raise ValueError('Rejected answer')
        with pool.connect(True) as db:
            self.assertTrue(db.in_transaction)
            self.assertEqual(db.execute('SELECT value FROM result').fetchone()[0],7)
            db.execute('UPDATE result SET value=8')
        with self.pool.connect() as db:self.assertEqual(db.execute('SELECT value FROM result').fetchone()[0],8)

    def test_concurrent_write_leases_never_lose_updates(self):
        pool=GameWritePool(self.path);self.addCleanup(pool.close)
        identities=set()
        def write(_):
            with pool.connect(True) as db:
                identities.add(id(db));db.execute('UPDATE result SET value=value+1')
        with concurrent.futures.ThreadPoolExecutor(max_workers=20) as executor:list(executor.map(write,range(100)))
        self.assertEqual(len(identities),1)
        with self.pool.connect() as db:self.assertEqual(db.execute('SELECT value FROM result').fetchone()[0],107)
