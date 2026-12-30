"""Native adapter for the same RoomStore/RoomEngine used by GameRoom.

One small SQLite file per room. Account storage is accessed only by a supplied
trusted settlement bridge, after the room transaction/connection has closed.
No full account DB is copied. Deadlines are reconstructed from durable room
state on process restart; the in-memory heap is an optimization, not authority.
"""
import hashlib
import heapq
import json
import logging
import sqlite3
import threading
import time
import weakref
from contextlib import contextmanager
from pathlib import Path
from .room_protocol import identity, RoomError, fingerprint
from .room_store import RoomStore, QuestionCache
from .room_engine import RoomEngine

METHODS = frozenset(('initialize_room', 'pin_boss_deck', 'admit_room', 'read_room', 'summary_room', 'command_room', 'compat_command_room', 'revoke_room'))


class NativeRooms:
    def __init__(self, directory, tenant, *, settle=None, clock=None, start=False, frozen=lambda:False):
        self.directory = Path(directory)
        if self.directory.is_symlink():
            raise ValueError('Room storage cannot follow a symbolic link')
        self.directory.mkdir(parents=True, exist_ok=True)
        self.tenant, self.settle = tenant, settle
        self.frozen = frozen
        self.routes, self.versions = set(), {}
        self.clock = clock or (lambda: int(time.time() * 1000))
        from .room_directory_native import NativeDirectory
        self.index = NativeDirectory(self.directory / 'directory', tenant, self.clock)
        self.engine = RoomEngine()
        self.question_cache = QuestionCache(maximum=16 * 1024 * 1024)
        self.locks = weakref.WeakValueDictionary()
        self.locks_guard = threading.Lock()
        self.condition = threading.Condition()
        self.heap, self.deadlines = [], {}
        self.stopping = False
        self.thread = None
        self._recover()
        if start:
            self.thread = threading.Thread(target=self._worker, name='isolated-room-deadlines', daemon=True)
            self.thread.start()

    def _filename(self, key):
        return self.directory / (hashlib.sha256(key.encode()).hexdigest() + '.sqlite3')

    @contextmanager
    def _open(self, key, *, create=False):
        with self.locks_guard:
            lock = self.locks.get(key)
            if lock is None:
                lock = threading.RLock()
                self.locks[key] = lock
        with lock:
            path = self._filename(key)
            if path.is_symlink():
                raise ValueError('Room database cannot follow a symbolic link')
            if not create and not path.is_file():
                raise RoomError('Room not initialized', 404)
            db = sqlite3.connect(path, timeout=5)
            db.row_factory=sqlite3.Row
            try:
                db.execute('PRAGMA journal_mode=WAL')
                db.execute('PRAGMA foreign_keys=ON')
                def transaction(callback):
                    with db:
                        return callback()
                if key.split(':')[1]=='boss':
                    from .room_boss import BossRoomStore
                    store=BossRoomStore(db,transaction,question_cache=self.question_cache)
                else:store = RoomStore(db, transaction, question_cache=self.question_cache)
                if create:
                    store.install()
                yield store
            finally:
                db.close()

    def _key(self, value):
        if value.get('tenant') != self.tenant:
            raise RoomError('Tenant route mismatch', 403)
        return identity(self.tenant, value['game'], value['roomId'])

    def call(self, method, value, *, proof=False):
        if method not in METHODS:
            raise RoomError('Unknown room RPC')
        key = self._key(value)
        now = self.clock()
        with self._open(key, create=method == 'initialize_room') as store:
            if method == 'initialize_room':
                result = store.initialize(value['tenant'], value['game'], value['roomId'], value['snapshot'], value['admissions'])
            elif method == 'pin_boss_deck':
                result = store.pin(key,value['grade'],value['start'],value['questions'])
            elif method == 'admit_room':
                try:
                    result = store.admit(key, value['actor'], value['participant'], self.engine.admit, now)
                except RoomError as error:
                    if not proof or error.status not in (400,403,404,409,410,422):
                        raise
                    return {'rejected': True, 'committed': False, 'requestHash': fingerprint(value), 'status': error.status}
            elif method == 'read_room':
                result = store.read(key, value['actor'], self.engine.view, now, presence=self.engine.touch, settled_view=self.engine.decorate)
            elif method == 'summary_room':
                from .room_listing import summary
                _, state = store._load(key)
                result = summary(state)
            elif method == 'revoke_room':
                result = store.revoke(key, value['actor'])
            else:
                try:
                    result = store.command(key, value['actor'], value['commandId'], value.get('expectedRevision'), value['body'], self.engine.command, now, legacy=method == 'compat_command_room')
                except RoomError as error:
                    if not proof or error.status not in (400,403,404,409,410,422):
                        raise
                    return {'rejected': True, 'committed': False, 'requestHash': fingerprint(value), 'status': error.status}
        if method not in ('read_room', 'summary_room'):
            self.routes.add(key)
            self.after(key)
        if method == 'compat_command_room' and value.get('refreshView') is True:
            with self._open(key) as store:
                result = store.read(key, value['actor'], self.engine.view, self.clock(), presence=self.engine.touch, settled_view=self.engine.decorate)
        return result

    def after(self, key):
        now = self.clock()
        with self._open(key) as store:
            ready = store.delivery_due(key)
            pending = store.pending(key) if ready is not None and ready <= now else []
        # Never hold the Room writer/connection while acquiring the Main writer.
        for event in pending:
            try:
                if self.settle is None:
                    raise RuntimeError('Account bridge unavailable')
                receipt = self.settle(event)
                if not receipt.get('accepted') or receipt.get('eventId') != event['eventId']:
                    raise RoomError('Invalid account receipt', 503)
                with self._open(key) as store:
                    store.acknowledge(key, event['eventId'], event['signature'], receipt, now=now)
            except Exception:
                with self._open(key) as store:
                    store.postpone(key, event['eventId'], now)
        with self._open(key) as store:
            _, state = store._load(key)
            choices = [self.engine.due(state), store.delivery_due(key)]
            entry, directory_due = store.directory_work(key, now)
            public = state['room'].get('public', state['game'] != 'duel') is True and state['room'].get('playMode', 'human') == 'human'
        if entry is not None:
            try:
                for target in ('invite', 'waiting'):
                    item = dict(entry)
                    if target == 'waiting' and not public and item['status'] == 'waiting':
                        item['status'] = 'cancelled'
                    self.index.call('publish_room', {'tenant':self.tenant, 'index':target, 'entry':item})
                with self._open(key) as store:
                    store.directory_ack(entry)
                directory_due = None
            except Exception:
                with self._open(key) as store:
                    directory_due = store.directory_retry(now)
        with self._open(key) as store:
            revision, current = store._load(key)
            _, directory_due = store.directory_work(key, now)
            pending_due = store.delivery_due(key)
            choices = [self.engine.due(current), pending_due, directory_due, store.retain(key,now)]
            self.versions[key] = (revision, pending_due is None)
        choices = [value for value in choices if value is not None]
        self._schedule(key, max(now + 5, min(choices)) if choices else None)

    def _schedule(self, key, due):
        with self.condition:
            if self.deadlines.get(key) == due:
                return
            if due is None:
                self.deadlines.pop(key, None)
            else:
                self.deadlines[key] = due
                heapq.heappush(self.heap, (due, key))
            # Bound stale heap entries after many presence/mutation updates.
            if len(self.heap) > max(128, len(self.deadlines) * 3):
                self.heap = [(v, k) for k, v in self.deadlines.items()]
                heapq.heapify(self.heap)
            self.condition.notify_all()

    def _recover(self):
        # Only this adapter's generated files, never the application database.
        for path in self.directory.glob('*.sqlite3'):
            if path.is_symlink() or len(path.stem) != 64:
                continue
            db = sqlite3.connect('file:' + path.as_posix() + '?mode=ro', uri=True)
            try:
                if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='room_state_v1'").fetchone():
                    # A crash before the first RoomStore transaction can leave
                    # an empty, unacknowledged file. Admission delivery retries
                    # initialization; it is not evidence of a live room.
                    continue
                row = db.execute('SELECT identity,payload,revision FROM room_state_v1 WHERE singleton=1').fetchone()
                if not row:
                    continue
                key, raw, revision = row
                parts = key.split(':')
                if len(parts) != 3 or parts[0] != self.tenant or identity(*parts) != key or self._filename(key).name != path.name:
                    raise ValueError('Room recovery identity mismatch')
                outbox = db.execute('SELECT next_due FROM room_outbox_v1 WHERE acknowledged=0 LIMIT 1').fetchone()
                self.routes.add(key)
                self.versions[key] = (revision,outbox is None)
                delivery = db.execute("SELECT MIN(due_at) FROM room_delivery_v1 WHERE due_at>0").fetchone()
                state=json.loads(raw)
                if state['game']=='boss':
                    event=db.execute('SELECT status FROM boss_events WHERE id=?',(parts[2],)).fetchone()
                    state['room']['status']=event[0]
                    state['room']['nextDue']=db.execute('SELECT (MIN(current_issued)+60)*1000 FROM boss_members WHERE current_id IS NOT NULL').fetchone()[0] if event[0]=='open' else None
                values = [self.engine.due(state), outbox[0] if outbox else None,
                          delivery[0] if delivery and delivery[0] else None]
                values = [v for v in values if v is not None]
                if values:
                    self._schedule(key, max(self.clock() + 5, min(values)))
            finally:
                db.close()

    def advance(self, key):
        with self._open(key) as store:
            store.advance(key, self.engine.advance, self.clock())
        self.after(key)

    def boss_common(self,key):
        with self._open(key)as store:
            return store.common(key,self.clock())

    def _worker(self):
        while True:
            if self.frozen():
                with self.condition:
                    if self.stopping:return
                    self.condition.wait(.5)
                continue
            with self.condition:
                if self.stopping:
                    return
                while self.heap and self.deadlines.get(self.heap[0][1]) != self.heap[0][0]:
                    heapq.heappop(self.heap)
                if not self.heap:
                    self.condition.wait(1)
                    continue
                due, key = self.heap[0]
                delay = (due - self.clock()) / 1000
                if delay > 0:
                    self.condition.wait(min(delay, 1))
                    continue
                heapq.heappop(self.heap)
                self.deadlines.pop(key, None)
            try:
                self.advance(key)
            except Exception:
                logging.getLogger(__name__).warning('Isolated room deadline needs retry')
                self._schedule(key, self.clock() + 5000)

    def close(self):
        with self.condition:
            self.stopping = True
            self.condition.notify_all()
        if self.thread:
            self.thread.join(timeout=5)
