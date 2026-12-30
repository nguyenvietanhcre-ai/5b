"""Room-only SQLite schema, used with native SQLite and DO SQL adapters.

Callers supply an atomic transaction runner. No transaction spans a network call.
The singleton key is intentional: each DB belongs to exactly one room object.
"""
from .room_protocol import RoomError, actor_key, bounded, command_key, fingerprint, identity, packed, finite_time
import json
import hashlib
import threading
import time
from collections import OrderedDict

SCHEMA = (
    'CREATE TABLE IF NOT EXISTS room_questions_v1 (singleton INTEGER PRIMARY KEY CHECK(singleton=1), signature TEXT NOT NULL, payload TEXT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS room_state_v1 (singleton INTEGER PRIMARY KEY CHECK(singleton=1), identity TEXT NOT NULL UNIQUE, revision INTEGER NOT NULL, payload TEXT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS room_members_v1 (student_id INTEGER PRIMARY KEY, generation TEXT NOT NULL, revoked INTEGER NOT NULL DEFAULT 0 CHECK(revoked IN (0,1)))',
    'CREATE TABLE IF NOT EXISTS room_commands_v1 (actor TEXT NOT NULL, command_id TEXT NOT NULL, signature TEXT NOT NULL, response TEXT NOT NULL, PRIMARY KEY(actor,command_id))',
    'CREATE TABLE IF NOT EXISTS room_outbox_v1 (event_id TEXT PRIMARY KEY, signature TEXT NOT NULL, payload TEXT NOT NULL, acknowledged INTEGER NOT NULL DEFAULT 0 CHECK(acknowledged IN (0,1)), receipt TEXT, attempts INTEGER NOT NULL DEFAULT 0, next_due INTEGER NOT NULL DEFAULT 0)',
    'CREATE TABLE IF NOT EXISTS room_delivery_v1 (kind TEXT PRIMARY KEY, signature TEXT NOT NULL, due_at INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0)',
)
RETENTION_MS = 30 * 86400000


class QuestionCache:
    """Bounded immutable snapshots, keyed by full room identity and hash."""
    def __init__(self, maximum=4 * 1024 * 1024):
        self.maximum, self.bytes = maximum, 0
        self.values = OrderedDict()
        self.lock = threading.RLock()

    def get(self, key):
        with self.lock:
            value = self.values.get(key)
            if value is not None:
                self.values.move_to_end(key)
                return value[1]
        return None

    def put(self, key, raw, questions):
        size = len(raw.encode())
        if size > self.maximum:
            return
        with self.lock:
            old = self.values.pop(key, None)
            if old:
                self.bytes -= old[0]
            self.values[key] = (size, tuple(questions))
            self.bytes += size
            while self.bytes > self.maximum:
                _, value = self.values.popitem(last=False)
                self.bytes -= value[0]

    def discard(self, key):
        with self.lock:
            old = self.values.pop(key, None)
            if old:
                self.bytes -= old[0]


