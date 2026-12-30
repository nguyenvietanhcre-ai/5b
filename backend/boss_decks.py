"""Immutable shared decks and server-owned progress for new Boss events."""
import hashlib
import json
import secrets
from collections import defaultdict

LIMIT = 30


def balanced(questions, count=LIMIT):
    buckets = defaultdict(list)
    seen = set()
    for q in questions:
        signature = json.dumps([q['text'], sorted(q.get('options', []))], ensure_ascii=False)
        if signature in seen:
            continue
        seen.add(signature)
        buckets[(q.get('topicTitle', ''), q.get('sourceLevel', 0))].append(q)
    rng = secrets.SystemRandom()
    groups = list(buckets.values())
    rng.shuffle(groups)
    for group in groups:
        rng.shuffle(group)
    result = []
    while groups and len(result) < count:
        remaining = []
        for group in groups:
            if len(result) == count:
                break
            result.append(group.pop())
            if group:
                remaining.append(group)
        groups = remaining
    return result


def create(db, event_id, revision, bank):
    for grade in range(1, 6):
        if db.execute('SELECT 1 FROM boss_decks WHERE event_id=? AND grade=?', (event_id, grade)).fetchone():
            continue
        selected = balanced(q for q in bank if q['grade'] == grade)
        if len(selected) < LIMIT:
            continue
        payload = json.dumps(selected, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        db.execute('INSERT INTO boss_decks VALUES(?,?,?,?,?)',
                   (event_id, grade, revision, hashlib.sha256(payload.encode()).hexdigest(), payload))


def load(db, event_id, grade):
    row = db.execute('SELECT payload_json,sha256 FROM boss_decks WHERE event_id=? AND grade=?', (event_id, grade)).fetchone()
    if not row:
        raise ValueError('Chưa có đủ 30 câu cho khối của em trong lượt này.')
    if hashlib.sha256(row['payload_json'].encode()).hexdigest() != row['sha256']:
        raise ValueError('Bộ câu hỏi cần được kiểm tra lại.')
    deck = json.loads(row['payload_json'])
    if len(deck) != LIMIT or len({q['id'] for q in deck}) != LIMIT:
        raise ValueError('Bộ câu hỏi chưa hợp lệ.')
    return deck


def issue(db, event_id, student_id, now, *, loader=load):
    """Advance missed deadlines from persisted boundaries, never reset on reload."""
    event = db.execute('SELECT * FROM boss_events WHERE id=?', (event_id,)).fetchone()
    if not event or event['status'] != 'open' or not event['opens_at'] <= now < event['closes_at']:
        return None
    member = db.execute('SELECT * FROM boss_members WHERE event_id=? AND student_id=?', (event_id, student_id)).fetchone()
    if member is None:
        raise ValueError('Student has not joined')
    if member['current_payload'] and now < member['current_issued'] + 60:
        return json.loads(member['current_payload'])
    deck = loader(db, event_id, member['grade'])
    index = member['resolved']
    start = now
    if member['current_payload']:
        start = member['current_issued'] + 60
        while index < LIMIT and start <= now:
            db.execute('INSERT OR IGNORE INTO boss_timeouts VALUES(?,?,?,?,?)',
                       (event_id, student_id, index + 1, deck[index]['id'], start))
            index += 1
            db.execute('UPDATE boss_members SET resolved=resolved+1,timed_out=timed_out+1,answer_seconds=answer_seconds+60 WHERE event_id=? AND student_id=?',
                       (event_id, student_id))
            start += 63
        start -= 60  # The next question starts three seconds after expiration.
        db.execute('UPDATE boss_members SET current_id=NULL,current_payload=NULL,current_issued=NULL WHERE event_id=? AND student_id=?', (event_id, student_id))
    if index >= LIMIT:
        return None
    question = deck[index]
    db.execute('INSERT OR IGNORE INTO boss_issued VALUES(?,?,?)', (event_id, student_id, question['id']))
    db.execute('UPDATE boss_members SET current_id=?,current_payload=?,current_issued=?,issued=MAX(issued,?) WHERE event_id=? AND student_id=?',
               (question['id'], json.dumps(question, ensure_ascii=False), start, index + 1, event_id, student_id))
    return question
