"""Revision-bound public projections, prepared off the request/wallet writer."""
import json,threading,logging,sqlite3
from . import platform_api as api

def lookup(db,tag):
    try:
        source=db.execute('SELECT identity,generation FROM practice_inventory_revision_v1 WHERE id=1').fetchone()
        if not source:return None
        row=db.execute('SELECT payload_json FROM public_metadata_snapshots_v1 WHERE source_identity=? AND generation=? AND tag=?',(*source,api.packed(tag))).fetchone()
        return json.loads(row[0]) if row else None
    except sqlite3.OperationalError:return None

def allocation_index(db,grade):
    from .practice_exports import pool
    from .learning_identity import keys_many
    selected={kind:pool(db,grade,kind) for kind in ('question_advanced','question_thinking')}
    ids=set().union(*map(set,selected.values()))
    metadata={r[0]:(r[1],r[2]) for r in db.execute('SELECT m.version_id,m.practice_level,t.client_key FROM member_bank_levels_v1 m JOIN question_versions v ON v.id=m.version_id JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id WHERE q.grade_id=?',(grade,))}
    return {'selected':selected,'identities':{str(k):sorted(v)for k,v in keys_many(db,ids).items()},'metadata':metadata}

def stock(db,grade):
    from .practice_exports import pool
    from .school_catalogue import load,source_completeness
    from .practice_schools import find
    result={k:len(pool(db,grade,k)) for k in ('question_advanced','question_thinking','exam_general')}
    result['exam_school']=sum(1 for paper in load(db)if find(paper['school'])and source_completeness(paper)['exportableSource'])if grade==5 else 0
    return result

def legacy_stock(db,grade):
    """Public source facts only; ownership and live membership stay on reads.

    The synthetic principal has no account/history. projected_tier is internal
    to this builder and is never accepted by an HTTP endpoint or a purchase.
    Keep the exact existing selector, including latest revision per question.
    """
    from .question_access import allowed
    session={'student_id':-1,'account_id':-1}
    native={r[0]for r in db.execute('SELECT version_id FROM cdnc_question_versions_v1')}
    records=[]
    candidates=list(db.execute("SELECT v.id,q.id,v.revision,v.difficulty FROM questions q JOIN question_versions v ON v.question_id=q.id JOIN topics t ON t.id=q.topic_id WHERE q.grade_id=? AND v.status='published' AND v.difficulty IN(1,2,3,4) AND v.curriculum_week<=35 AND t.client_key IS NOT NULL ORDER BY q.id,v.revision",(grade,)))
    from .question_source_batch import SourceBatch
    source=SourceBatch(db,[r[0]for r in candidates])if db.in_transaction else db
    for vid,qid,revision,level in candidates:
        roles=[role for role in ('Free','VIP','VIP+')if allowed(source,vid,session=session,purpose='practice',projected_tier=role)]
        if roles:records.append([vid,qid,revision,level,roles,vid in native and 'VIP+' in roles])
    return records

def warm(path,*,grades=range(1,6),limit=None,frozen=lambda:False):
    from .practice_exports import inventory
    from .read_memo import ReadMemo
    made=0
    if limit is not None and (type(limit)is not int or limit<1):raise ValueError('Positive preparation limit required')
    grades=tuple(grades)
    if any(type(grade)is not int or grade not in range(1,6)for grade in grades):raise ValueError('Invalid preparation grade')
    for grade in grades:
        from .content_retirement import retired
        from .sgk_free_bank import _rows as sgk_rows
        from .practice_options import SCHOOL_TAG,_schools,display,display_tag
        from .cdnc_school import SOURCE_TAG,public_candidates
        with api.connect(path)as db:
            db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
            revision=tuple(db.execute('SELECT identity,generation FROM practice_inventory_revision_v1 WHERE id=1').fetchone())
            lesson_tag=('lessons',grade,api.academic()[1],retired(db,grade))
            projections=((('sgk-rows',grade),lambda d:[dict(r)for r in sgk_rows(d,grade)]),(lesson_tag,lambda d:api.published_lessons(d,grade)),(('store-stock',grade),lambda d:stock(d,grade)),(('legacy-stock',grade),lambda d:legacy_stock(d,grade)),(('allocation-index',grade),lambda d:allocation_index(d,grade)),(grade,lambda d:inventory(d,grade)),(SCHOOL_TAG,_schools),(display_tag(grade),lambda d:display(d,grade)))
            if grade==5:projections+=((SOURCE_TAG,public_candidates),)
            physical=getattr(db,'public_metadata_tag',None)
            keys={(physical(api.packed(tag))if callable(physical)else api.packed(tag)):api.packed(tag)for tag,_ in projections}
            placeholders=','.join('?'for _ in keys)
            # A warm job needs presence, not decoded banks/lessons/images. A
            # JSON null still represents an unprepared projection as before.
            known={keys[r[0]]for r in db.execute("SELECT tag FROM public_metadata_snapshots_v1 WHERE source_identity=?AND generation=?AND tag IN("+placeholders+")AND trim(payload_json,char(9)||char(10)||char(13)||' ')<>'null'",(*revision,*keys))}
        for tag,builder in projections:
            key=api.packed(tag)
            if key in known:continue
            with api.connect(path)as db:
                db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
                current=tuple(db.execute('SELECT identity,generation FROM practice_inventory_revision_v1 WHERE id=1').fetchone())
                if current!=revision:return made
                if db.execute("SELECT 1 FROM public_metadata_snapshots_v1 WHERE source_identity=?AND generation=?AND tag=?AND trim(payload_json,char(9)||char(10)||char(13)||' ')<>'null'",(*revision,key)).fetchone():
                    known.add(key);continue
                payload=api.packed(builder(ReadMemo(db)))
            with api.connect(path,True)as db:
                if frozen():return made
                current=tuple(db.execute('SELECT identity,generation FROM practice_inventory_revision_v1 WHERE id=1').fetchone())
                if current!=revision:return made
                db.execute('INSERT OR REPLACE INTO public_metadata_snapshots_v1 VALUES(?,?,?,?,?)',(*revision,key,payload,api.stamp()));made+=1;known.add(key)
                db.execute("DELETE FROM public_metadata_snapshots_v1 WHERE (source_identity<>? OR generation<?)AND source_identity NOT LIKE 'school-pool:%'",(revision[0],revision[1]-2))
            if limit is not None and made>=limit:return made
    return made

def start_worker(path,*,frozen=lambda:False):
    from .background_workers import selected, start_metadata
    if selected(path):return start_metadata(path, frozen)
    stop=threading.Event()
    def loop():
        prepared=None
        while not stop.wait(5):
            if frozen():continue
            try:
                with api.connect(path)as db:
                    row=db.execute('SELECT identity,generation FROM practice_inventory_revision_v1 WHERE id=1').fetchone()
                    token=(*row,api.academic()[1])if row else None
                if token is not None and token==prepared:continue
                from .export_selection_index import warm as selection_warm
                selection_warm(path,frozen=frozen)
                warm(path)
                from .school_paper_pool import warm as pool_warm
                if pool_warm(path,limit=1,frozen=frozen):continue
                with api.connect(path)as db:
                    row=db.execute('SELECT identity,generation FROM practice_inventory_revision_v1 WHERE id=1').fetchone()
                    current=(*row,api.academic()[1])if row else None
                prepared=token if current==token else None
            except Exception:logging.exception('Public metadata preparation failed')
    thread=threading.Thread(target=loop,name='public-metadata',daemon=True);thread.start();return thread,stop
