"""A finite release-pinned signup pool. No runtime sampling or paid fallback."""
import hashlib,json
from functools import lru_cache
from pathlib import Path
from . import platform_api as api
from .schema_capabilities import schema_probe

@lru_cache(maxsize=1)
def manifest():
    value=json.loads(Path(__file__).with_name('signup-trial-pool.json').read_text(encoding='utf-8-sig'))
    if value.get('version')!=2 or not isinstance(value.get('sets'),list):raise ValueError('Invalid signup source manifest')
    return value

_revision_object=None
_revision_value=None
def revision():
    global _revision_object,_revision_value
    value=manifest()
    if value is not _revision_object:
        encoded=hashlib.sha256(api.packed(value).encode()).hexdigest()
        _revision_value=encoded;_revision_object=value
    return _revision_value

def is_fixed(row):return bool(row and row['policy_version'].split(':')[0]=='family-signup-vip-plus-20261224-v2')

def _versions(spec):return [q['versionId']for q in spec['questions']]

def valid_set(db,spec,*,installed=True):
    from .question_access import versions,digest
    from .cdnc_bank import info
    vids=_versions(spec)
    if not vids or len(vids)!=len(set(vids)):return False
    records=versions(db,vids)
    if len(records)!=len(vids):return False
    school=spec.get('school','')
    if school:
        from .practice_schools import require
        school=require(school)[2]
    pins={r[0]:r[1]for r in db.execute('SELECT version_id,content_sha256 FROM signup_trial_bank_v1 WHERE approved=1 AND kind=?AND school_slug=?AND version_id IN(SELECT value FROM json_each(?))',(spec['kind'],school,api.packed(vids)))}if installed else {}
    from .question_feedback import exclusions
    withdrawn,cores=exclusions(db)
    if schema_probe(db,'cdnc_response_variants_v1').fetchone():
        parents=db.execute('SELECT r.core_version_id,v.question_id,v.status FROM cdnc_response_variants_v1 r JOIN question_versions v ON v.id=r.core_version_id WHERE r.version_id IN(SELECT value FROM json_each(?))',(api.packed(vids),))
        if any(vid in withdrawn or qid in cores or status!='published'for vid,qid,status in parents):return False
    for q in spec['questions']:
        row=records[q['versionId']]
        if row['status']!='published' or row['grade_id']!=spec['grade'] or digest(row)!=q['pin']:return False
        if q['versionId']in withdrawn or row['question_id']in cores:return False
        if installed and pins.get(q['versionId'])!=q['pin']:return False
        native=info(db,q['versionId'])
        if not native or not native.get('eligible')or not native.get('validPin')or native['sourceQuestionId']!=q['sourceId']:return False
    return True

def install(db):
    """Startup may add the approved mapping, never grant or edit a learner wallet."""
    if not schema_probe(db,'signup_trial_bank_v1').fetchone():return 0
    sets=manifest()['sets']
    # A different/empty store must not silently bind these IDs to other content.
    if not sets or not all(valid_set(db,s,installed=False)for s in sets):return 0
    from .practice_schools import require
    count=0
    for spec in sets:
        school=require(spec['school'])[2]if spec.get('school')else''
        for q in spec['questions']:
            old=db.execute('SELECT content_sha256,approved FROM signup_trial_bank_v1 WHERE version_id=?AND kind=?AND school_slug=?',(q['versionId'],spec['kind'],school)).fetchone()
            if old:
                if old[0]!=q['pin']:raise ValueError('Existing signup source pin differs; manual review required')
                continue
            db.execute('INSERT INTO signup_trial_bank_v1(version_id,grade,kind,school_slug,content_sha256,approved)VALUES(?,?,?,?,?,1)',(q['versionId'],spec['grade'],spec['kind'],school,q['pin']));count+=1
    if schema_probe(db,'signup_trial_pool_state_v2').fetchone():
        old=db.execute('SELECT revision FROM signup_trial_pool_state_v2 WHERE id=1').fetchone()
        if not old or old[0]!=revision():
            db.execute('INSERT INTO signup_trial_pool_state_v2 VALUES(1,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision',(revision(),))
            db.execute('UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1')
            source=db.execute('SELECT identity,generation FROM practice_inventory_revision_v1 WHERE id=1').fetchone()
            db.execute('INSERT OR REPLACE INTO public_metadata_snapshots_v1 VALUES(?,?,?,?,?)',(*source,api.packed(('signup-reserved-versions',revision())),api.packed(blocked_versions(db)),api.stamp()))
    return count

