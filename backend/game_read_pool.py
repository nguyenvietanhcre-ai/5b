"""Bounded SQLite leases for read-heavy game snapshots, never shared concurrently."""
import queue
import sqlite3
from .sql_metrics import connect as measured_connect
import threading
from contextlib import contextmanager
from pathlib import Path


class GameReadPool:
    read_only=True
    def __init__(self,path,size=1):
        self.path=Path(path)
        self.idle=queue.LifoQueue()
        self.slots=threading.BoundedSemaphore(size)
        self.lock=threading.Lock()
        self.closed=False

    def __str__(self):return str(self.path)

    @contextmanager
    def connect(self,write=False):
        # Writes retain the existing short-lived connection/transaction path.
        if write:raise ValueError('Use the authoritative write connection')
        with self.slots:
            if self.closed:raise sqlite3.OperationalError('Game reader closed')
            try:db=self.idle.get_nowait()
            except queue.Empty:
                db=measured_connect(self.path.resolve().as_uri()+'?mode=rw',uri=True,timeout=15,check_same_thread=False)
                db.row_factory=sqlite3.Row
                db.execute('PRAGMA foreign_keys=ON')
                if self.read_only:db.execute('PRAGMA query_only=ON')
            try:
                if self.read_only:
                    db.execute('BEGIN')
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise
            finally:
                db.rollback()
                with self.lock:
                    if self.closed:db.close()
                    else:self.idle.put(db)

    def close(self):
        with self.lock:
            self.closed=True
            while True:
                try:self.idle.get_nowait().close()
                except queue.Empty:break


class GameWritePool(GameReadPool):
    """Queue local game writers before SQLite; each lease owns its transaction."""
    read_only=False
    @contextmanager
    def connect(self,write=False):
        if not write:raise ValueError('Use the game read pool for snapshots')
        from .database_concurrency import writer
        with writer(self.path),super().connect(False) as db:
            db.execute('BEGIN IMMEDIATE')
            yield db
