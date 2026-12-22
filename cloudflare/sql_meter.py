"""Transparent root storage proxy; no eager consumption or SQL parsing."""
import json
from backend.sql_metrics import Collector, CURRENT, LABELS, label_for, safe_add


_JS_MODULE = None


class CloudCollector(Collector):
    """Cloud-only accounting mode/epoch. Holds no cursor or request payload."""
    def __init__(self, enabled=False, engine='workerd', limit=256):
        super().__init__(enabled, engine, limit)
        self.live_cursor = False
        self.epoch = 0
        self._reader_ready = False
        self.ledger = None
        self.observation_loss = False

    def record_exec_attempt(self, label):
        """Bounded scalar update on Cloud's synchronous single-isolate path.

        No await, JS/RPC, user payload or cached row reference occurs here.
        Native-engine callers retain the inherited locking implementation.
        First use/overflow retains Collector.add's initialization and limits.
        """
        if not self.enabled:return
        try:
            label=label if label in LABELS else 'unscoped'
            row=self.series.get(label)
            if self.engine!='workerd' or row is None:
                self.add(label,execAttempts=1)
            else:
                row['execAttempts']+=1
        except Exception:
            self.observation_loss=True

    def prepare_reader(self, force_module=False):
        # Module loading can suspend in the SDK: resolve before any SQL cursor
        # exists, never between exec() and consumption or in transactionSync.
        global _JS_MODULE
        if force_module and _JS_MODULE is None:
            try:
                from workers import import_from_javascript
                _JS_MODULE = import_from_javascript('cursor_stats.mjs')
            except Exception:
                self.observation_loss = True
                return
        if not self.enabled or not self.live_cursor or self._reader_ready: return
        self._reader_ready = True
        try:
            from workers import import_from_javascript, python_to_rpc
            if _JS_MODULE is None:
                _JS_MODULE = import_from_javascript('cursor_stats.mjs')
            self.ledger = _JS_MODULE.createLedger(python_to_rpc(sorted(LABELS)),self.limit,self.epoch)
        except Exception:
            self.observation_loss = True

    def configure(self, *, enabled, live_cursor):
        mode = bool(enabled), bool(live_cursor)
        if mode != (self.enabled, self.live_cursor):
            self.epoch += 1
            self.series.clear()
            self.dropped = 0
            self.observation_loss = False
            if self.ledger is not None:
                try:self.ledger.reset(self.epoch)
                except Exception:self.observation_loss=True
        self.enabled, self.live_cursor = mode

    def snapshot(self):
        result = super().snapshot()
        if self.live_cursor and self.enabled:
            if self.ledger is None:
                self.observation_loss = True
            else:
                try:
                    from workers import python_from_rpc
                    observed = python_from_rpc(self.ledger.snapshot())
                    self.observation_loss = self.observation_loss or bool(observed['loss'])
                    if any(row['execAttempts'] and label not in observed['series']
                           for label,row in result['series'].items()):
                        self.observation_loss = True
                    result['dropped'] += int(observed['dropped'])
                    for label, counts in observed['series'].items():
                        if label not in result['series']:
                            result['dropped'] += 1
                            continue
                        for name in ('rowsRead','rowsWritten','unknownRows','partialCursors','consumeErrors'):
                            result['series'][label][name] += int(counts[name])
                        result['series'][label]['execErrors'] += int(counts.get('fastExecErrors',0))
                except Exception:
                    self.observation_loss = True
        result['accountingMode'] = ('disabled' if not self.enabled else
                                   'live-cursor-v2' if self.live_cursor else 'legacy-cached-unreliable')
        result['measurementEpoch'] = {'processStartedAt':self.started, 'generation':self.epoch}
        # JS aggregate counters can exceed Number's exact integer range even
        # when every individual cursor is valid. Export a saturated lower
        # bound and loss metadata, never a rounded value presented as exact.
        for row in result['series'].values():
            for name, value in list(row.items()):
                if isinstance(value, int) and not 0 <= value <= 9007199254740991:
                    row[name] = min(9007199254740991, max(0, value))
                    self.observation_loss = True
        incomplete = any(row['unknownRows'] or row['partialCursors'] for row in result['series'].values())
        result['rowAccounting'] = ('unreliable' if not self.live_cursor or not self.enabled else
                                   'lower-bound' if incomplete or result['dropped'] or self.observation_loss else 'observed-complete')
        result['observationLoss'] = self.observation_loss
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
            values = (self.inner.rowsRead, self.inner.rowsWritten)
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
    def __init__(self, inner, collector):
        self.inner, self.collector = inner, collector
        self.bridge = None
        self.scoped_exec = None
        self.materialized_bridge = None
        self.materialized_exec = None
        self.materialized_mode = None
        self.materialized_bindings = {}
        try:note=collector.record_exec_attempt
        except Exception:note=None
        self.note_exec=note if callable(note) else lambda label:safe_add(collector,label,execAttempts=1)
    def __getattr__(self, name): return getattr(self.inner, name)
    def materialize(self, *args):
        """None means unavailable BEFORE SQL; dispatched SQL is never retried.

        The caller already requires full materialization. The JS reader records
        SQL and consume failures separately and retains no result in its ledger.
        """
        c = self.collector
        label = label_for(c) if c.enabled else None
        if c.enabled:label=label if label in LABELS else 'unscoped'
        try:
            if _JS_MODULE is None or c.enabled and (not c.live_cursor or c.ledger is None):
                raise RuntimeError('Complete-result SQL bridge unavailable')
            mode = (c.enabled,c.epoch,id(c.ledger) if c.enabled else 0)
            if mode != self.materialized_mode or not callable(self.materialized_exec):
                from workers import python_to_rpc
                bridge = type(self.inner)(_JS_MODULE.createBulkSqlBridge(python_to_rpc(self.inner),c.ledger if c.enabled else None))
                method = bridge.execRawScoped
                if not callable(method): raise TypeError('Complete-result SQL method unavailable')
                self.materialized_bridge,self.materialized_exec,self.materialized_mode = bridge,method,mode
                self.materialized_bindings.clear()
            method=self.materialized_bindings.get(label)
            if method is None:
                if len(self.materialized_bindings)>=len(LABELS)+1:raise RuntimeError('Bound reader category limit')
                try:factory=self.materialized_bridge.forLabel
                except Exception:factory=None
                if callable(factory):
                    binding=type(self.inner)(factory(label))
                    method=binding.execRaw
                    if not callable(method):raise TypeError('Bound complete-result SQL method unavailable')
                else:
                    # Backward-compatible optional optimization, before SQL.
                    scoped=self.materialized_exec
                    method=lambda *values:scoped(label,*values)
                self.materialized_bindings[label]=method
        except Exception:
            c.observation_loss = True
            return None
        if c.enabled:self.note_exec(label)
        result = method(*args)
        return result[0],result[1]
    def exec(self, *args):
        if not self.collector.enabled: return self.inner.exec(*args)
        label = label_for(self.collector)
        self.note_exec(label)
        delegate = self.inner
        live = False
        if getattr(self.collector, 'live_cursor', False):
            try:
                if self.collector.ledger is None: raise RuntimeError('SQL statistics bridge unavailable')
                if self.bridge is None:
                    from workers import python_to_rpc
                    # SDK1.9.6's own wrapper keeps its argument/result conversion.
                    # Instantiate its existing type; never patch SDK source.
                    self.bridge = type(self.inner)(_JS_MODULE.createSqlBridge(python_to_rpc(self.inner),self.collector.ledger))
                if self.scoped_exec is None:
                    # Resolve before executing SQL: an unavailable telemetry
                    # method falls back to the original physical exec once.
                    scoped_exec = self.bridge.execScoped
                    if not callable(scoped_exec): raise TypeError('SQL observation unavailable')
                    self.scoped_exec = scoped_exec
                live = True
            except Exception:
                self.collector.observation_loss = True
        try: cursor = self.scoped_exec(label, *args) if live else delegate.exec(*args)
        except BaseException:
            safe_add(self.collector, label, execErrors=1, unknownRows=1)
            raise
        if live: return cursor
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
