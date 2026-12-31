"""Revision-pinned public selection facts. No learner state or answers are cached.

Build at most 128 source versions per transaction; publish a manifest only after
all its immutable pages exist. A reader never consumes a partial/newer index.
"""
import base64, json, sqlite3, sys, zlib
from collections import OrderedDict
from threading import RLock
from types import MappingProxyType
from . import platform_api as api, cdnc_semantics

PAGE = 128
CACHE_BYTES = 32 * 1024 * 1024
_cache = OrderedDict()
_bytes = 0
_lock = RLock()

def tag(grade, part):return ('export-selection-v1', cdnc_semantics.REVISION, grade, part)

def revision(db):
    return tuple(db.execute('SELECT identity,generation FROM practice_inventory_revision_v1 WHERE id=1').fetchone())

def lookup(db, grade, part):
    from .public_metadata import lookup as read
    return read(db, tag(grade, part))

def store(db, grade, part, value):
    db.execute('INSERT OR REPLACE INTO public_metadata_snapshots_v1 VALUES(?,?,?,?,?)',
               (*revision(db), api.packed(tag(grade, part)), api.packed(value), api.stamp()))

def _root(db):
    from .read_memo import ReadMemo
    from .transaction_memo import TransactionMemo
    while isinstance(db, (ReadMemo, TransactionMemo)):db=db.db
    return db

class RangeReader:
    def __init__(self, db, lo, hi):self.db, self.lo, self.hi = _root(db), lo, hi
    def __getattr__(self, key):return getattr(self.db, key)
    def execute(self, sql, args=()):
        if 'FROM cdnc_question_versions_v1 c JOIN question_versions v' in sql:
            sql += ' AND c.version_id>? AND c.version_id<=?'
            args=tuple(args)+(self.lo,self.hi)
            # Source range first: do not restart a grade scan for every page.
            sql=sql.replace('FROM cdnc_question_versions_v1 c JOIN','FROM cdnc_question_versions_v1 c NOT INDEXED JOIN').replace(' JOIN question_versions v ON',' CROSS JOIN question_versions v ON').replace(' JOIN questions q ON',' CROSS JOIN questions q ON').replace(' JOIN topics ct ON',' CROSS JOIN topics ct ON')
        return self.db.execute(sql,args)

def step(db, grade):
    """Idempotent, source-only bounded builder. Caller owns the write transaction."""
    if type(grade)is not int or grade not in range(1,6):raise ValueError('Invalid index grade')
    done=lookup(db,grade,'manifest')
    if done is not None:return {'complete':True,'grade':grade,'pages':done['pages'],'made':False}
    state=lookup(db,grade,'progress') or {'after':0,'pages':0,'count':0}
    rows=list(db.execute('SELECT c.version_id FROM cdnc_question_versions_v1 c CROSS JOIN question_versions v ON v.id=c.version_id CROSS JOIN questions q ON q.id=v.question_id WHERE q.grade_id=? AND c.version_id>? ORDER BY c.version_id LIMIT ?', (grade,state['after'],PAGE)))
    if not rows:
        store(db,grade,'manifest',state)
        return {'complete':True,'grade':grade,'pages':state['pages'],'made':True}
    hi=rows[-1][0]
    from . import cdnc_bank,learning_identity
    builder=cdnc_bank.candidate_metadata
    # Cloud has a paging wrapper; the bounded page uses the same canonical pin
    # verifier directly, without building another whole-bank candidate cache.
    if builder.__module__=='cdnc_catalogue_cache':
        import cdnc_catalogue_cache
        builder=cdnc_catalogue_cache._original
    values=builder(RangeReader(db,state['after'],hi),grade,all_variants=True)
    ids=[m['versionId']for m in values]
    identities=learning_identity.keys_many(_root(db),ids)
    defaults=set(r[0]for r in db.execute('SELECT c.version_id FROM cdnc_question_versions_v1 c LEFT JOIN cdnc_response_variants_v1 v ON v.version_id=c.version_id LEFT JOIN cdnc_response_defaults_v1 d ON d.core_id=c.source_question_id WHERE c.version_id>? AND c.version_id<=? AND(d.version_id=c.version_id OR(d.version_id IS NULL AND v.version_id IS NULL))',(state['after'],hi)))
    stems={r[0]:r[1]or''for r in db.execute("SELECT c.version_id,coalesce(json_extract(c.raw_json,'$.stem_markdown'),json_extract(p.raw_json,'$.stem_markdown')) FROM cdnc_question_versions_v1 c LEFT JOIN cdnc_response_variants_v1 v ON v.version_id=c.version_id LEFT JOIN cdnc_question_versions_v1 p ON p.version_id=v.core_version_id WHERE c.version_id>? AND c.version_id<=?",(state['after'],hi))}
    compact=[]
    for m in values:
        vid=m['versionId'];sem=cdnc_semantics.native(m['topicKey'],stems.get(vid,''))
        compact.append([vid,m['coreId'],m['topicKey'],m['practiceLevel'],m['questionType'],m.get('thinkingTag'),vid in defaults,sorted(identities[vid]),sem['major'],sorted(sem['features']),sorted(sem['skills']),sem['primarySkill']])
    raw=api.packed(compact).encode()
    store(db,grade,state['pages'],base64.b64encode(zlib.compress(raw,1)).decode('ascii'))
    state={'after':hi,'pages':state['pages']+1,'count':state['count']+len(values)}
    store(db,grade,'progress',state)
    return {'complete':False,'grade':grade,**state,'made':True}