def reserved_identities(db):
    from .practice_inventory_cache import get
    def build():
        from .learning_identity import keys_many
        questions=[q for s in manifest()['sets']for q in s['questions']]
        # Portable identity keys still reserve a withdrawn/changed source. Raw
        # database primary keys alone must not reserve unrelated fixture rows.
        result={key for q in questions for key in q.get('identities',[])if not key.startswith('question:')}
        if schema_probe(db,'cdnc_question_versions_v1').fetchone():
            sources=list({q['sourceId']for q in questions})
            vids=[r[0]for r in db.execute('SELECT version_id FROM cdnc_question_versions_v1 WHERE source_question_id IN(SELECT value FROM json_each(?))',(api.packed(sources),))]
            for keys in keys_many(db,vids).values():result.update(keys)
        return sorted(result)
    return frozenset(get(db,('signup-reserved-identities',revision()),build))

def exclude_reserved(db,vids,*,identities=None):
    vids=list(vids)
    if not vids:return []
    if identities is None:
        from .export_selection_index import get
        row=db.execute('SELECT q.grade_id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE v.id=?',(vids[0],)).fetchone()
        index=get(db,row[0])if row else None
        if index is not None:
            identities=dict(index['identities'])
            missing=[v for v in vids if v not in identities]
            if missing:
                from .learning_identity import keys_many
                identities.update(keys_many(db,missing))
    if identities is not None:
        blocked=reserved_identities(db)
        return [vid for vid in vids if not identities.get(vid,frozenset())&blocked]
    from .practice_inventory_cache import get
    blocked=frozenset(get(db,('signup-reserved-versions',revision()),lambda:blocked_versions(db)))
    return [vid for vid in vids if vid not in blocked]

def blocked_versions(db):
    from .learning_identity import keys_many
    blocked=reserved_identities(db)
    vids=[r[0]for r in db.execute("SELECT id FROM question_versions WHERE status='published'")]
    return sorted(vid for vid,keys in keys_many(db,vids).items()if keys&blocked)

def pool(db,grade,kind,*,topic='',level=None):
    from .practice_topics import matches
    specs=[s for s in manifest()['sets']if s['grade']==grade and s['kind']==kind and not s.get('school')]
    if kind in ('question_advanced','question_thinking')and topic.startswith('group:'):specs=[s for s in specs if s.get('topic')==topic]
    result=[]
    for spec in specs:
        if valid_set(db,spec):result.extend(_versions(spec))
    if topic or level:
        rows={r[0]:(r[1],r[2])for r in db.execute('SELECT m.version_id,t.client_key,m.practice_level FROM member_bank_levels_v1 m JOIN question_versions v ON v.id=m.version_id JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id WHERE m.version_id IN(SELECT value FROM json_each(?))AND m.approved=1',(api.packed(result),))}
        result=[v for v in result if v in rows and(not topic or matches(grade,topic,rows[v][0]))and(not level or rows[v][1]==level)]
    return list(dict.fromkeys(result))

def school_selection(db,school):
    from .cdnc_school import configuration,resolve_school
    code=resolve_school(school)
    spec=next((s for s in manifest()['sets']if s.get('school')==code and s['kind']=='exam_school'),None)
    if not spec or spec.get('blueprintHash')!=configuration()[2]or not valid_set(db,spec):raise api.APIError('Bộ dùng thử của trường này chưa đủ nguồn phù hợp. Chưa trừ lượt.',409)
    return _versions(spec)

def inventory(db,sid,grade):
    from .sgk_free_bank import catalogue
    from .practice_topics import groups,group_key
    from .learning_identity import fresh_versions
    from .practice_schools import SCHOOLS,project
    value={'sgk':catalogue(db,grade),'advancedTopics':[],'levelCounts':{},'sourceCounts':{'exam_general':len(pool(db,grade,'exam_general'))},'schools':[]}
    topics=set()
    for level,kind in (('+1','question_advanced'),('+2','question_advanced'),('+3','question_thinking'),('+3+','question_thinking')):
        vids=fresh_versions(db,sid,pool(db,grade,kind,level=level),allow_signup_trial=True)
        grouped={}
        for vid,topic in db.execute('SELECT v.id,t.client_key FROM question_versions v JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id WHERE v.id IN(SELECT value FROM json_each(?))',(api.packed(vids),)):
            key=group_key(grade,topic);grouped[key]=grouped.get(key,0)+1;topics.add(key)
        value['levelCounts'][level]={'count':len(vids),'topics':grouped}
    value['advancedTopics']=[{'id':'group:'+g['code'],'title':g['title']}for g in groups(grade)if 'group:'+g['code']in topics]
    if grade==5:
        for code,_,slug,name in SCHOOLS:
            try:ready=bool(school_selection(db,code))
            except api.APIError:ready=False
            value['schools'].append({'id':slug,'name':name,'simulationAvailable':ready,'bankReady':ready,'years':[],'availability':{}})
    value['schools']=project(value['schools'],bank=True)
    return value
