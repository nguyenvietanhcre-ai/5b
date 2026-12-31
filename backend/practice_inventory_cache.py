"""Process-local public inventory cache. Never store a student's wallet, answers or clock."""
from collections import OrderedDict
import json,zlib
from pathlib import Path
import sqlite3
from threading import RLock

_cache=OrderedDict()
_lock=RLock()
LIMIT=20
MAX_BYTES=4*1024*1024

def decode(value):return json.loads(zlib.decompress(value))if isinstance(value,bytes)else json.loads(value)


def _key(db,grade,*,allow_writer=False):
    if hasattr(db,'public_inventory_key'):
        # The tenant adapter reads its logical source revision synchronously.
        # Cache publication is separately prohibited during a write replay.
        return db.public_inventory_key(grade)
    if not db.in_transaction or not allow_writer and not db.execute('PRAGMA query_only').fetchone()[0]:
        return None
    filename=next((row[2] for row in db.execute('PRAGMA database_list') if row[1]=='main'),'')
    # In-memory clones can have the same revision identity but divergent contents.
    if not filename:
        return None
    try:
        revision=db.execute('SELECT identity,generation FROM practice_inventory_revision_v1 WHERE id=1').fetchone()
        if revision is None:return None
        path=Path(filename).resolve();stat=path.stat()
        return (str(path),stat.st_dev,stat.st_ino,revision[0],revision[1],grade)
    except (sqlite3.OperationalError,OSError):
        return None


_build_locks={}

def get(db,grade,build):
    key=_key(db,grade,allow_writer=True)
    if key is None:return build()
    readonly=bool(db.execute('PRAGMA query_only').fetchone()[0])and getattr(db,'public_inventory_committed',True)
    with _lock:
        encoded=_cache.get(key)
        if encoded is not None:_cache.move_to_end(key)
        gate=_build_locks.setdefault(key,RLock()) if encoded is None and readonly else None
    # Writers may reuse only a committed projection for their exact source
    # revision. They must never publish uncommitted content into this cache.
    if not readonly:
        if encoded is not None:return decode(encoded)
        # A transaction may use its exact persisted source projection without
        # publishing any uncommitted state to the process-wide cache.
        from .public_metadata import lookup
        value=lookup(db,grade)
        return build()if value is None else value
    if encoded is None:
        with gate:
            with _lock:encoded=_cache.get(key)
            if encoded is None:
                from .public_metadata import lookup
                value=lookup(db,grade)
                encoded=zlib.compress(json.dumps(build() if value is None else value,ensure_ascii=False,separators=(',',':')).encode(),1)
                del value
                with _lock:
                    _cache[key]=encoded
                    while len(_cache)>LIMIT or sum(len(v)for v in _cache.values())>MAX_BYTES:
                        old,_=_cache.popitem(last=False);_build_locks.pop(old,None)
    return decode(encoded)
