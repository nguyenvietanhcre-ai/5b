"""Revision-bound public standings only; never cache a principal or question."""
import json,os,sqlite3,threading
from collections import OrderedDict
from types import MappingProxyType
from .schema_capabilities import schema_probe
from .schema_registry import identity

MAX_ENTRIES=128
MAX_BYTES=2*1024*1024
_lock=threading.RLock();_cache=OrderedDict();_bytes=0

class Unavailable(Exception):pass

def enabled(db):
    return os.environ.get('MAM_TOAN_BOSS_BOARD_V1')=='1'and bool(schema_probe(db,'boss_board_epoch_v1').fetchone())and bool(schema_probe(db,'boss_board_versions_v1').fetchone())

def stable_read(db):
    base=db
    for _ in range(4):
        if type(base).__module__ in('backend.transaction_memo','backend.read_memo'):base=base.db
        else:break
    if isinstance(base,sqlite3.Connection):return bool(getattr(db,'_schema_read_only',False)and base.in_transaction)
    # This exact adapter performs synchronous SQL in one DO turn. A writer or
    # an unknown wrapper never publishes a shared entry.
    known=(type(base).__module__,type(base).__name__)in(('sqlite_storage','Connection'),('learning_storage','LearningConnection'))
    return known and not base.in_transaction

def clear():
    global _bytes
    with _lock:_cache.clear();_bytes=0

def stats():
    with _lock:return{'entries':len(_cache),'bytes':_bytes,'maxEntries':MAX_ENTRIES,'maxBytes':MAX_BYTES}

def rows(db,event,grade):
    return tuple(MappingProxyType(dict(r))for r in db.execute('SELECT b.student_id,s.full_name,b.correct,b.answer_seconds FROM boss_members b JOIN students s ON s.id=b.student_id WHERE b.event_id=? AND b.grade=? AND b.submitted>0 ORDER BY b.correct DESC,b.answer_seconds,b.student_id LIMIT 50',(event,grade)).fetchall())

def read_many(db,database,pairs):
    global _bytes
    pairs=list(dict.fromkeys((str(event),int(grade))for event,grade in pairs))
    if not pairs:return{}
    if len(pairs)==1:
        event,grade=pairs[0]
        revisions=db.execute('SELECT ? event_id,? grade,e.epoch,e.names_version,v.version FROM boss_board_epoch_v1 e LEFT JOIN boss_board_versions_v1 v ON v.event_id=? AND v.grade=? WHERE e.id=1',(event,grade,event,grade)).fetchall()
    else:
        packed=json.dumps([{'event':event,'grade':grade}for event,grade in pairs],separators=(',',':'))
        revisions=db.execute("SELECT json_extract(j.value,'$.event') event_id,json_extract(j.value,'$.grade') grade,e.epoch,e.names_version,v.version FROM json_each(?) j CROSS JOIN boss_board_epoch_v1 e LEFT JOIN boss_board_versions_v1 v ON v.event_id=json_extract(j.value,'$.event')AND v.grade=json_extract(j.value,'$.grade') WHERE e.id=1",(packed,)).fetchall()
    if len(revisions)!=len(pairs):raise Unavailable('Boss board metadata is not ready')
    # api.connect already binds this exact memo to the current DB identity.
    # Reuse that checked key; do not resolve/stat the same file a second time.
    if(type(db).__module__,type(db).__name__)==('backend.transaction_memo','TransactionMemo')and vars(db).get('_schema_key')is not None:
        root,guard=vars(db)['_schema_key'],vars(db)['_schema_guard']
    else:root,guard=identity(database)
    share=root is not None and stable_read(db);result={}
    for r in revisions:
        pair=(r['event_id'],r['grade']);key=(root,r['epoch'],r['names_version'],*pair,r['version'])
        if not share:result[pair]=rows(db,*pair);continue
        with _lock:
            cached=_cache.get(key)
            if cached is not None and cached['guard']is guard:
                _cache.move_to_end(key);result[pair]=cached['rows'];continue
            board=rows(db,*pair)
            # Small, immutable, finite columns only. No DB/cursor/request object
            # is retained, apart from the storage identity guard used by the
            # existing structural registry to prevent object-id reuse.
            # Conservative Python-object/Unicode allowance, not payload bytes
            # mislabeled as total retained memory. Unknown storage guards are
            # existing per-DO handles, never request or cursor references.
            size=1024+4*len(str(key).encode('utf-8'))+sum(1024+4*sum(len(str(k).encode('utf-8'))+len(str(v).encode('utf-8'))for k,v in row.items())for row in board)
            if size<=MAX_BYTES:
                if cached is not None:_bytes-=_cache.pop(key)['bytes']
                _cache[key]={'rows':board,'bytes':size,'guard':guard};_bytes+=size
                while len(_cache)>MAX_ENTRIES or _bytes>MAX_BYTES:
                    _,old=_cache.popitem(last=False);_bytes-=old['bytes']
            result[pair]=board
    return result
