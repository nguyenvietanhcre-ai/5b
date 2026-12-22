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
from sql_meter import wrap, CloudCollector
from backend.sql_metrics import CURRENT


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
    room_journal: object = None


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

    def execute(self, statement, parameters=()):
        clean = re.sub(r'\A\s*(?:--[^\n]*\n\s*)*', '', statement).strip()
        command = clean.split(None, 1)[0].upper().rstrip(';') if clean else ''
        scope = REQUEST_SCOPE.get()
        if command in ('BEGIN', 'SAVEPOINT'):
            if not scope or not scope.transaction:
                raise NeedsTransaction()
            return Cursor()
        if command in ('COMMIT', 'END'):
            self.commit()
            return Cursor()
        if command in ('ROLLBACK', 'RELEASE'):
            raise sqlite3.OperationalError('Use connection.atomic(callback) for nested rollback')
        if command not in ('SELECT', 'WITH', 'EXPLAIN') and not (scope and scope.transaction):
            raise NeedsTransaction()
        if re.match(r'(?is)^PRAGMA\s+journal_mode\b', clean):
            return Cursor(['journal_mode'], [('wal',)])
        if command not in ('SELECT','EXPLAIN'):
            self.database._candidate_read_epoch += 1
        sql, values = bind_parameters(statement, parameters)
        # Durable Object SQL has no temporary database. This migration's
        # constraint probe is created and dropped in the same transaction;
        # retain its CHECK enforcement in the main database instead.
        sql = re.sub(r'(?i)\bCREATE\s+TEMP\s+TABLE\s+(?=(?:native_learning_)?mascot_rank_fk_check\b)',
                     'CREATE TABLE ', sql)
        try:
            materialized = self.database.storage.sql.materialize(sql,*values) if self.database.bulk_read else None
            if materialized is None:
                cursor = self.database.storage.sql.exec(sql, *values)
                names = list(cursor.columnNames)
                rows = list(cursor.raw())
            else:
                names,rows = materialized
            identity = changes = None
            if command in ('INSERT', 'UPDATE', 'DELETE', 'REPLACE'):
                metadata = self.database.storage.sql.exec('SELECT last_insert_rowid() AS id,changes() AS n').one()
                identity, changes = metadata['id'], metadata['n']
            return Cursor(names, rows, identity, changes if changes is not None else -1)
        except Exception as error:
            message = str(error)
            kind = sqlite3.IntegrityError if 'constraint failed' in message.lower() else sqlite3.OperationalError
            raise kind(message) from error

    @property
    def in_transaction(self):
        scope=REQUEST_SCOPE.get()
        return bool(scope and scope.transaction)

    @property
    def transaction_revision(self):
        return self.database._candidate_read_epoch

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
        raise sqlite3.OperationalError('Rollback is owned by the transaction callback')

    def close(self):
        pass


class StorageDatabase:
    def __init__(self, storage, arena=None):
        self.metrics = CloudCollector()
        self.bulk_read = False
        self.storage, self.arena = wrap(storage,self.metrics), arena
        self._persisted_rooms = {}
        self._candidate_read_epoch = 0
        self.room_journal_enabled = False
        self._room_versions = {}
        self._active_room_journals = set()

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
        outcome = {}
        parent_journal=scope.room_journal
        nested_journal=None;nested_succeeded=False
        if prior and parent_journal is not None:
            from arena_journal import RoomJournal
            nested_journal=scope.room_journal=RoomJournal(self,parent_journal)

        def invoke():
            self._candidate_read_epoch += 1
            telemetry_token=CURRENT.set(telemetry)
            callback_token=REQUEST_SCOPE.set(scope)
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
            self.storage.transactionSync(invoke)
            nested_succeeded=True
        except Exception:
            if 'error' in outcome:
                raise outcome['error']
            raise
        finally:
            self._candidate_read_epoch += 1
            scope.transaction = prior
            if nested_journal:
                if not nested_succeeded:nested_journal.rollback()
                nested_journal.close();scope.room_journal=parent_journal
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
        if not self.arena or not list(self.storage.sql.exec(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='cloudflare_arena_rooms'")):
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

        self.transaction(migrate)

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

    def _changed(self,snapshot):
        if self.room_journal_enabled and snapshot is not None:return bool(snapshot.changes())
        return self._snapshot()!=snapshot

    def _committed(self,snapshot):
        if self.room_journal_enabled and snapshot is not None:snapshot.commit()
