"""Keep SGK projection construction below the DO's 128 MiB memory budget.

The joined version-pin fields are verified in small pages, then discarded.
They repeat question text/solutions and are not source-row fields or a public
contract. No permission, wallet, assessment, or business row is cached here.
"""
import json

PAGE_SIZE=70
TAG='sgk-rows-compact-v1'

def cache_tag(value):
    if isinstance(value,str)and value.startswith('["sgk-rows",'):
        parsed=json.loads(value)
        if len(parsed)==2 and type(parsed[1])is int and parsed[1]in range(1,6):return json.dumps([TAG,parsed[1]],separators=(',',':'))
    return value

def cache_parameters(statement,parameters):
    if 'public_metadata_snapshots_v1'not in statement:return parameters
    return tuple(cache_tag(value)for value in parameters)

def compact_rows(db,grade,level=None,topic='',*,lesson=None):
    from backend import sgk_free_bank as bank
    from backend.question_access import PIN_KEYS
    from backend.question_feedback import exclusions
    if not bank.active(db):return []
    sql="SELECT s.* FROM sgk_free_questions s JOIN sgk_free_batches b ON b.revision=s.batch_revision JOIN question_versions v ON v.id=s.version_id WHERE s.grade=? AND s.status='ready' AND b.active=1 AND v.status='published'"
    if bank.editorial(db):sql="SELECT s.* FROM sgk_editorial_versions s JOIN sgk_editorial_batches b ON b.revision=s.edition JOIN question_versions v ON v.id=s.version_id WHERE s.grade=? AND s.status='ready' AND b.active=1 AND v.status='published' AND s.revision=(SELECT max(n.revision) FROM sgk_editorial_versions n WHERE n.content_key=s.content_key)"
    args=[grade];blocked,cores=exclusions(db)
    if blocked:sql+=' AND v.id NOT IN('+','.join('?'for _ in blocked)+')';args.extend(sorted(blocked))
    if cores:sql+=' AND v.question_id NOT IN('+','.join('?'for _ in cores)+')';args.extend(sorted(cores))
    if level is not None:sql+=' AND s.source_level=?';args.append(level)
    if topic:sql+=' AND s.topic_key=?';args.append(topic)
    if lesson is not None:sql+=" AND EXISTS(SELECT 1 FROM json_each(s.metadata_json,'$.lessonKeys')l WHERE l.value=?)";args.append(lesson)
    columns=','.join(('q.'if k in('grade_id','topic_id')else'v.')+k+' AS pin_'+k for k in PIN_KEYS)
    sql=sql.replace('SELECT s.*','SELECT s.*,'+columns,1).replace(' WHERE s.grade=?',' JOIN questions q ON q.id=v.question_id WHERE s.grade=?',1)
    # Each page is read once in the same transaction. Keeping all of them in
    # the request SELECT memo would retain the very duplicate fields removed
    # below and defeat the memory bound.
    from backend.read_memo import ReadMemo
    from backend.transaction_memo import TransactionMemo
    reader=db
    while isinstance(reader,(ReadMemo,TransactionMemo)):reader=reader.db
    pin_columns={'pin_'+k for k in PIN_KEYS};result=[];last=None
    while True:
        page=list(reader.execute(sql+(' AND s.content_key>?'if last is not None else'')+' ORDER BY s.content_key LIMIT '+str(PAGE_SIZE),args+([last]if last is not None else[])))
        if not page:break
        for row in page:
            if json.loads(row['metadata_json'])['stem'].strip()and bank.content_pin({k:row['pin_'+k]for k in PIN_KEYS},row['metadata_json'],row['image_sha'])==row['pin_sha256']:
                result.append({k:row[k]for k in row.keys()if k not in pin_columns})
        last=page[-1]['content_key']
    return result

def install():
    import cdnc_catalogue_cache
    cdnc_catalogue_cache.install()
    from backend import sgk_free_bank
    sgk_free_bank._rows=compact_rows
    from backend import public_metadata
    global _WARM_ORIGINAL,_LOOKUP_ORIGINAL
    if public_metadata.lookup is not lookup:
        _LOOKUP_ORIGINAL=public_metadata.lookup
        public_metadata.lookup=lookup
    if public_metadata.warm is not coalesced_warm:
        _WARM_ORIGINAL=safe_warm
        public_metadata.warm=coalesced_warm

_WARM_ORIGINAL=None
_LOOKUP_ORIGINAL=None

def lookup(db,tag):
    from cdnc_catalogue_cache import expand_payload
    return expand_payload(_LOOKUP_ORIGINAL(db,tag))

def safe_warm(path,*,grades=range(1,6),limit=None,frozen=lambda:False):
    """Same logical projections; stream the large school bank into compression."""
    from backend import platform_api as api
    from backend.read_memo import ReadMemo
    from backend.cdnc_school import SOURCE_TAG
    from backend.practice_options import SCHOOL_TAG
    from cdnc_catalogue_cache import public_payload
    from cdnc_paid_finish import projections,revision
    grades=tuple(grades)
    if any(type(g)is not int or g not in range(1,6)for g in grades):raise ValueError('Invalid preparation grade')
    if limit is not None and(type(limit)is not int or limit<1):raise ValueError('Positive preparation limit required')
    with api.connect(path)as db:
        db.execute('PRAGMA query_only=ON');db.execute('BEGIN');rev=revision(db);items=projections(ReadMemo(db))
    made=0
    for tag,builder in items:
        # Global school/source projections are prepared whenever grade5 is.
        grade=None if tag==SCHOOL_TAG else tag if type(tag)is int else tag[1]if isinstance(tag,tuple)and tag[0]in('sgk-rows','lessons','store-stock','legacy-stock','allocation-index','practice-display')else 5
        if grade is not None and grade not in grades:continue
        key=api.packed(tag)
        with api.connect(path)as db:
            db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
            if revision(db)!=rev:return made
            if db.execute("SELECT 1 FROM public_metadata_snapshots_v1 WHERE source_identity=? AND generation=? AND tag=? AND trim(payload_json,char(9)||char(10)||char(13)||' ')<>'null'",(*rev,key)).fetchone():continue
            values=builder(ReadMemo(db));payload=public_payload(values)if tag==SOURCE_TAG else api.packed(values)
        with api.connect(path,True)as db:
            if frozen()or revision(db)!=rev:return made
            db.execute('INSERT OR REPLACE INTO public_metadata_snapshots_v1 VALUES(?,?,?,?,?)',(*rev,key,payload,api.stamp()));made+=1
            db.execute("DELETE FROM public_metadata_snapshots_v1 WHERE (source_identity<>? OR generation<?)AND source_identity NOT LIKE 'school-pool:%'",(rev[0],rev[1]-2))
        if limit is not None and made>=limit:return made
    return made
def coalesced_warm(path,*args,**kwargs):
    import cdnc_public_intake as sync
    # Acknowledge this scheduler wake only. Source triggers will wake it again
    # on a new version; the import ledger retains the metadata hold at finish.
    # Do not poll/rebuild every ten seconds while quota/operator-paused.
    if sync.metadata_deferred(path):return 0
    from backend.export_selection_index import warm as selection_warm
    if selection_warm(path,grades=kwargs.get('grades',range(1,6)),limit=1,frozen=kwargs.get('frozen',lambda:False)):return 1
    from backend.school_paper_pool import warm as pool_warm
    if 5 in kwargs.get('grades',range(1,6))and pool_warm(path,limit=1,frozen=kwargs.get('frozen',lambda:False)):return 1
    return _WARM_ORIGINAL(path,*args,**kwargs)
