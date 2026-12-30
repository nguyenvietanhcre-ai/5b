"""Small, versioned room protocol. No account, wallet or curriculum storage.

Actor/admission data is supplied by an authenticated server bridge, never taken
from a browser body. Room commands and settlement delivery use separate keys.
"""
import hashlib
import json
import math
import re

VERSION = 1
OBSERVER = '0'*32
GAMES = frozenset(('duel', 'capture_flag', 'animal_race', 'boss', 'duel_bot'))
TERMINAL = frozenset(('finished', 'cancelled', 'expired', 'defeated'))
# Internal snapshots include up to 80 pinned questions. Keep enough room for
# the approved text/diagram payloads while leaving envelope space below the
# bridge's conservative 2 MiB bound.
MAX_BODY = 1536 * 1024


class RoomError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def packed(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def fingerprint(value):
    return hashlib.sha256(packed(value).encode()).hexdigest()


def identity(tenant, game, room_id):
    if not isinstance(tenant, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', tenant):
        raise RoomError('Invalid tenant')
    if game not in GAMES:
        raise RoomError('Invalid game')
    pattern = r'\d{4}-\d{2}-\d{2}-(?:toi|sang|test\d{4}|test-h(?:[01]\d|2[0-3]))' if game == 'boss' else r'[a-f0-9]{32}'
    if not isinstance(room_id, str) or not re.fullmatch(pattern, room_id):
        raise RoomError('Invalid room')
    return f'{tenant}:{game}:{room_id}'


def finite_time(now):
    if type(now) not in (int, float) or not math.isfinite(now) or now < 0:
        raise RoomError('Invalid clock')
    return int(now)


def actor_key(actor):
    if (not isinstance(actor, dict) or type(actor.get('studentId')) is not int
            or actor['studentId'] < 1 or not isinstance(actor.get('generation'), str)
            or not re.fullmatch(r'[a-f0-9]{32,64}', actor['generation'])):
        raise RoomError('Admission required', 403)
    return f"{actor['studentId']}:{actor['generation']}"


def command_key(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{16,100}', value):
        raise RoomError('Command identity required')
    return value


def bounded(value,*,maximum=MAX_BODY):
    try:
        raw = packed(value)
    except (ValueError, TypeError, RecursionError) as error:
        raise RoomError('Invalid room payload') from error
    if len(raw.encode()) > maximum:
        raise RoomError('Room payload too large', 413)
    return raw
