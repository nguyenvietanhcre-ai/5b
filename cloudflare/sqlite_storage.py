"""Synchronous SQLite facade over a tenant Durable Object's SQL storage.

Transactions belong to run(), never to SQL BEGIN/SAVEPOINT statements. The
preflight stops before the first write and retains only request-local crypto
results, then replays the operation in transactionSync. No credentials survive
the request. Explicit business commit boundaries are committed before replay.
"""
import contextvars
import copy
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from backend.sql_metrics import CURRENT, Collector, label_for, safe_add
from sql_meter import wrap, CloudCollector


class NeedsTransaction(BaseException):
    pass


class CommitBoundary(BaseException):
    pass

class NeedsExternal(BaseException):
    def __init__(self,key,perform):
        self.key,self.perform=key,perform

class CommitRejection(BaseException):
    def __init__(self,error):self.error=error


@dataclass
class RequestScope:
    crypto: dict = field(default_factory=dict)
    auth_limited: bool = False
    transaction: bool = False
    sql_generation: int = 0
    room_journal: object = None
    allocation_preparations: dict = field(default_factory=dict)


REQUEST_SCOPE = contextvars.ContextVar('fivebmath_request_scope', default=None)


class Row:
    def __init__(self, names, values):
        self.names, self.values = tuple(names), tuple(values)

    def keys(self):
        return list(self.names)

    def __getitem__(self, key):
        return self.values[self.names.index(key)] if isinstance(key, str) else self.values[key]

    def __iter__(self):
        return iter(self.values)

    def __len__(self):
        return len(self.values)


class Cursor:
    def __init__(self, names=(), rows=(), lastrowid=None, rowcount=-1):
        self.rows = [Row(names, row) for row in rows]
        self.index, self.lastrowid, self.rowcount = 0, lastrowid, rowcount
        self.description = [(name, None, None, None, None, None, None) for name in names] or None

    def fetchone(self):
        if self.index == len(self.rows):
            return None
        row = self.rows[self.index]
        self.index += 1
        return row

    def fetchall(self):
        rows = self.rows[self.index:]
        self.index = len(self.rows)
        return rows

    def fetchmany(self, size=1):
        rows = self.rows[self.index:self.index+size]
        self.index += len(rows)
        return rows

    def __iter__(self):
        while (row := self.fetchone()) is not None:
            yield row


def bind_parameters(statement, parameters):
    """Avoid JavaScript Number rounding for SQLite's signed 64-bit integers."""
    parameters = tuple(parameters)
    if not parameters:
        return statement, ()
    output, bound, index, position = [], [], 0, 0
    quote = None
    while position < len(statement):
        char = statement[position]
        if quote:
            output.append(char)
            if char == quote:
                if position + 1 < len(statement) and statement[position + 1] == quote:
                    output.append(char)
                    position += 1
                else:
                    quote = None
        elif char in "'\"`[":
            quote = ']' if char == '[' else char
            output.append(char)
        elif statement.startswith('--', position):
            stop = statement.find('\n', position)
            stop = len(statement) if stop < 0 else stop
            output.append(statement[position:stop])
            position = stop - 1
        elif statement.startswith('/*', position):
            stop = statement.find('*/', position + 2)
            stop = len(statement) if stop < 0 else stop + 2
            output.append(statement[position:stop])
            position = stop - 1
        elif char == '?':
            if index >= len(parameters):
                raise sqlite3.ProgrammingError('Incorrect number of bindings')
            value = parameters[index]
            if isinstance(value, int):
                if not -(2**63) <= value < 2**63:
                    raise OverflowError('Python int too large to convert to SQLite INTEGER')
                output.append('CAST(? AS INTEGER)')
                bound.append(str(int(value)))
            else:
                output.append('?')
                bound.append(memoryview(value) if isinstance(value, (bytes, bytearray)) else value)
            index += 1
        else:
            output.append(char)
        position += 1
    if index != len(parameters):
        raise sqlite3.ProgrammingError('Incorrect number of bindings')
    return ''.join(output), tuple(bound)


