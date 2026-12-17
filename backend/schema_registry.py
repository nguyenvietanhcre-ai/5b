"""Bounded structural metadata only; never cache accounts, roles or balances."""
from collections import OrderedDict
from pathlib import Path
from threading import RLock

_lock=RLock();_entries=OrderedDict();MAX_ENTRIES=16

def identity(target):
    storage=getattr(target,'storage',None)
    if storage is not None:
        marker=getattr(target,'public_cache_identity',storage)
        return ('storage',id(marker),getattr(target,'cache_namespace','')),marker
    path=getattr(target,'path',target)
    if not isinstance(path,(str,Path))or str(path)==':memory:':return None,None
    try:
        path=Path(path).resolve();stat=path.stat()
    except(OSError,ValueError):return None,None
    return ('file',str(path),stat.st_dev,stat.st_ino),None

def relations(db,key,guard,*,publish=False,lookup_only=False):
    committed_structure=getattr(db,'committed_structure',None)
    if callable(committed_structure):
        snapshot=committed_structure()
        if snapshot is not None:return snapshot
    if key is None:return None if lookup_only else {r[0]:r[1]for r in db.execute("SELECT name,type FROM sqlite_master WHERE type IN('table','view')")}
    structural_version=getattr(db,'structural_version',None)
    version=structural_version()if callable(structural_version)else db.execute('PRAGMA schema_version').fetchone()[0]
    cache_key=(key,version)
    with _lock:
        entry=_entries.get(cache_key)
        if entry is not None and entry[0]is guard:
            _entries.move_to_end(cache_key);return entry[1]
        if lookup_only:return None
        result={r[0]:r[1]for r in db.execute("SELECT name,type FROM sqlite_master WHERE type IN('table','view')")}
        # Only a query_only snapshot may publish. An uncommitted DDL/rollback
        # must never poison another connection with the same schema version.
        if publish:
            _entries[cache_key]=(guard,result)
            while len(_entries)>MAX_ENTRIES:_entries.popitem(last=False)
        return result

def clear():
    with _lock:_entries.clear()
