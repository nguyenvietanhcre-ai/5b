"""Fresh allocation across all retained attempts, independent of wallet ownership.

Published fixed papers and explicit retakes are intentionally repeatable. Aliases
reviewed by staff connect paraphrases; the fallback never guesses mathematical
equivalence from an unordered bag of numbers.
"""
from .schema_capabilities import schema_probe
import hashlib, json, re, unicodedata


def exists(db, table):
    return bool(schema_probe(db,table,'table').fetchone())


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def normalized_prompt(raw):
    blocks = json.loads(raw) if isinstance(raw, str) else raw
    value = json.dumps(blocks, ensure_ascii=False, sort_keys=True)
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', value)).strip().casefold()


def keys(db, version_id):
    row = db.execute('SELECT question_id,prompt_json,grading_rule_json FROM question_versions WHERE id=?', (version_id,)).fetchone()
    if not row:
        return set()
    result = {'question:' + str(row['question_id']), 'prompt:' + digest(normalized_prompt(row['prompt_json']))}
    if exists(db, 'learning_question_tags'):
        tag = db.execute('SELECT canonical_key FROM learning_question_tags WHERE source_key=?', ('version:' + str(version_id),)).fetchone()
        if tag:
            result.add('canonical:' + tag[0])
    rule = json.loads(row['grading_rule_json'])
    if rule.get('mathIdentity'):
        result.add('core:' + digest(rule['mathIdentity']))
    result.update(native_keys(db,[version_id]).get(version_id,()))
    return result


# One JSON binding keeps the Cloud parameter limit independent of page size.
# Small joined pages also bound JS/Python conversion memory on the Worker.
IDENTITY_PAGE=128

def native_keys(db,versions):
    if not exists(db,'cdnc_question_versions_v1'):return {}
    result={};ids=list(set(versions))
    for start in range(0,len(ids),IDENTITY_PAGE):
        for vid,source_id in db.execute('SELECT version_id,source_question_id FROM cdnc_question_versions_v1 WHERE version_id IN(SELECT value FROM json_each(?))',(json.dumps(ids[start:start+IDENTITY_PAGE]),)):
            if source_id:result[vid]={'cdnc-source:'+source_id}
    return result


def keys_many(db,versions):
    result={};ids=list(set(versions))
    if not ids:return result
    tagged=exists(db,'learning_question_tags');native=exists(db,'cdnc_question_versions_v1')
    sql='SELECT v.id,v.question_id,v.prompt_json,v.grading_rule_json,'+('t.canonical_key'if tagged else'NULL')+','+('c.source_question_id'if native else'NULL')+' FROM question_versions v'
    if tagged:sql+=" LEFT JOIN learning_question_tags t ON t.source_key='version:'||CAST(v.id AS TEXT)"
    if native:sql+=' LEFT JOIN cdnc_question_versions_v1 c ON c.version_id=v.id'
    sql+=' WHERE v.id IN(SELECT value FROM json_each(?))'
    for start in range(0,len(ids),IDENTITY_PAGE):
        for vid,qid,prompt,raw_rule,canonical,source_id in db.execute(sql,(json.dumps(ids[start:start+IDENTITY_PAGE]),)):
            identity={'question:'+str(qid),'prompt:'+digest(normalized_prompt(prompt))};rule=json.loads(raw_rule)
            if canonical is not None:identity.add('canonical:'+canonical)
            if rule.get('mathIdentity'):identity.add('core:'+digest(rule['mathIdentity']))
            if source_id:identity.add('cdnc-source:'+source_id)
            result[vid]=frozenset(identity)
    return result


def fresh_versions(db, student_id, versions, distinct=True, identity_index=None, *, allow_signup_trial=False):
    versions=list(versions)
    seen = set()
    historical = list(db.execute('SELECT DISTINCT i.question_version_id FROM exam_attempts a JOIN exam_items i ON i.exam_id=a.exam_id WHERE a.student_id=?', (student_id,)))
    if exists(db,'cdnc_question_versions_v1')and exists(db,'school_exam_attempts'):
        historical.extend(db.execute("SELECT DISTINCT json_extract(q.value,'$.sourceVersionId')FROM school_exam_attempts a JOIN json_each(a.snapshot,'$.questions')q WHERE a.student_id=?AND json_type(q.value,'$.sourceVersionId')='integer'AND json_extract(q.value,'$.sourceVersionId')>0",(student_id,)))
    # This store may also have allocated scheduled events from the same bank.
    if exists(db, 'learning_event_attempts'):
        for row in db.execute("SELECT DISTINCT json_extract(q.value,'$.sourceKey')FROM learning_event_attempts a JOIN learning_events e ON e.id=a.event_id JOIN json_each(e.snapshot_json,'$.questions')q WHERE a.student_id=?AND json_extract(q.value,'$.sourceKey')GLOB'version:*'",(student_id,)):
            historical.append((int(row[0].split(':')[1]),))
    if identity_index is None and versions and exists(db,'practice_inventory_revision_v1'):
        # Persisted public identities avoid parsing every candidate's prompt and
        # grading JSON on an allocation. Historical IDs outside this grade or
        # revision still use the exact canonical verifier below.
        from .export_selection_index import get
        row=db.execute('SELECT q.grade_id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE v.id=?',(versions[0],)).fetchone()if versions else None
        index=get(db,row[0])if row and row[0]in range(1,6)else None
        identity_index=index['identities']if index is not None else None
    cache=dict(identity_index or{})
    cache.update(keys_many(db,[vid for vid in list(versions)+[r[0]for r in historical]if vid not in cache]))
    for row in historical:seen.update(cache.get(row[0],()))
    if not allow_signup_trial:
        from .signup_trial_pool import reserved_identities
        seen.update(reserved_identities(db))
    retained = []
    for vid in versions:
        identity = cache.get(vid,())
        if identity and not identity & seen:
            retained.append(vid)
            # Do not choose duplicate versions/aliases inside one new form.
            if distinct:
                seen.update(identity)
    return retained


def require_fresh(db, student_id, versions):
    from .platform_api import APIError
    if len(fresh_versions(db, student_id, versions)) != len(versions):
        raise APIError('Bộ câu đã được cấp trước đó hoặc vừa cấp ở thiết bị khác. Chọn câu mới; lượt được giữ nguyên. Có thể mở lịch sử để ôn lại.', 409)
