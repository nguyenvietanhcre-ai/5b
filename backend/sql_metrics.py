"""Bounded process-local SQL counters. Never accepts SQL, binds or identities.

Cloud rows are engine observations; Native fetched rows/changes are different
units. Nothing here queries or writes a database. Collection is opt-in.
"""
import contextvars
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from functools import wraps

CURRENT = contextvars.ContextVar('sql_metrics_scope', default=None)
BUCKETS = (1, 5, 20, 100, 500, 2000)
JOBS = frozenset(('alarm','history','boss','trial','journey','metadata','mail','ai','bootstrap'))
FIELDS = ('scopes','failedScopes','httpErrors','execAttempts','execErrors','consumeErrors','rowsRead','rowsWritten',
          'unknownRows','partialCursors','fetchedRows','logicalChanges','memoHits','memoMisses','replays')


def route(path):
    """Only fixed categories leave this function, never path segments."""
    path = str(path).split('?', 1)[0]
    if path == '/__ops/sql-metrics': return 'ops.metrics'
    if path.startswith('/__ops/'): return 'ops.other'
    if path == '/api/health': return 'http.health'
    if path == '/api/grade': return 'http.grade'
    if path == '/api/v1/practice-history': return 'http.history'
    if path.startswith('/api/v1/learning-journey'): return 'http.journey'
    if path.startswith('/api/staff/weekly-reports'): return 'http.reports'
    if path.startswith('/api/family/reports'): return 'http.reports'
    for prefix, label in (('/api/v1/practice-ai/','http.practice-ai'),
                          ('/api/v1/school-exams/','http.school'),
                          ('/api/v1/exams/','http.exam'),
                          ('/api/v1/practice-sessions/','http.practice'),
                          ('/api/v1/boss/','http.boss'),
                          ('/api/v1/group-games/','http.group'),
                          ('/api/v1/arena','http.arena'),
                          ('/api/local-pilot/','http.learning'),
                          ('/api/family/','http.family'),
                          ('/api/trial/','http.trial'),
                          ('/api/staff/','http.staff'),
                          ('/api/website/','http.website'),
                          ('/api/v1/','http.v1')):
        if path.startswith(prefix): return label
    return 'http.other'


LABELS = frozenset(route(p) for p in ('/__ops/sql-metrics','/__ops/x','/api/health','/api/grade',
    '/api/v1/practice-ai/x','/api/v1/school-exams/x','/api/v1/exams/x','/api/v1/practice-sessions/x',
    '/api/v1/boss/x','/api/v1/group-games/x','/api/v1/arena','/api/local-pilot/x','/api/family/x',
    '/api/trial/x','/api/staff/x','/api/website/x','/api/v1/x','/x',
    '/api/v1/practice-history','/api/v1/learning-journey','/api/staff/weekly-reports')) | {'unscoped','overflow','batch.sql','batch.clock','job.rooms','rpc.rooms'} | {'job.'+j for j in JOBS}


class Collector:
    def __init__(self, enabled=False, engine='native', limit=256):
        self.enabled = bool(enabled)
        self.engine = engine if engine in ('native','workerd') else 'native'
        self.limit = max(1, min(256, limit))
        self.started = time.time()
        self.series = {}
        self.dropped = 0
        self.lock = threading.RLock()

    def add(self, label, **counts):
        if not self.enabled: return
        try:
            label = label if label in LABELS else 'unscoped'
            with self.lock:
                if label not in self.series:
                    if len(self.series) >= self.limit:
                        self.dropped += 1
                        return
                    self.series[label] = {**dict.fromkeys(FIELDS, 0), 'elapsedMs':0.0, 'maxMs':0.0, 'latencyBuckets':[0]*7}
                item = self.series[label]
                for key, value in counts.items():
                    if key in FIELDS and isinstance(value, int): item[key] += value
                if 'duration' in counts:
                    value = max(0.0, float(counts['duration']))
                    item['elapsedMs'] += value
                    item['maxMs'] = max(item['maxMs'], value)
                    item['latencyBuckets'][next((i for i,b in enumerate(BUCKETS) if value <= b),6)] += 1
        except Exception:
            # Telemetry must not turn a committed operation into a retry.
            pass

    def snapshot(self):
        with self.lock:
            result = {'version':1, 'enabled':self.enabled, 'engine':self.engine,
                      'processStartedAt':self.started, 'volatile':True,
                      'scope':'one-process-or-durable-object', 'histogramUpperMs':[*BUCKETS,None],
                      'dropped':self.dropped, 'series':{k:{**v,'latencyBuckets':list(v['latencyBuckets'])} for k,v in self.series.items()},
                      'coverage': 'cloud-root-sql' if self.engine=='workerd' else 'native-selected-factories; process-pools-not-aggregated',
                      'units': 'engine-observed-rows-not-commit-outcome' if self.engine=='workerd' else 'execute-calls; fetched-rows; total-changes-not-billed-rows'}
        hidden = ('rowsRead','rowsWritten','unknownRows','partialCursors') if self.engine=='native' else ('fetchedRows','logicalChanges')
        for item in result['series'].values():
            for name in hidden: item.pop(name,None)
        if len(json.dumps(result, separators=(',',':')).encode()) > 65536:
            result['series'] = {}; result['dropped'] += 1; result['truncated'] = True
        return result


