"""Sharded, bounded waiting-room index. Never an admission/claim authority."""
import hashlib
import json
import re
from .room_protocol import RoomError, identity, finite_time, fingerprint

BUCKETS = 16
PAGE_SIZE = 25
SCHEMA = (
    'CREATE TABLE IF NOT EXISTS room_directory_v1 (room_key TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, game TEXT NOT NULL, grade INTEGER NOT NULL, pool TEXT NOT NULL, status TEXT NOT NULL, human_count INTEGER NOT NULL, capacity INTEGER NOT NULL, created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL, revision INTEGER NOT NULL, metadata_json TEXT NOT NULL)',
    'CREATE INDEX IF NOT EXISTS room_directory_waiting_v1 ON room_directory_v1(game,grade,pool,status,created_at,room_key)',
)


def waiting_key(tenant, game, grade, pool, bucket):
    identity(tenant, game, '0' * 32)
    if game not in ('duel', 'capture_flag', 'animal_race') or type(grade) is not int or grade not in range(1, 6):
        raise RoomError('Invalid waiting-room scope')
    if not isinstance(pool, str) or len(pool) > 100 or type(bucket) is not int or bucket not in range(BUCKETS):
        raise RoomError('Invalid waiting-room shard')
    pool_hash = hashlib.sha256(pool.encode()).hexdigest()[:24]
    return f'{tenant}:waiting:{game}:{grade}:{pool_hash}:{bucket:x}'


def invite_key(tenant, game, code):
    identity(tenant, game, '0' * 32)
    if not isinstance(code, str) or not re.fullmatch(r'[A-Z0-9]{6,8}', code):
        raise RoomError('Invalid invite code')
    bucket = hashlib.sha256(code.encode()).hexdigest()[:2]
    return f'{tenant}:invites:{game}:{bucket}'


class RoomDirectoryStore:
    def __init__(self, db, transaction):
        self.db, self.transaction = db, transaction

    def install(self):
        def work():
            for sql in SCHEMA:
                self.db.execute(sql)
        return self.transaction(work)

    @staticmethod
    def validate(entry):
        required = {'roomKey', 'code', 'game', 'grade', 'pool', 'status', 'humans', 'capacity', 'createdAt', 'expiresAt', 'revision'}
        if not isinstance(entry, dict) or not required.issubset(entry) or set(entry)-required-{'scope','display'}:
            raise RoomError('Invalid room listing')
        if not isinstance(entry['roomKey'], str) or len(entry['roomKey']) > 180:
            raise RoomError('Invalid room route')
        parts = entry['roomKey'].split(':')
        if len(parts) != 3 or parts[1] != entry['game'] or identity(*parts) != entry['roomKey']:
            raise RoomError('Listing identity mismatch')
        if not re.fullmatch(r'[A-Z0-9]{6,8}', entry['code']) or entry['game'] not in ('duel', 'capture_flag', 'animal_race'):
            raise RoomError('Invalid listing kind')
        if type(entry['grade']) is not int or entry['grade'] not in range(1, 6) or not isinstance(entry['pool'], str) or len(entry['pool']) > 100:
            raise RoomError('Invalid listing scope')
        if entry['status'] not in ('waiting', 'challenged', 'preparing', 'playing', 'intermission', 'finished', 'cancelled'):
            raise RoomError('Invalid listing state')
        if 'scope' in entry and entry['scope'] not in ('weekly','exam'):
            raise RoomError('Invalid room scope')
        if 'display' in entry:
            display = entry['display']
            if not isinstance(display, dict) or set(display)-{'name','mascot','xp','level','wins','losses'}:
                raise RoomError('Invalid listing display')
            for name, value in display.items():
                if name in ('name','mascot'):
                    if not isinstance(value,str) or len(value)>120:raise RoomError('Invalid listing display')
                elif type(value) is not int or not 0<=value<=1000000000:
                    raise RoomError('Invalid listing display')
        for key in ('humans', 'capacity', 'createdAt', 'expiresAt', 'revision'):
            if type(entry[key]) is not int or entry[key] < 0:
                raise RoomError('Invalid listing number')
        if not 1 <= entry['capacity'] <= 5 or entry['humans'] > entry['capacity'] or entry['expiresAt'] <= entry['createdAt']:
            raise RoomError('Invalid listing capacity or lifetime')

    def publish(self, entry):
        self.validate(entry)
        def work():
            old = self.db.execute('SELECT revision,code FROM room_directory_v1 WHERE room_key=?', (entry['roomKey'],)).fetchone()
            if old and (old[0] > entry['revision'] or old[1] != entry['code']):
                return {'accepted': False, 'reason': 'stale-or-rebound'}
            if old and old[0] == entry['revision']:
                stored = self.lookup(entry['code'])
                if fingerprint(stored) != fingerprint(entry):
                    raise RoomError('Listing revision reused', 409)
                return {'accepted': True, 'replayed': True}
            if old:
                stored = self.lookup(entry['code'])
                if any(stored.get(k) != entry.get(k) for k in ('game', 'grade', 'pool', 'capacity', 'createdAt', 'scope','display')):
                    raise RoomError('Listing immutable scope changed', 409)
            other = self.db.execute('SELECT room_key FROM room_directory_v1 WHERE code=?', (entry['code'],)).fetchone()
            if other and other[0] != entry['roomKey']:
                raise RoomError('Invite code already reserved', 409)
            values = tuple(entry[k] for k in ('roomKey', 'code', 'game', 'grade', 'pool', 'status', 'humans', 'capacity', 'createdAt', 'expiresAt', 'revision'))
            values += (json.dumps({k:entry[k] for k in ('scope','display') if k in entry},ensure_ascii=False,sort_keys=True),)
            self.db.execute('INSERT INTO room_directory_v1 VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(room_key) DO UPDATE SET status=excluded.status,human_count=excluded.human_count,expires_at=excluded.expires_at,revision=excluded.revision', values)
            return {'accepted': True, 'replayed': False}
        return self.transaction(work)

    @staticmethod
    def _public(row):
        value = dict(zip(('roomKey', 'code', 'game', 'grade', 'pool', 'status', 'humans', 'capacity', 'createdAt', 'expiresAt', 'revision'), row[:11]))
        value.update(json.loads(row[11]))
        return value

    def lookup(self, code):
        row = self.db.execute('SELECT * FROM room_directory_v1 WHERE code=?', (code,)).fetchone()
        return self._public(row) if row else None

    def waiting(self, game, grade, pool, now, cursor=None):
        now = finite_time(now)
        if cursor is not None and (not isinstance(cursor, list) or len(cursor) != 2 or type(cursor[0]) is not int or not isinstance(cursor[1], str)):
            raise RoomError('Invalid directory cursor')
        after, key = cursor or (-1, '')
        rows = self.db.execute("SELECT * FROM room_directory_v1 WHERE game=? AND grade=? AND pool=? AND status='waiting' AND human_count<capacity AND expires_at>? AND (created_at,room_key)>(?,?) ORDER BY created_at,room_key LIMIT ?", (game, grade, pool, now, after, key, PAGE_SIZE + 1)).fetchall()
        values = [self._public(r) for r in rows[:PAGE_SIZE]]
        next_cursor = [values[-1]['createdAt'], values[-1]['roomKey']] if len(rows) > PAGE_SIZE else None
        return {'rooms': values, 'nextCursor': next_cursor}