class Connection:
    def __init__(self, database):
        self.database = database
        self._query_only = False
        self._read_transaction = False

    @property
    def transaction_revision(self):
        scope=REQUEST_SCOPE.get()
        return (id(scope),scope.sql_generation) if scope else None

    def structural_version(self):
        # Cloudflare does not expose native SQLite's schema_version PRAGMA.
        # Each DO instance initializes/migrates before serving requests. All
        # adapter DDL advances this process-local epoch, including rollbacks;
        # a replacement instance has a different public_cache_identity.
        root=getattr(self.database,'parent',self.database)
        return root.schema_epoch

    def committed_structure(self):
        root=getattr(self.database,'parent',self.database)
        snapshot=root.schema_snapshot
        if snapshot is None or snapshot[0]!=root.schema_epoch:return None
        namespace=getattr(self.database,'cache_namespace','')
        if namespace not in root.schema_namespaces:
            root.schema_namespaces[namespace]={name[len(namespace):]:kind for name,kind in snapshot[1].items()if name.startswith(namespace)}
        return root.schema_namespaces[namespace]

    def schema_capabilities(self):
        return self.committed_structure()

    @property
    def public_inventory_committed(self):
        scope=REQUEST_SCOPE.get()
        return not bool(scope and scope.transaction)

    @property
    def allocation_preparations(self):
        scope=REQUEST_SCOPE.get()
        return scope.allocation_preparations if scope else None

    def public_metadata_tag(self,tag):
        from bounded_public_metadata import cache_tag
        return cache_tag(tag)

    def public_inventory_key(self,tag):
        try:row=self.execute('SELECT identity,generation FROM practice_inventory_revision_v1 WHERE id=1').fetchone()
        except sqlite3.OperationalError as error:
            if 'no such table'not in str(error):raise
            return None
        return self.public_inventory_key_from_revision(tag,row)

    def public_inventory_key_from_revision(self,tag,row):
        if not row:return None
        return ('tenant',self.database.public_cache_identity,getattr(self.database,'cache_namespace','main'),row[0],row[1],tag)

    def room_snapshot_cache_key(self,room_id,digest):
        # A room pin is immutable, and hydrate first checks its stored digest.
        # Include the DO lifetime and namespace to avoid cross-tenant reuse.
        return ('tenant',self.database.public_cache_identity,getattr(self.database,'cache_namespace','main'),room_id,digest)

    @property
    def in_transaction(self):
        scope=REQUEST_SCOPE.get()
        return self._read_transaction or bool(scope and scope.transaction)

    def execute(self, statement, parameters=(), *, _metadata=True):
        from bounded_public_metadata import cache_parameters
        parameters=cache_parameters(statement,parameters)
        clean = re.sub(r'\A\s*(?:--[^\n]*\n\s*)*', '', statement).strip()
        command = clean.split(None, 1)[0].upper().rstrip(';') if clean else ''
        scope = REQUEST_SCOPE.get()
        if scope and command not in ('SELECT','EXPLAIN') and not (command=='PRAGMA'and'='not in clean):
            scope.sql_generation+=1
        if re.match(r'(?is)^PRAGMA\s+query_only\b',clean):
            if '=' in clean:self._query_only=clean.split('=',1)[1].strip().rstrip(';').upper() in ('1','ON','TRUE')
            return Cursor(['query_only'],[(int(self._query_only),)])
        if command in ('BEGIN', 'SAVEPOINT'):
            if self._query_only:
                self._read_transaction=True
                return Cursor()
            if not scope or not scope.transaction:
                raise NeedsTransaction()
            return Cursor()
        if self._query_only and command not in ('SELECT','WITH','EXPLAIN','PRAGMA'):
            raise sqlite3.OperationalError('attempt to write a readonly database')
        if command in ('COMMIT', 'END'):
            self.commit()
            return Cursor()
        if command in ('ROLLBACK', 'RELEASE'):
            raise sqlite3.OperationalError('Use connection.atomic(callback) for nested rollback')
        read_schema_pragma=bool(re.fullmatch(r'''(?is)PRAGMA\s+table_list(?:\s*\(\s*(?:'(?:''|[^'])*'|"(?:""|[^"])*")\s*\))?\s*;?''',clean))
        if command not in ('SELECT', 'WITH', 'EXPLAIN') and not read_schema_pragma and not (scope and scope.transaction):
            raise NeedsTransaction()
        if re.match(r'(?is)^PRAGMA\s+journal_mode\b', clean):
            return Cursor(['journal_mode'], [('wal',)])
        sql, values = bind_parameters(statement, parameters)
        # Durable Object SQL has no temporary database. This migration's
        # constraint probe is created and dropped in the same transaction;
        # retain its CHECK enforcement in the main database instead.
        sql = re.sub(r'(?i)\bCREATE\s+TEMP\s+TABLE\s+(?=(?:(?:native_learning_)?mascot_rank_fk_check|member_bank_levels_v1_saved|cdnc_question_versions_v1_saved)\b)',
                     'CREATE TABLE ', sql)
        try:
            if command in('CREATE','DROP','ALTER','ATTACH','DETACH'):
                root=getattr(self.database,'parent',self.database)
                noop=re.match(r'(?is)^CREATE\s+(TABLE|VIEW)\s+IF\s+NOT\s+EXISTS\s+["`\[]?([A-Za-z_][A-Za-z_0-9]*)',sql)
                snapshot=root.schema_snapshot
                unchanged=bool(noop and snapshot is not None and snapshot[0]==root.schema_epoch and snapshot[1].get(noop[2])==noop[1].lower())
                if not unchanged:root.schema_epoch+=1
            cursor = self.database.storage.sql.exec(sql, *values)
            names = list(cursor.columnNames)
            rows = list(cursor.raw())
            identity = changes = None
            if _metadata and command in ('INSERT', 'UPDATE', 'DELETE', 'REPLACE'):
                metadata = self.database.storage.sql.exec('SELECT last_insert_rowid() AS id,changes() AS n').one()
                identity, changes = metadata['id'], metadata['n']
            return Cursor(names, rows, identity, changes if changes is not None else -1)
        except Exception as error:
            message = str(error)
            kind = sqlite3.IntegrityError if 'constraint failed' in message.lower() else sqlite3.OperationalError
            raise kind(message) from error

    def execute_discard(self,statement,parameters=()):
        if not re.match(r'\s*(INSERT|UPDATE|DELETE|REPLACE)\b',statement,re.I):
            raise ValueError('Resultless execution requires an explicitly declared DML command')
        root=getattr(self.database,'parent',self.database)
        self.execute(statement,parameters,_metadata=not getattr(root,'resultless_enabled',False))
        return None

    def school_source_file(self,name,sha256):
        from clean_release import source_file
        return source_file(self.database,name,sha256)

    def executemany(self, statement, parameters):
        result = Cursor(rowcount=0)
        total = 0
        for row in parameters:
            result = self.execute(statement, row)
            total += max(0, result.rowcount)
        result.rowcount = total
        return result

    def executescript(self, script):
        from backend.database import execute_sql
        execute_sql(self, script)

    def atomic(self, callback):
        return self.database.transaction(callback).get('result')

    def commit(self):
        if REQUEST_SCOPE.get() and REQUEST_SCOPE.get().transaction:
            raise CommitBoundary()

    def commit_and_raise(self,error):
        raise CommitRejection(error)

    def prepare_verification(self,password,credential):
        scope=REQUEST_SCOPE.get();key=('verify',password,credential)
        if scope and key not in scope.crypto:
            from backend import platform_api
            raise NeedsExternal(key,lambda:platform_api.verify_password(password,credential))

    def rollback(self):
        if self._read_transaction or self._query_only:
            self._read_transaction=False
            return
        raise sqlite3.OperationalError('Rollback is owned by the transaction callback')

    def close(self):
        pass


