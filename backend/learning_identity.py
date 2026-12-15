"""Fresh allocation across all retained attempts, independent of wallet ownership.

Published fixed papers and explicit retakes are intentionally repeatable. Aliases
reviewed by staff connect paraphrases; the fallback never guesses mathematical
equivalence from an unordered bag of numbers.
"""
import hashlib, json, re, unicodedata


def exists(db, table):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone())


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


def native_keys(db,versions):
    if not exists(db,'cdnc_question_versions_v1'):return {}
    result={};ids=list(set(versions))
    for start in range(0,len(ids),500):
        chunk=ids[start:start+500]
        # Source families group teaching methods, including distinct active
        # branches. Only the stable source question ID is a repeat identity.
        for vid,source_id in db.execute('SELECT version_id,source_question_id FROM cdnc_question_versions_v1 WHERE version_id IN ('+','.join('?'for _ in chunk)+')',chunk):
            if source_id:result[vid]={'cdnc-source:'+source_id}
    return result


def keys_many(db,versions):
    result={};ids=list(set(versions));tagged=exists(db,'learning_question_tags')
    native=native_keys(db,ids)
    for start in range(0,len(ids),500):
        chunk=ids[start:start+500];args=','.join('?' for _ in chunk)
        tags=dict(db.execute('SELECT source_key,canonical_key FROM learning_question_tags WHERE source_key IN ('+args+')',tuple('version:'+str(vid) for vid in chunk))) if tagged else {}
        for vid,qid,prompt,raw_rule in db.execute('SELECT id,question_id,prompt_json,grading_rule_json FROM question_versions WHERE id IN ('+args+')',chunk):
            identity={'question:'+str(qid),'prompt:'+digest(normalized_prompt(prompt))};rule=json.loads(raw_rule)
            if 'version:'+str(vid) in tags:identity.add('canonical:'+tags['version:'+str(vid)])
            if rule.get('mathIdentity'):identity.add('core:'+digest(rule['mathIdentity']))
            identity.update(native.get(vid,()))
            result[vid]=frozenset(identity)
    return result


def fresh_versions(db, student_id, versions, distinct=True, identity_index=None):
    versions=list(versions)
    seen = set()
    historical = list(db.execute('SELECT DISTINCT i.question_version_id FROM exam_attempts a JOIN exam_items i ON i.exam_id=a.exam_id WHERE a.student_id=?', (student_id,)))
    if exists(db,'cdnc_question_versions_v1')and exists(db,'school_exam_attempts'):
        for (snapshot,)in db.execute('SELECT snapshot FROM school_exam_attempts WHERE student_id=?',(student_id,)):
            for question in json.loads(snapshot).get('questions',[]):
                vid=question.get('sourceVersionId')
                if type(vid)is int and vid>0:historical.append((vid,))
    cache = dict(identity_index or {})
    cache.update(keys_many(db,[vid for vid in list(versions)+[r[0] for r in historical] if vid not in cache]))
    for row in historical:
        seen.update(cache.get(row[0],()))
    # This store may also have allocated scheduled events from the same bank.
    if exists(db, 'learning_event_attempts'):
        for row in db.execute('SELECT DISTINCT e.snapshot_json FROM learning_event_attempts a JOIN learning_events e ON e.id=a.event_id WHERE a.student_id=?', (student_id,)):
            for item in json.loads(row[0]).get('questions', []):
                if item.get('sourceKey', '').startswith('version:'):
                    vid = int(item['sourceKey'].split(':')[1])
                    if vid not in cache:cache[vid]=keys(db,vid)
                    seen.update(cache[vid])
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
