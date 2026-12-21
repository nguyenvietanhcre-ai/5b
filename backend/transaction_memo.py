"""Bounded SELECT reuse within one connection's current SQL transaction.

Never shared between requests, principals or connections. Every possible write
and transaction boundary invalidates all entries before executing the statement.
Autocommit reads remain live; volatile SQL and large results are not cached.
"""
import re
from collections import OrderedDict
from collections.abc import Mapping
from .read_memo import Rows
from .sql_metrics import memo

VOLATILE = re.compile(r'\b(random|randomblob|changes|total_changes|last_insert_rowid|datetime|julianday|unixepoch|strftime|timediff|current_timestamp|current_date|current_time|date|time)\b', re.I)


class PrefixRows:
    def __init__(self, prefix, cursor):
        self.prefix = iter(prefix)
        self.cursor = cursor
        self.description = cursor.description
        self.rowcount = cursor.rowcount
        self.lastrowid = cursor.lastrowid

    def fetchone(self):
        row = next(self.prefix, None)
        return self.cursor.fetchone() if row is None else row

    def fetchmany(self, size=1):
        rows = []
        for _ in range(size):
            row = self.fetchone()
            if row is None: break
            rows.append(row)
        return rows

    def fetchall(self):
        return list(self.prefix) + self.cursor.fetchall()

    def __iter__(self):
        while (row := self.fetchone()) is not None:
            yield row