class StorageDatabase:
    def __init__(self, storage, arena=None):
        self.metrics = CloudCollector(False, engine="workerd")
        self.storage, self.arena = wrap(storage, self.metrics), arena
        self.schema_epoch=0
        self.schema_snapshot=None
        self.schema_namespaces={}
        # Retained by bounded cache keys, so a recycled Python object ID cannot
        # let another tenant inherit a former tenant's public source projection.
        self.public_cache_identity = object()
        self._persisted_rooms = {}
        self.atomic_transaction = None
        self.room_journal_enabled = False
        self._room_versions = {}
        self._active_room_journals = set()
        self.resultless_enabled = False

    def enable_room_journal(self):
        from arena_journal import RoomMap
        if not self.arena:return
        for bucket in ('rooms','retired'):
            current=getattr(self.arena,bucket)
            if not isinstance(current,RoomMap):setattr(self.arena,bucket,RoomMap(self,bucket,current))
        self.room_journal_enabled=True
        self.arena.before_change=self.before_room_change
        self.arena.journal_active=self.room_journal_active

    def remember_room(self,bucket,key):
        scope=REQUEST_SCOPE.get()
        journal=scope.room_journal if scope else None
        while journal and journal.owner is self:
            journal.remember(bucket,key);journal=journal.parent

    def before_room_change(self,room):
        if self.arena.rooms.get(room.get('code'))is room:self.remember_room('rooms',room['code'])
        if self.arena.retired.get(room.get('id'))is room:self.remember_room('retired',room['id'])

    def room_journal_active(self):
        scope=REQUEST_SCOPE.get()
        return bool(self.room_journal_enabled and scope and scope.room_journal)

    @contextmanager
    def connect(self, write=False):
        if write and not (REQUEST_SCOPE.get() and REQUEST_SCOPE.get().transaction):
            raise NeedsTransaction()
        yield Connection(self)

    def transaction(self, callback, allow_commit_boundary=False):
        scope = REQUEST_SCOPE.get()
        own_scope = scope is None
        token = REQUEST_SCOPE.set(RequestScope()) if own_scope else None
        scope = REQUEST_SCOPE.get()
        telemetry = CURRENT.get()
        prior = scope.transaction
        before_schema=self.schema_epoch
        outcome = {}
        parent_journal=scope.room_journal
        nested_journal=None;nested_succeeded=False
        if prior and parent_journal is not None:
            from arena_journal import RoomJournal
            nested_journal=scope.room_journal=RoomJournal(self,parent_journal)

        def invoke():
            # The Workers async storage callback crosses the Python/JS RPC
            # boundary, which starts a fresh context. Bind this transaction's
            # existing request scope explicitly, including on nested replay.
            telemetry_token = CURRENT.set(telemetry)
            callback_token = REQUEST_SCOPE.set(scope)
            scope.transaction = True
            try:
                outcome['result'] = callback()
            except CommitRejection as rejection:
                outcome['committedError']=rejection.error
            except CommitBoundary:
                if not allow_commit_boundary:
                    outcome['error'] = sqlite3.OperationalError('Unexpected commit boundary')
                    raise RuntimeError('Transaction callback aborted')
                outcome['boundary'] = True
            except BaseException as error:
                outcome['error'] = error
                raise RuntimeError('Transaction callback aborted')
            finally:
                scope.transaction = prior
                REQUEST_SCOPE.reset(callback_token)
                CURRENT.reset(telemetry_token)

        try:
            if not prior and self.atomic_transaction is not None:
                self.atomic_transaction(invoke)
            else:
                self.storage.transactionSync(invoke)
            nested_succeeded=True
        except Exception:
            if 'error' in outcome:
                raise outcome['error']
            raise
        finally:
            scope.transaction = prior
            if nested_journal:
                if not nested_succeeded:nested_journal.rollback()
                nested_journal.close();scope.room_journal=parent_journal
            if not prior and(self.schema_snapshot is None or self.schema_epoch!=before_schema):
                # Constructor/migration DDL is the sole reason to refresh the
                # complete schema. A failed/rolled-back DDL cannot publish its
                # transient names. Ordinary requests never scan sqlite_master.
                self.schema_snapshot=None;self.schema_namespaces={}
                try:
                    rows=Connection(self).execute('PRAGMA table_list')
                    self.schema_snapshot=(self.schema_epoch,{r['name']:r['type']for r in rows if r['schema']=='main'})
                except Exception:
                    # A cache failure cannot undo an already committed business
                    # operation. Subsequent probes keep the live SQL path.
                    self.schema_snapshot=None
            if own_scope:
                REQUEST_SCOPE.reset(token)
        return outcome

    def _snapshot(self):
        if self.room_journal_enabled and self.arena:
            from arena_journal import RoomJournal
            scope=REQUEST_SCOPE.get()
            if scope.room_journal:scope.room_journal.close()
            scope.room_journal=RoomJournal(self)
            return scope.room_journal
        return copy.deepcopy((self.arena.rooms, self.arena.retired, self._persisted_rooms)) if self.arena else None

    def _changed(self,snapshot):
        if self.room_journal_enabled and snapshot is not None:return bool(snapshot.changes())
        return self._snapshot()!=snapshot

    def _committed(self,snapshot):
        if self.room_journal_enabled and snapshot is not None:snapshot.commit()

    def _restore(self, snapshot):
        if self.room_journal_enabled and snapshot is not None:
            snapshot.rollback();snapshot.close()
            scope=REQUEST_SCOPE.get()
            if scope and scope.room_journal is snapshot:scope.room_journal=None
            return
        if self.arena and snapshot is not None:
            self.arena.rooms, self.arena.retired, self._persisted_rooms = snapshot

    def persist_arena(self):
        if self.room_journal_active():
            REQUEST_SCOPE.get().room_journal.persist()
            return
        if self.arena:
            import json
            current = {(bucket, key): json.dumps(room, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
                       for bucket in ('rooms', 'retired') for key, room in getattr(self.arena, bucket).items()}
            for key in self._persisted_rooms.keys() - current.keys():
                self.storage.sql.exec('DELETE FROM cloudflare_arena_rooms WHERE bucket=? AND room_key=?', *key)
            for key, payload in current.items():
                if self._persisted_rooms.get(key) != payload:
                    self.storage.sql.exec('INSERT INTO cloudflare_arena_rooms VALUES (?,?,?) '
                                          'ON CONFLICT(bucket,room_key) DO UPDATE SET payload=excluded.payload', *key, payload)
            self._persisted_rooms = current

    def restore_arena(self):
        from backend.schema_capabilities import schema_probe
        if not self.arena or not schema_probe(Connection(self),'cloudflare_arena_rooms','table').fetchone():
            return
        import json
        self.arena.rooms, self.arena.retired = {}, {}
        self._persisted_rooms = {}
        for row in self.storage.sql.exec('SELECT bucket,room_key,payload FROM cloudflare_arena_rooms'):
            room = json.loads(row['payload'])
            for player in room.get('players', {}).values():
                # Arena indexes answer history by integer question position;
                # JSON object keys become strings during persistence.
                player['answers'] = {int(key): value for key, value in player.get('answers', {}).items()}
            getattr(self.arena, row['bucket'])[row['room_key']] = room
            self._persisted_rooms[(row['bucket'], row['room_key'])] = row['payload']
        if self.room_journal_enabled:self.enable_room_journal()

    def run(self, callback, *, known_writer=False):
        token = REQUEST_SCOPE.set(RequestScope())
        original = self._snapshot()
        try:
            try:
                if known_writer:raise NeedsTransaction()
                result = callback()
                if self._changed(original):
                    self.transaction(self.persist_arena)
                self._committed(original)
                return result
            except NeedsTransaction:
                # PBKDF preflight may suspend. Another event can commit while
                # it runs, so never restore a snapshot taken before preflight.
                # Preflight itself stops before business SQL/Arena mutations;
                # natural Arena timeout cleanup is settled in the next segment.
                if self.room_journal_enabled:self._restore(original)
            except NeedsExternal as operation:
                self._restore(original)
                REQUEST_SCOPE.get().crypto[operation.key]=operation.perform()
            except BaseException:
                if self.room_journal_enabled:self._restore(original)
                raise
            for attempt in range(8):
                if not known_writer or attempt:safe_add(self.metrics,label_for(self.metrics),replays=1)
                original = self._snapshot()

                def write():
                    try:
                        result = callback()
                    except (CommitBoundary,CommitRejection):
                        self.persist_arena()
                        raise
                    self.persist_arena()
                    return result

                try:
                    outcome = self.transaction(write, allow_commit_boundary=True)
                except NeedsExternal as operation:
                    self._restore(original)
                    REQUEST_SCOPE.get().crypto[operation.key]=operation.perform()
                    continue
                except BaseException:
                    self._restore(original)
                    raise
                self._committed(original)
                if outcome.get('committedError') is not None:raise outcome['committedError']
                if not outcome.get('boundary'):
                    return outcome.get('result')
            raise sqlite3.OperationalError('Too many explicit transaction boundaries')
        finally:
            scope=REQUEST_SCOPE.get()
            if scope.room_journal:scope.room_journal.close()
            REQUEST_SCOPE.reset(token)

    def initialize(self):
        from backend.database import BACKEND, execute_sql
        if self.schema_snapshot is None:
            rows=Connection(self).execute('PRAGMA table_list')
            self.schema_snapshot=(self.schema_epoch,{r['name']:r['type']for r in rows if r['schema']=='main'})
            self.schema_namespaces={}

        def migrate():
            db = Connection(self)
            db.execute('CREATE TABLE IF NOT EXISTS schema_migrations '
                       '(name TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)')
            applied = {row[0] for row in db.execute('SELECT name FROM schema_migrations')}
            for path in sorted((BACKEND / 'migrations').glob('*.sql')):
                if path.name not in applied:
                    execute_sql(db, path.read_text(encoding='utf-8'))
                    db.execute('INSERT INTO schema_migrations(name) VALUES (?)', (path.name,))
            db.execute('CREATE TABLE IF NOT EXISTS cloudflare_arena_rooms '
                       "(bucket TEXT NOT NULL CHECK(bucket IN ('rooms','retired')),room_key TEXT NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(bucket,room_key))")
            from clean_release import install_count_guard
            install_count_guard(self,db)

        self.transaction(migrate)
