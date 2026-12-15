"""Ephemeral online presence, independent of durable answers and rewards."""
import threading
import time

_lock = threading.Lock()
_rooms = {}


def touch(database, room, student, now=None):
    now = time.monotonic() if now is None else now
    key = (str(database), room)
    with _lock:
        active = _rooms.setdefault(key, {})
        active[student] = now
        for sid in list(active):
            if active[sid] < now - 35:
                del active[sid]
        if len(_rooms) > 128:
            for old in list(_rooms):
                if max(_rooms[old].values(), default=0) < now - 60:
                    del _rooms[old]
        return tuple(active)


def online(database, room):
    now = time.monotonic()
    with _lock:
        return tuple(sid for sid, seen in _rooms.get((str(database), room), {}).items() if seen >= now - 35)