class RoomStore:
    def __init__(self, db, transaction, *, question_cache=None):
        self.db, self.transaction = db, transaction
        self.question_cache = question_cache or QuestionCache()

    @staticmethod
    def _state_raw(state, question_hash=None):
        copy = {**state, 'room': dict(state['room'])}
        signature = question_hash or state.get('_roomQuestionHash')
        if signature:
            copy['_roomQuestionHash'] = signature
            copy['room'].pop('questions', None)
        return bounded(copy)

    def install(self):
        def work():
            for sql in SCHEMA:
                self.db.execute(sql)
        return self.transaction(work)

    def initialize(self, tenant, game, room_id, snapshot, admissions):
        key = identity(tenant, game, room_id)
        raw = bounded(snapshot)
        if (not isinstance(snapshot, dict) or snapshot.get('game') != game
                or not isinstance(snapshot.get('room'), dict) or snapshot['room'].get('id') != room_id):
            raise RoomError('Snapshot identity mismatch', 403)
        if not isinstance(admissions, list) or not 1 <= len(admissions) <= 512:
            raise RoomError('Invalid admission count')
        for actor in admissions:
            actor_key(actor)
        if len({a['studentId'] for a in admissions}) != len(admissions):
            raise RoomError('Duplicate member')
        if set(snapshot.get('members', {})) != {str(a['studentId']) for a in admissions}:
            raise RoomError('Snapshot membership mismatch', 403)
        def work():
            old = self.db.execute('SELECT identity,payload FROM room_state_v1 WHERE singleton=1').fetchone()
            if old:
                # Initialization retries cannot reset progress or re-admit a
                # revoked participant. Compare immutable creation receipt.
                receipt = self.db.execute('SELECT signature FROM room_commands_v1 WHERE actor=? AND command_id=?', ('system', 'initialize')).fetchone()
                if old[0] != key or not receipt or receipt[0] != fingerprint([key, snapshot, admissions]):
                    raise RoomError('Room already initialized', 409)
                return {'identity': key, 'initialized': True, 'replayed': True}
            questions = snapshot['room'].get('questions')
            if not isinstance(questions, (list, tuple)) or not questions:
                raise RoomError('Immutable question snapshot required')
            question_raw = bounded(questions)
            question_hash = hashlib.sha256(question_raw.encode()).hexdigest()
            self.db.execute('INSERT INTO room_questions_v1 VALUES(1,?,?)', (question_hash, question_raw))
            self.db.execute('INSERT INTO room_state_v1 VALUES(1,?,?,?)', (key, 0, self._state_raw(snapshot, question_hash)))
            for actor in admissions:
                self.db.execute('INSERT INTO room_members_v1(student_id,generation) VALUES(?,?)', (actor['studentId'], actor['generation']))
            self.db.execute('INSERT INTO room_commands_v1 VALUES(?,?,?,?)', ('system', 'initialize', fingerprint([key, snapshot, admissions]), '{}'))
            return {'identity': key, 'initialized': True, 'replayed': False}
        return self.transaction(work)

    def _load(self, expected_identity):
        row = self.db.execute('SELECT identity,revision,payload FROM room_state_v1 WHERE singleton=1').fetchone()
        if not row:
            raise RoomError('Room not initialized', 404)
        if row[0] != expected_identity:
            raise RoomError('Room route mismatch', 403)
        state = json.loads(row[2])
        if state.get('_roomQuestionHash'):
            signature = state['_roomQuestionHash']
            questions = self.question_cache.get((expected_identity, signature))
            if questions is None:
                stored = self.db.execute('SELECT signature,payload FROM room_questions_v1 WHERE singleton=1').fetchone()
                if not stored or stored[0] != signature or hashlib.sha256(stored[1].encode()).hexdigest() != signature:
                    raise RoomError('Room question snapshot mismatch', 503)
                questions = tuple(json.loads(stored[1]))
                self.question_cache.put((expected_identity, signature), stored[1], questions)
            state['room']['questions'] = questions
        return row[1], state

    def admit(self, expected_identity, actor, participant, reducer, now):
        member_key = actor_key(actor)
        bounded(participant)
        now = finite_time(now)
        signature = fingerprint([member_key, participant])
        def work():
            revision, state = self._load(expected_identity)
            old = self.db.execute('SELECT signature,response FROM room_commands_v1 WHERE actor=? AND command_id=?', ('system', 'admit:' + member_key)).fetchone()
            if old:
                if old[0] != signature:
                    raise RoomError('Admission identity reused', 409)
                return json.loads(old[1])
            existing = self.db.execute('SELECT generation FROM room_members_v1 WHERE student_id=?', (actor['studentId'],)).fetchone()
            if existing and str(actor['studentId']) in state['members']:
                raise RoomError('Member already admitted', 409)
            new, public = reducer(state, actor, participant, now)
            response = {'revision': revision + 1, 'room': public, 'identity': expected_identity, 'admitted': True}
            self.db.execute('UPDATE room_state_v1 SET revision=?,payload=? WHERE singleton=1', (revision + 1, self._state_raw(new)))
            self.db.execute('INSERT INTO room_members_v1(student_id,generation) VALUES(?,?) ON CONFLICT(student_id) DO UPDATE SET generation=excluded.generation,revoked=0', (actor['studentId'], actor['generation']))
            self.db.execute('INSERT INTO room_commands_v1 VALUES(?,?,?,?)', ('system', 'admit:' + member_key, signature, bounded(response)))
            return response
        return self.transaction(work)

    def _authorize(self, actor):
        key = actor_key(actor)
        member = self.db.execute('SELECT generation,revoked FROM room_members_v1 WHERE student_id=?', (actor['studentId'],)).fetchone()
        if not member or member[0] != actor['generation'] or member[1]:
            raise RoomError('Admission changed', 403)
        return key

    def read(self, expected_identity, actor, view, now, *, presence=None, settled_view=None):
        now = finite_time(now)
        def work():
            self._authorize(actor)
            revision, state = self._load(expected_identity)
            if presence is not None and presence(state, actor, now):
                self.db.execute('UPDATE room_state_v1 SET payload=? WHERE singleton=1', (self._state_raw(state),))
            public = view(state, actor, now)
            if settled_view is not None and state['room']['status'] in ('finished','cancelled','expired','defeated'):
                row = self.db.execute('SELECT receipt FROM room_outbox_v1 WHERE event_id=? AND acknowledged=1', (expected_identity + ':settlement:1',)).fetchone()
                if row:
                    selected = json.loads(row[0]).get('results',{}).get(str(actor['studentId']))
                    public = settled_view(state, actor, public, selected)
            return {'revision': revision, 'room': public}
        return self.transaction(work)

    def command(self, expected_identity, actor, command_id, expected_revision, body, reducer, now, *, legacy=False):
        command_key(command_id)
        if not (legacy and expected_revision is None) and (type(expected_revision) is not int or expected_revision < 0):
            raise RoomError('Revision required')
        bounded(body)
        now = finite_time(now)
        signature = fingerprint([expected_identity, expected_revision, body])
        def work():
            member_key = self._authorize(actor)
            revision, state = self._load(expected_identity)
            if state.get('_compacted'):
                raise RoomError('Final history is held by account authority', 410)
            old = self.db.execute('SELECT signature,response FROM room_commands_v1 WHERE actor=? AND command_id=?', (member_key, command_id)).fetchone()
            if old:
                if old[0] != signature:
                    raise RoomError('Command identity reused', 409)
                response=json.loads(old[1])
                if response.get('_roomBotReceipt')==1:
                    from .room_bot import unpack_receipt
                    response=unpack_receipt(response,state)
                elif response.get('_roomDuelReceipt')==1:
                    from .room_receipts import unpack_command
                    response=unpack_command(response,state)
                return response
            if expected_revision is not None and revision != expected_revision:
                raise RoomError('Room revision changed', 409)
            next_state, public, event = reducer(state, actor, body, now)
            raw = self._state_raw(next_state)
            response = {'revision': revision + 1, 'room': public}
            self.db.execute('UPDATE room_state_v1 SET revision=?,payload=? WHERE singleton=1', (revision + 1, raw))
            if event is not None:
                self._enqueue(expected_identity, event)
            stored=response
            if next_state['game']=='duel' and next_state['room'].get('playMode')=='bot':
                from .room_bot import pack_receipt
                stored=pack_receipt(response)
            elif next_state['game']=='duel':
                from .room_receipts import pack_command
                stored=pack_command(response)
            self.db.execute('INSERT INTO room_commands_v1 VALUES(?,?,?,?)', (member_key, command_id, signature, bounded(stored)))
            return response
        return self.transaction(work)

    def advance(self, expected_identity, reducer, now):
        """Alarm delivery is at least once; unchanged state does not bump rev."""
        now = finite_time(now)
        def work():
            revision, state = self._load(expected_identity)
            if state.get('_compacted'):
                return {'revision': revision}
            before = self._state_raw(state)
            new, event = reducer(state, now)
            raw = self._state_raw(new)
            if raw != before:
                self.db.execute('UPDATE room_state_v1 SET revision=?,payload=? WHERE singleton=1', (revision + 1, raw))
            if event is not None:
                self._enqueue(expected_identity, event)
            return {'revision': revision + int(raw != before)}
        return self.transaction(work)

    def _enqueue(self, expected_identity, event):
        raw = bounded(event,maximum=1900*1024)
        event_id = expected_identity + ':settlement:1'
        old = self.db.execute('SELECT signature FROM room_outbox_v1 WHERE event_id=?', (event_id,)).fetchone()
        if old and old[0] != fingerprint(event):
            raise RoomError('Settlement changed after finalization', 409)
        if not old:
            self.db.execute('INSERT INTO room_outbox_v1(event_id,signature,payload) VALUES(?,?,?)', (event_id, fingerprint(event), raw))

    def pending(self, expected_identity):
        def work():
            self._load(expected_identity)
            return [{'eventId': r[0], 'signature': r[1], 'payload': json.loads(r[2])} for r in self.db.execute('SELECT event_id,signature,payload FROM room_outbox_v1 WHERE acknowledged=0 LIMIT 1').fetchall()]
        return self.transaction(work)

    def acknowledge(self, expected_identity, event_id, signature, receipt, *, now=None):
        bounded(receipt)
        if receipt.get('accepted') is not True or receipt.get('eventId') != event_id:
            raise RoomError('Invalid account receipt', 409)
        now = finite_time(time.time() * 1000 if now is None else now)
        def work():
            self._load(expected_identity)
            row = self.db.execute('SELECT signature,acknowledged,receipt FROM room_outbox_v1 WHERE event_id=?', (event_id,)).fetchone()
            if not row or row[0] != signature:
                raise RoomError('Unknown settlement receipt', 409)
            if row[1] and row[2] != packed(receipt):
                raise RoomError('Settlement receipt changed', 409)
            self.db.execute('UPDATE room_outbox_v1 SET acknowledged=1,receipt=? WHERE event_id=?', (packed(receipt), event_id))
            if not row[1] and receipt.get('historyReady') is True:
                self.db.execute("INSERT OR IGNORE INTO room_delivery_v1 VALUES('retention',?,?,0)", (event_id, now + RETENTION_MS))
            return {'acknowledged': True}
        return self.transaction(work)

    def delivery_due(self, expected_identity):
        def work():
            self._load(expected_identity)
            row = self.db.execute('SELECT next_due FROM room_outbox_v1 WHERE acknowledged=0 LIMIT 1').fetchone()
            return row[0] if row else None
        return self.transaction(work)

    def account_result(self, expected_identity, actor):
        def work():
            self._authorize(actor)
            self._load(expected_identity)
            row = self.db.execute('SELECT receipt FROM room_outbox_v1 WHERE event_id=? AND acknowledged=1', (expected_identity + ':settlement:1',)).fetchone()
            if not row:
                return None
            receipt = json.loads(row[0])
            return receipt.get('results', {}).get(str(actor['studentId']))
        return self.transaction(work)

    def postpone(self, expected_identity, event_id, now):
        now = finite_time(now)
        def work():
            self._load(expected_identity)
            row = self.db.execute('SELECT attempts FROM room_outbox_v1 WHERE event_id=? AND acknowledged=0', (event_id,)).fetchone()
            if row:
                delay = min(300000, 1000 * 2 ** min(row[0], 9))
                self.db.execute('UPDATE room_outbox_v1 SET attempts=attempts+1,next_due=? WHERE event_id=?', (now + delay, event_id))
        return self.transaction(work)

    def revoke(self, expected_identity, actor):
        actor_key(actor)
        def work():
            self._load(expected_identity)
            self.db.execute('UPDATE room_members_v1 SET revoked=1 WHERE student_id=? AND generation=?', (actor['studentId'], actor['generation']))
            return {'revoked': True}
        return self.transaction(work)

    def directory_work(self, expected_identity, now):
        from .room_listing import listing, listing_signature
        def work():
            revision, state = self._load(expected_identity)
            entry = state.get('_retainedListing') if state.get('_compacted') else listing(expected_identity, revision, state)
            if entry is None:
                return None, None
            signature = listing_signature(entry)
            row = self.db.execute("SELECT signature,due_at FROM room_delivery_v1 WHERE kind='directory'").fetchone()
            if row and row[0] == signature:
                return None, row[1] or None
            if row and row[1] > now:
                return None, row[1]
            return entry, now
        return self.transaction(work)

    def directory_ack(self, entry):
        from .room_listing import listing_signature
        return self.transaction(lambda: self.db.execute("INSERT INTO room_delivery_v1 VALUES('directory',?,0,0) ON CONFLICT(kind) DO UPDATE SET signature=excluded.signature,due_at=0,attempts=0", (listing_signature(entry),)))

    def directory_retry(self, now):
        def work():
            old = self.db.execute("SELECT attempts FROM room_delivery_v1 WHERE kind='directory'").fetchone()
            attempts = old[0] if old else 0
            due = now + min(300000, 1000 * 2 ** min(attempts, 9))
            self.db.execute("INSERT INTO room_delivery_v1 VALUES('directory','',?,1) ON CONFLICT(kind) DO UPDATE SET due_at=excluded.due_at,attempts=room_delivery_v1.attempts+1", (due,))
            return due
        return self.transaction(work)

    def retain(self, expected_identity, now):
        """Compact only after Main history ACK and terminal directory ACK.

        Keep fencing/tombstone and compact receipt; never delete account history,
        active rooms, or unsettled outbox. The first ACK starts a fixed 30 days.
        """
        from .room_listing import listing, listing_signature, summary
        def work():
            revision, state = self._load(expected_identity)
            due = self.db.execute("SELECT due_at FROM room_delivery_v1 WHERE kind='retention'").fetchone()
            if not due or state.get('_compacted'):
                return None
            if due[0] > now:
                return due[0]
            ack = self.db.execute('SELECT receipt FROM room_outbox_v1 WHERE event_id=? AND acknowledged=1', (expected_identity + ':settlement:1',)).fetchone()
            if state['room']['status'] not in ('finished','cancelled','expired','defeated') or not ack or not json.loads(ack[0]).get('historyReady'):
                return now + 300000
            entry = listing(expected_identity, revision, state)
            directory = self.db.execute("SELECT signature,due_at FROM room_delivery_v1 WHERE kind='directory'").fetchone()
            if entry is not None and (not directory or directory[1] or directory[0] != listing_signature(entry)):
                return now + 300000
            summary_value = summary(state)
            minimal = {'game':state['game'], 'room':summary_value, 'members':{sid:{} for sid in state['members']},
                       '_compacted':True, '_retainedListing':entry}
            self.db.execute('UPDATE room_state_v1 SET payload=? WHERE singleton=1', (packed(minimal),))
            self.db.execute('DELETE FROM room_questions_v1')
            self.db.execute('DELETE FROM room_commands_v1')
            self.db.execute("UPDATE room_outbox_v1 SET payload='{}' WHERE acknowledged=1")
            self.db.execute("DELETE FROM room_delivery_v1 WHERE kind='retention'")
            self.question_cache.discard((expected_identity, state.get('_roomQuestionHash')))
            return None
        return self.transaction(work)