class TransactionMemo:
    MAX_ROWS = 128
    MAX_ENTRY = 256 * 1024
    MAX_BYTES = 1024 * 1024
    MAX_ENTRIES = 512

    def __init__(self, db, *, schema_key=None, schema_guard=None, read_only=False):
        self.db = db
        self.cache = OrderedDict()
        self.size = 0
        self.stats = {'hits': 0, 'reads': 0, 'invalidations': 0}
        self.revision = None
        self.history_changed = False
        self.learning_changed = False
        self.learning_policy_changed = False
        self._schema_capabilities = None
        self._schema_inspected=False
        self._schema_key=schema_key;self._schema_guard=schema_guard
        self._schema_read_only=read_only;self._schema_changed=False
        # Dirty rows are durable in the same transaction. Map reads refresh on
        # demand; bounded workers drain the queue without charging unrelated
        # writes for a complete projection rebuild.
        self.defer_learning_flush = True

    def __getattr__(self, name):
        if name=='public_inventory_key':
            from_revision=getattr(self.db,'public_inventory_key_from_revision',None)
            if callable(from_revision):
                def key(tag):
                    import sqlite3
                    try:revision=self.execute('SELECT identity,generation FROM practice_inventory_revision_v1 WHERE id=1').fetchone()
                    except sqlite3.OperationalError as error:
                        if 'no such table'not in str(error):raise
                        return None
                    return from_revision(tag,revision)
                return key
        return getattr(self.db, name)

    @property
    def raw_connection(self):
        return self.db

    def invalidate(self):
        self.cache.clear()
        self.size = 0
        self.stats['invalidations'] += 1

    def schema_capabilities(self):
        # A SQLite read snapshot fixes schema as well as data. Cache only for
        # this connection's current transaction, never across pool leases.
        if not self.db.in_transaction:
            self._schema_capabilities = None
            self._schema_inspected=False
            committed_structure=getattr(self.db,'committed_structure',None)
            if callable(committed_structure):return committed_structure()
            return None
        if not self._schema_inspected:
            from .schema_registry import relations
            committed=getattr(self.db,'public_inventory_committed',True)
            # A writer may reuse committed structure but never publish its DDL.
            # A cold writer probes the requested name instead of scanning every
            # relation on each background tick or explicit transaction boundary.
            narrow=self._schema_changed or not committed or self._schema_key is not None and not self._schema_read_only
            self._schema_capabilities=relations(self.db,None if self._schema_changed else self._schema_key,self._schema_guard,publish=self._schema_read_only and not self._schema_changed and committed,lookup_only=narrow)
            self._schema_inspected=True
        return self._schema_capabilities

    def observe_history(self,sql):
        if self.history_changed:return
        from .history_index import available,observes
        if observes(sql):
            self.history_start_revision=self.db.execute('SELECT capture_revision FROM practice_history_work_v2 WHERE id=1').fetchone()[0]if available(self)else None
            self.history_changed=True

    def flush_history(self):
        if self.history_changed:
            since=self.history_start_revision;self.history_changed=False
            if since is not None:
                from .history_index import flush_transaction
                flush_transaction(self,since=since,limit=2)

    def execute_discard(self,sql,parameters=()):
        self.execute(sql,parameters,_discard=True)
        return None

    def execute(self, sql, parameters=(), *, _discard=False):
        from .student_skill_summary import observes,policy_change
        if observes(sql):self.learning_changed=True
        if policy_change(sql):self.learning_policy_changed=True
        clean = sql.lstrip()
        self.observe_history(sql)
        if re.fullmatch(r'(?:COMMIT|END)(?: TRANSACTION)?\s*;?',clean,re.I):self.flush_history()
        if re.match(r'(?:CREATE|DROP|ALTER|ATTACH|DETACH)\b',clean,re.I):self._schema_changed=True
        query_only=re.fullmatch(r'PRAGMA\s+query_only\s*=\s*(ON|OFF|1|0)\s*;?',clean,re.I)
        if query_only:self._schema_read_only=query_only[1].upper()in('ON','1')
        if re.match(r'(?:CREATE|DROP|ALTER|ATTACH|DETACH|BEGIN|COMMIT|END|ROLLBACK|SAVEPOINT|RELEASE)\b',clean,re.I):
            self._schema_capabilities = None
            self._schema_inspected=False
        select = clean.upper().startswith('SELECT ') or clean.strip().upper() in ('PRAGMA QUERY_ONLY','PRAGMA DATABASE_LIST','PRAGMA FOREIGN_KEYS')
        if not select:
            # Read-only PRAGMAs are observations, not transaction boundaries.
            pragma_read = clean.upper().startswith('PRAGMA ') and '=' not in clean
            if not pragma_read: self.invalidate()
            if _discard:
                if not re.match(r'\s*(INSERT|UPDATE|DELETE|REPLACE)\b',sql,re.I):
                    raise ValueError('Resultless execution requires an explicitly declared DML command')
                discard=getattr(type(self.db),'execute_discard',None)
                if callable(discard):return discard(self.db,sql,parameters)
            return self.db.execute(sql, parameters)
        if _discard:raise ValueError('A SELECT result cannot be discarded as a DML declaration')
        if not self.db.in_transaction or VOLATILE.search(sql):
            return self.db.execute(sql, parameters)
        revision = getattr(self.db, 'transaction_revision', None)
        if revision is None: revision = getattr(self.db, 'total_changes', None)
        if revision != self.revision:
            self.invalidate()
            self.revision = revision
        try:
            args = tuple((k, type(v), v) for k,v in sorted(parameters.items())) if isinstance(parameters, Mapping) else tuple((type(v),v) for v in parameters)
            key = (sql, args)
            hash(key)
        except TypeError:
            return self.db.execute(sql, parameters)
        if key in self.cache:
            memo(True)
            self.stats['hits'] += 1
            self.cache.move_to_end(key)
            rows, description, _ = self.cache[key]
            return Rows(rows, description)
        self.stats['reads'] += 1
        memo(False)
        cursor = self.db.execute(sql, parameters)
        rows = tuple(cursor.fetchmany(self.MAX_ROWS + 1))
        if len(rows) > self.MAX_ROWS:
            return PrefixRows(rows, cursor)
        size = len(sql) + sum(sum(len(v) if isinstance(v, (str, bytes)) else 8 for v in row) for row in rows)
        if size <= self.MAX_ENTRY:
            self.cache[key] = (rows, cursor.description, size)
            self.size += size
            while self.size > self.MAX_BYTES or len(self.cache) > self.MAX_ENTRIES:
                _, (_, _, old) = self.cache.popitem(last=False)
                self.size -= old
        return Rows(rows, cursor.description)

    def executemany(self, sql, parameters):
        self.observe_history(sql)
        if re.match(r'\s*(?:CREATE|DROP|ALTER|ATTACH|DETACH)\b',sql,re.I):
            self._schema_capabilities=None;self._schema_changed=True;self._schema_inspected=False
        from .student_skill_summary import observes,policy_change
        if observes(sql):self.learning_changed=True
        if policy_change(sql):self.learning_policy_changed=True
        self.invalidate()
        return self.db.executemany(sql, parameters)

    def executescript(self, sql):
        self._schema_capabilities = None
        self._schema_inspected=False
        self._schema_changed=True
        self.learning_changed=True
        self.learning_policy_changed=True
        self.invalidate()
        return self.db.executescript(sql)

    def commit(self):
        self.flush_history()
        self._schema_capabilities = None
        self._schema_inspected=False
        self.invalidate()
        return self.db.commit()

    def rollback(self):
        self.history_changed=False
        self._schema_capabilities = None
        self._schema_inspected=False
        self.invalidate()
        return self.db.rollback()

    def close(self):
        self._schema_capabilities = None
        self._schema_inspected=False
        self.invalidate()
        return self.db.close()