def pending(db, grades=range(1,6)):
    return next((grade for grade in grades if lookup(db,grade,'manifest') is None),None)

def warm(path, *, grades=range(1,6), limit=None, frozen=lambda:False):
    made=0
    while not frozen():
        with api.connect(path,True)as db:
            grade=pending(db,grades)
            if grade is None:return made
            step(db,grade)
        made+=1
        if limit is not None and made>=limit:return made
    return made

def _size(value, seen=None):
    seen=set()if seen is None else seen
    if id(value)in seen:return 0
    seen.add(id(value));n=sys.getsizeof(dict(value))if isinstance(value,MappingProxyType)else sys.getsizeof(value)
    if isinstance(value,(dict,MappingProxyType)):
        n+=sum(_size(k,seen)+_size(v,seen)for k,v in value.items())
    elif isinstance(value,(tuple,list,set,frozenset)):
        n+=sum(_size(v,seen)for v in value)
    return n

def get(db, grade):
    # A cold Native thread must not hydrate the same 25 MiB index concurrently
    # with another reader. Worker execution is synchronous; the same bound holds.
    with _lock:return _get(db,grade)

def _get(db, grade):
    """Immutable committed source facts, isolated by DB/tenant and revision."""
    global _bytes
    from .practice_inventory_cache import _key
    key=_key(db,('export-selection-v1',cdnc_semantics.REVISION,grade),allow_writer=True)
    if key is None:return None
    with _lock:
        if key in _cache:
            _cache.move_to_end(key);return _cache[key][0]
    manifest=lookup(db,grade,'manifest')
    if manifest is None:return None
    # Drop superseded public generations before allocating their replacement.
    # This never changes a revision already held by an in-flight read snapshot.
    for old in list(_cache):
        if old[:-3]==key[:-3]and old[-1]==key[-1]:_bytes-=_cache.pop(old)[1]
    reserve=manifest['count']*2000
    while _cache and _bytes+reserve>CACHE_BYTES:
        _,(_,n)=_cache.popitem(last=False);_bytes-=n
    infos={};identities={};semantic={};defaults=[]
    tags=[api.packed(tag(grade,part))for part in range(manifest['pages'])]
    pages=dict(db.execute('SELECT tag,payload_json FROM public_metadata_snapshots_v1 WHERE source_identity=? AND generation=? AND tag IN(SELECT value FROM json_each(?))',(*revision(db),api.packed(tags))))
    # Transfer compact compressed pages together; no prompt/answer JSON.
    for part in range(manifest['pages']):
        encoded=pages.get(tags[part]);value=json.loads(encoded)if encoded is not None else None
        if not isinstance(value,str):return None
        raw=zlib.decompress(base64.b64decode(value,validate=True))
        for vid,core,topic,level,typ,thinking,default,keys,major,features,skills,primary in json.loads(raw):
            infos[vid]=MappingProxyType({'versionId':vid,'coreId':core,'sourceQuestionId':core,'topicKey':topic,'practiceLevel':level,'questionType':typ,'thinkingTag':thinking})
            identities[vid]=frozenset(keys)
            semantic[core]=MappingProxyType({'topic':topic,'major':major,'features':frozenset(features),'skills':frozenset(skills),'primarySkill':primary})
            if default:defaults.append(vid)
    value=MappingProxyType({'infos':MappingProxyType(infos),'identities':MappingProxyType(identities),'semantic':MappingProxyType(semantic),'defaults':tuple(defaults)})
    size=_size(value)
    # Publication from a writer could expose rolled-back metadata. A writer may
    # reuse an existing committed entry but cannot publish a new one.
    if size<=CACHE_BYTES and getattr(db,'public_inventory_committed',True)and db.execute('PRAGMA query_only').fetchone()[0]:
        with _lock:
            if key in _cache:_bytes-=_cache.pop(key)[1]
            _cache[key]=(value,size);_bytes+=size
            while _bytes>CACHE_BYTES:
                _,(_,n)=_cache.popitem(last=False);_bytes-=n
    return value

def available(db, grade, student_id):
    index=get(db,grade)
    if index is None:return None
    from .learning_identity import fresh_versions
    return fresh_versions(db,student_id,index['defaults'],identity_index=index['identities'])
