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
    return result


def fresh_versions(db, student_id, versions, distinct=True):
    seen = set()
    historical = db.execute('SELECT DISTINCT i.question_version_id FROM exam_attempts a JOIN exam_items i ON i.exam_id=a.exam_id WHERE a.student_id=?', (student_id,))
    cache = {}
    for row in historical:
        cache[row[0]] = keys(db, row[0]); seen.update(cache[row[0]])
    # This store may also have allocated scheduled events from the same bank.
    if exists(db, 'learning_event_attempts'):
        for row in db.execute('SELECT DISTINCT e.snapshot_json FROM learning_event_attempts a JOIN learning_events e ON e.id=a.event_id WHERE a.student_id=?', (student_id,)):
            for item in json.loads(row[0]).get('questions', []):
                if item.get('sourceKey', '').startswith('version:'):
                    vid = int(item['sourceKey'].split(':')[1]); seen.update(cache.setdefault(vid, keys(db, vid)))
    retained = []
    for vid in versions:
        identity = cache.setdefault(vid, keys(db, vid))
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