NATIVE = Collector(os.environ.get('MAM_TOAN_SQL_METRICS') == '1')


@contextmanager
def scope(collector, label):
    if not collector.enabled:
        yield
        return
    # Nested job scope is exclusive: SQL belongs to the innermost job, avoiding
    # a second copy in the outer alarm/HTTP bucket.
    label = label if label in LABELS else 'unscoped'
    token = CURRENT.set((collector, label))
    began = time.perf_counter()
    failed = False
    try:
        yield
    except BaseException:
        failed = True
        raise
    finally:
        CURRENT.reset(token)
        safe_add(collector, label, scopes=1, failedScopes=int(failed), duration=(time.perf_counter()-began)*1000)


def safe_add(collector, label, **counts):
    try: collector.add(label, **counts)
    except Exception: pass


def label_for(collector):
    current = CURRENT.get()
    return current[1] if current and current[0] is collector else 'unscoped'


def native_count(label, field, value):
    """Single scalar Native update, retaining the collector lock and bounds.

    Read statements and empty fetches need no zero-delta update. Existing
    series avoid allocating and forwarding a kwargs mapping for each counter.
    First use and cardinality overflow still use Collector.add.
    """
    if not NATIVE.enabled or value == 0: return
    try:
        if field not in ('execAttempts','execErrors','fetchedRows','logicalChanges') or type(value) is not int: return
        label = label if label in LABELS else 'unscoped'
        with NATIVE.lock:
            row = NATIVE.series.get(label)
            if row is None:
                NATIVE.add(label, **{field:value})
            else:
                row[field] += value
    except Exception:
        pass  # Observation must never change a business result or exception.


def memo(hit):
    current = CURRENT.get()
    if current: safe_add(*current, **({'memoHits':1} if hit else {'memoMisses':1}))


def native_request(fn):
    @wraps(fn)
    def measured(self, *args, **kwargs):
        if CURRENT.get() is not None or not NATIVE.enabled:
            return fn(self, *args, **kwargs)
        with scope(NATIVE, route(self.path)):
            return fn(self, *args, **kwargs)
    return measured


class NativeCursor(sqlite3.Cursor):
    def execute(self, *args, **kwargs):
        return self._run(super().execute, args, kwargs)

    def executemany(self, *args, **kwargs):
        # One API/engine call, not one SQL per parameter. Never materialise the
        # input iterator or count trigger trace events as application queries.
        return self._run(super().executemany, args, kwargs)

    def executescript(self, *args, **kwargs):
        return self._run(super().executescript, args, kwargs)

    def _run(self, fn, args, kwargs):
        self._meter_label = label_for(NATIVE)
        native_count(self._meter_label, 'execAttempts', 1)
        before = self.connection.total_changes
        try: return fn(*args, **kwargs)
        except BaseException:
            native_count(self._meter_label, 'execErrors', 1)
            raise
        finally:
            native_count(self._meter_label, 'logicalChanges', self.connection.total_changes-before)

    def _rows(self, n):
        native_count(getattr(self,'_meter_label',None) or label_for(NATIVE), 'fetchedRows', n)

    def fetchone(self):
        row = super().fetchone(); self._rows(int(row is not None)); return row

    def fetchmany(self, *args, **kwargs):
        rows = super().fetchmany(*args, **kwargs); self._rows(len(rows)); return rows

    def fetchall(self):
        rows = super().fetchall(); self._rows(len(rows)); return rows

    def __next__(self):
        row = super().__next__(); self._rows(1); return row

    def __iter__(self):
        count = 0
        try:
            while True:
                try: row = sqlite3.Cursor.__next__(self)
                except StopIteration: break
                count += 1
                yield row
        finally: self._rows(count)


class NativeConnection(sqlite3.Connection):
    def cursor(self, *args, **kwargs):
        if not args and 'factory' not in kwargs:
            kwargs['factory'] = NativeCursor
        return super().cursor(*args, **kwargs)

    def execute(self, *args, **kwargs): return self.cursor().execute(*args, **kwargs)
    def executemany(self, *args, **kwargs): return self.cursor().executemany(*args, **kwargs)
    def executescript(self, *args, **kwargs): return self.cursor().executescript(*args, **kwargs)


def connect(*args, **kwargs):
    # Preserve explicit factories and the disabled path exactly. No monkeypatch
    # of sqlite3; backup/import tooling remains outside measured coverage.
    if NATIVE.enabled and 'factory' not in kwargs and len(args) < 6:
        kwargs['factory'] = NativeConnection
    return sqlite3.connect(*args, **kwargs)
