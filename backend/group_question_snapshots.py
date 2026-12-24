"""Pinned room questions are stored once; mutable checkpoints contain no question bodies."""
from .schema_capabilities import schema_probe
import hashlib,json
from collections import OrderedDict
from pathlib import Path
from threading import RLock
from . import platform_api as api
_cache=OrderedDict();_lock=RLock()

def prepare(db,room):
    if not schema_probe(db,'group_question_snapshots_v1').fetchone():return None
    raw=api.packed(room['questions']);room['questionsHash']=hashlib.sha256(raw.encode()).hexdigest();room['questionCount']=len(room['questions'])
    return raw

def seal(db,room,raw):
    db.execute('INSERT INTO group_question_snapshots_v1 VALUES(?,?,?)',(room['id'],room['questionsHash'],raw))

def pack(room):return api.packed({k:v for k,v in room.items() if not(room.get('questionsHash') and k=='questions')})

def hydrate(db,room):
    if 'questions' in room or not room.get('questionsHash'):return room
    row=db.execute('SELECT sha256 FROM group_question_snapshots_v1 WHERE room_id=?',(room['id'],)).fetchone()
    if not row or row[0]!=room['questionsHash']:raise api.APIError('Nguồn câu của phòng cần được kiểm tra.',503)
    cache_key=getattr(db,'room_snapshot_cache_key',None)
    if callable(cache_key):
        identity=cache_key(room['id'],row[0])
    else:
        filename=next((r[2] for r in db.execute('pragma database_list') if r[1]=='main'),'')
        identity=None
        if filename:
            st=Path(filename).stat()
            identity=('native',filename,st.st_dev,st.st_ino,room['id'],row[0])
    with _lock:
        questions=_cache.get(identity) if identity else None
        if questions is None:
            raw=db.execute('SELECT payload_json FROM group_question_snapshots_v1 WHERE room_id=?',(room['id'],)).fetchone()[0]
            if hashlib.sha256(raw.encode()).hexdigest()!=row[0]:raise api.APIError('Nguồn câu của phòng cần được kiểm tra.',503)
            questions=tuple(json.loads(raw))
            if len(questions)!=room['questionCount']:raise api.APIError('Bộ câu của phòng không đầy đủ.',503)
            if identity:
                _cache[identity]=questions
                while len(_cache)>32:_cache.popitem(last=False)
        elif identity:_cache.move_to_end(identity)
    # The engine reads pinned questions; only player/timer fields are mutable.
    room['questions']=questions
    return room
