"""Transparent root storage proxy; no eager consumption or SQL parsing."""
from backend.sql_metrics import Collector, CURRENT, label_for, safe_add


class MeterCursor:
    def __init__(self, cursor, collector, label):
        self.inner, self.collector, self.label = cursor, collector, label
        self.read = self.written = 0
        self.partial = True
        self.unknown = False
        safe_add(collector, label, partialCursors=1)
        self.sample()

    def __getattr__(self, name): return getattr(self.inner, name)

    def sample(self, complete=False):
        try:
            read, written = int(self.inner.rowsRead), int(self.inner.rowsWritten)
            safe_add(self.collector, self.label, rowsRead=max(0,read-self.read), rowsWritten=max(0,written-self.written))
            self.read, self.written = max(self.read,read), max(self.written,written)
        except Exception:
            if not self.unknown:
                safe_add(self.collector, self.label, unknownRows=1)
                self.unknown = True
        if complete and self.partial:
            self.partial = False
            safe_add(self.collector, self.label, partialCursors=-1)

    def __iter__(self):
        complete = False
        try:
            yield from self.inner
            complete = True
        except BaseException:
            safe_add(self.collector, self.label, consumeErrors=1)
            raise
        finally: self.sample(complete)

    def raw(self): return MeterIterator(self.inner.raw(), self)

    def next(self):
        try:
            value = self.inner.next()
            self.sample(bool(value.done))
            return value
        except BaseException:
            safe_add(self.collector,self.label,consumeErrors=1);self.sample(); raise

    def toArray(self):
        try:
            value = self.inner.toArray(); self.sample(True); return value
        except BaseException:
            safe_add(self.collector,self.label,consumeErrors=1);self.sample(); raise

    def one(self):
        try:
            value = self.inner.one(); self.sample(True); return value
        except BaseException:
            safe_add(self.collector,self.label,consumeErrors=1);self.sample(); raise


class MeterIterator:
    def __init__(self, inner, owner): self.inner, self.owner = inner, owner
    def __iter__(self):
        complete = False
        try:
            yield from self.inner
            complete = True
        except BaseException:
            safe_add(self.owner.collector,self.owner.label,consumeErrors=1)
            raise
        finally: self.owner.sample(complete)
    def next(self):
        try:
            value = self.inner.next(); self.owner.sample(bool(value.done)); return value
        except BaseException:
            safe_add(self.owner.collector,self.owner.label,consumeErrors=1);self.owner.sample(); raise
    def toArray(self):
        try:
            value = self.inner.toArray(); self.owner.sample(True); return value
        except BaseException:
            safe_add(self.owner.collector,self.owner.label,consumeErrors=1);self.owner.sample(); raise


class MeterSql:
    def __init__(self, inner, collector): self.inner, self.collector = inner, collector
    def __getattr__(self, name): return getattr(self.inner, name)
    def exec(self, *args):
        if not self.collector.enabled: return self.inner.exec(*args)
        label = label_for(self.collector)
        safe_add(self.collector, label, execAttempts=1)
        try: cursor = self.inner.exec(*args)
        except BaseException:
            safe_add(self.collector, label, execErrors=1, unknownRows=1)
            raise
        try: return MeterCursor(cursor, self.collector, label)
        except Exception:
            safe_add(self.collector, label, unknownRows=1)
            return cursor


class MeterStorage:
    def __init__(self, inner, collector):
        self.inner, self.collector = inner, collector
        self.sql = MeterSql(inner.sql, collector)
    def __getattr__(self, name): return getattr(self.inner, name)


def wrap(storage, collector):
    return storage if isinstance(storage, MeterStorage) else MeterStorage(storage, collector)
