"""Transparent root storage proxy; no eager consumption or SQL parsing."""
import json
from backend.sql_metrics import Collector, CURRENT, label_for, safe_add


_JS_STATS = None


def live_stats(cursor):
    """Pinned SDK's public conversion retains the original live JS cursor."""
    from workers import python_to_rpc
    if _JS_STATS is None: raise RuntimeError('SQL statistics accessor unavailable')
    return _JS_STATS(python_to_rpc(cursor))


class CloudCollector(Collector):
    """Cloud-only accounting mode/epoch. Holds no cursor or request payload."""
    def __init__(self, enabled=False, engine='workerd', limit=256):
        super().__init__(enabled, engine, limit)
        self.live_cursor = False
        self.epoch = 0
        self.counter_reader = live_stats
        self._reader_ready = False

    def prepare_reader(self):
        # Module loading can suspend in the SDK: resolve before any SQL cursor
        # exists, never between exec() and consumption or in transactionSync.
        global _JS_STATS
        if not self.enabled or not self.live_cursor or self._reader_ready: return
        self._reader_ready = True
        if self.counter_reader is not live_stats: return
        try:
            if _JS_STATS is None:
                from workers import import_from_javascript
                _JS_STATS = import_from_javascript('cursor_stats.mjs').snapshot
        except Exception:
            pass  # Each affected cursor marks unknown; business SQL still runs.

    def configure(self, *, enabled, live_cursor):
        mode = bool(enabled), bool(live_cursor)
        if mode != (self.enabled, self.live_cursor):
            self.epoch += 1
            self.series.clear()
            self.dropped = 0
        self.enabled, self.live_cursor = mode

    def snapshot(self):
        result = super().snapshot()
        result['accountingMode'] = ('disabled' if not self.enabled else
                                   'live-cursor-v2' if self.live_cursor else 'legacy-cached-unreliable')
        result['measurementEpoch'] = {'processStartedAt':self.started, 'generation':self.epoch}
        incomplete = any(row['unknownRows'] or row['partialCursors'] for row in result['series'].values())
        result['rowAccounting'] = ('unreliable' if not self.live_cursor or not self.enabled else
                                   'lower-bound' if incomplete or result['dropped'] else 'observed-complete')
        if len(json.dumps(result,separators=(',',':')).encode()) > 65536:
            result['series'] = {}
            result['dropped'] += 1
            result['truncated'] = True
            result['rowAccounting'] = 'lower-bound' if self.live_cursor and self.enabled else 'unreliable'
        return result


class MeterCursor:
    def __init__(self, cursor, collector, label):
        self.inner, self.collector, self.label = cursor, collector, label
        self.read = self.written = 0
        self.partial = True
        self.unknown = False
        self.epoch = getattr(collector, 'epoch', None)
        self.reader = collector.counter_reader if getattr(collector, 'live_cursor', False) else None
        safe_add(collector, label, partialCursors=1)
        self.sample()

    def __getattr__(self, name): return getattr(self.inner, name)

    def add(self, **counts):
        if self.epoch == getattr(self.collector, 'epoch', None):
            safe_add(self.collector, self.label, **counts)

    def sample(self, complete=False):
        # A late cursor from the previous window must not alter the new window.
        if self.epoch != getattr(self.collector, 'epoch', None) or not self.collector.enabled:
            return
        try:
            values = self.reader(self.inner) if self.reader is not None else (self.inner.rowsRead, self.inner.rowsWritten)
            read, written = values[0], values[1]
            if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not 0 <= v <= 9007199254740991 or int(v) != v for v in (read,written)):
                raise ValueError('Invalid SQL cursor statistics')
            read, written = int(read), int(written)
            if read < self.read or written < self.written:
                raise ValueError('Decreasing SQL cursor statistics')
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
        except GeneratorExit:
            raise
        except BaseException:
            self.add(consumeErrors=1)
            raise
        finally: self.sample(complete)

    def raw(self):
        try: return MeterIterator(self.inner.raw(), self)
        except BaseException:
            self.add(consumeErrors=1);self.sample();raise

    def next(self):
        try:
            value = self.inner.next()
            self.sample(bool(value.done))
            return value
        except BaseException:
            self.add(consumeErrors=1);self.sample(); raise

    def toArray(self):
        try:
            value = self.inner.toArray(); self.sample(True); return value
        except BaseException:
            self.add(consumeErrors=1);self.sample(); raise

    def one(self):
        try:
            value = self.inner.one(); self.sample(True); return value
        except BaseException:
            self.add(consumeErrors=1);self.sample(); raise


class MeterIterator:
    def __init__(self, inner, owner): self.inner, self.owner = inner, owner
    def __iter__(self):
        complete = False
        try:
            yield from self.inner
            complete = True
        except GeneratorExit:
            raise
        except BaseException:
            self.owner.add(consumeErrors=1)
            raise
        finally: self.owner.sample(complete)
    def next(self):
        try:
            value = self.inner.next(); self.owner.sample(bool(value.done)); return value
        except BaseException:
            self.owner.add(consumeErrors=1);self.owner.sample(); raise
    def toArray(self):
        try:
            value = self.inner.toArray(); self.owner.sample(True); return value
        except BaseException:
            self.owner.add(consumeErrors=1);self.owner.sample(); raise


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
