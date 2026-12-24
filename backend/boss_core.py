"""Boss event operations. Callers must hold the SQLite writer transaction."""
import hashlib
import json
import os
import secrets
from datetime import datetime, timedelta, timezone

VN = timezone(timedelta(hours=7))
BOSSES = ('Ốc Sên Sương Mù', 'Cua Kẹp Rối Số', 'Cú Mèo Lộn Xộn',
          'Nấm Nhảy Nhót', 'Rồng Mây Con', 'Thủ Lĩnh Dây Leo', 'Rùa Đảo Sao')
MAX_QUESTIONS = 30

SCHEMA = '''
CREATE TABLE IF NOT EXISTS boss_events (
 id TEXT PRIMARY KEY, boss TEXT NOT NULL, day TEXT NOT NULL, slot TEXT NOT NULL,
 opens_at INTEGER NOT NULL, closes_at INTEGER NOT NULL, max_hp INTEGER NOT NULL,
 hp INTEGER NOT NULL, status TEXT NOT NULL, final_student INTEGER, settled INTEGER NOT NULL DEFAULT 0,
 UNIQUE(day,slot), CHECK(hp>=0 AND hp<=max_hp));
CREATE TABLE IF NOT EXISTS boss_members (
 event_id TEXT NOT NULL REFERENCES boss_events(id), student_id INTEGER NOT NULL,
 grade INTEGER NOT NULL, submitted INTEGER NOT NULL DEFAULT 0, correct INTEGER NOT NULL DEFAULT 0,
 current_id TEXT, current_payload TEXT, current_issued INTEGER, issued INTEGER NOT NULL DEFAULT 0,
 resolved INTEGER NOT NULL DEFAULT 0, timed_out INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(event_id,student_id));
CREATE TABLE IF NOT EXISTS boss_issued (
 event_id TEXT NOT NULL, student_id INTEGER NOT NULL, question_id TEXT NOT NULL,
 PRIMARY KEY(event_id,student_id,question_id));
CREATE TABLE IF NOT EXISTS boss_answers (
 event_id TEXT NOT NULL, student_id INTEGER NOT NULL, request_id TEXT NOT NULL,
 question_id TEXT NOT NULL, answer_hash TEXT NOT NULL, correct INTEGER NOT NULL, damage INTEGER NOT NULL,
 PRIMARY KEY(event_id,student_id,request_id), UNIQUE(event_id,student_id,question_id));
CREATE TABLE IF NOT EXISTS boss_rewards (
 event_id TEXT NOT NULL, student_id INTEGER NOT NULL, kind TEXT NOT NULL,
 xp INTEGER NOT NULL, PRIMARY KEY(event_id,student_id,kind));
'''


def install(db):
    raise RuntimeError('Apply the versioned database migration instead of installing an ad-hoc schema.')


def slots(day):
    """Approved schedule, Vietnam local time."""
    weekday = day.weekday()
    # Explicit local test mode uses separate event keys, preserving the
    # approved schedule and all historical/shared Boss rows when disabled.
    if os.environ.get('MAM_TOAN_BOSS_TEST_HOURLY') == '1':
        result = []
        for hour in range(24):
            start = datetime(day.year, day.month, day.day, hour, tzinfo=VN)
            label = f'test-h{hour:02d}'
            result.append({'id': f'{day.isoformat()}-{label}', 'day': day.isoformat(),
                           'slot': label, 'boss': BOSSES[weekday], 'super': weekday >= 5,
                           'opens_at': int(start.timestamp()),
                           'closes_at': int((start + timedelta(minutes=30)).timestamp())})
        return result
    windows = [('toi', 19, 30, 20 if weekday < 5 else 30)]
    if weekday >= 5:
        windows.insert(0, ('sang', 9, 0, 30))
    result = []
    for label, hour, minute, duration in windows:
        start = datetime(day.year, day.month, day.day, hour, minute, tzinfo=VN)
        result.append({'id': f'{day.isoformat()}-{label}', 'day': day.isoformat(),
                       'slot': label, 'boss': BOSSES[weekday], 'super': weekday >= 5,
                       'opens_at': int(start.timestamp()), 'closes_at': int((start + timedelta(minutes=duration)).timestamp())})
    return result


def validate_bank(questions, *, qa=False):
    """No implicit promotion of QA data to a reviewed source."""
    if not isinstance(questions, list):
        raise ValueError('Question bank must be a list')
    seen = set()
    for q in questions:
        if not isinstance(q, dict) or q.get('purpose') != 'boss' or type(q.get('grade')) is not int or q.get('grade') not in range(1, 6):
            raise ValueError('Each question needs boss purpose and grade 1–5')
        if not qa and (q.get('reviewStatus') != 'approved' or q.get('tier') != 'free'):
            raise ValueError('Production questions must be reviewed and free')
        if not isinstance(q.get('id'), str) or not q['id'] or q['id'] in seen:
            raise ValueError('Unique question id required')
        if not isinstance(q.get('text'), str) or not q['text'].strip() or not isinstance(q.get('answer'), str) or not q['answer'].strip():
            raise ValueError('Question and answer required')
        if q.get('responseMode') not in ('typed', 'choice'):
            raise ValueError('Unsupported response mode')
        if q['responseMode'] == 'choice':
            options = q.get('options')
            if not isinstance(options, list) or len(options) != 4 or len(set(options)) != 4 or q['answer'] not in options:
                raise ValueError('Four unique complete choices required')
        seen.add(q['id'])
    return tuple(questions)


def ensure_event(db, event, hp, bank_revision):
    if type(hp) is not int or hp < 1:
        raise ValueError('Boss HP must be positive')
    db.execute('INSERT OR IGNORE INTO boss_events(id,boss,day,slot,opens_at,closes_at,max_hp,hp,status,bank_revision,deck_mode) VALUES (?,?,?,?,?,?,?,?,?,?,1)',
               (event['id'], event['boss'], event['day'], event['slot'], event['opens_at'], event['closes_at'], hp, hp, 'open',bank_revision))
    stored = db.execute('SELECT * FROM boss_events WHERE id=?', (event['id'],)).fetchone()
    if stored and all(stored[k]==event[k] for k in ('boss','day','slot','opens_at','closes_at')) and stored['max_hp']==3 and hp==100:
        if stored['status']=='open' and stored['hp']>0:
            db.execute("UPDATE boss_events SET max_hp=100,hp=hp+97 WHERE id=?AND max_hp=3 AND status='open' AND hp>0",(event['id'],))
            stored=db.execute('SELECT *FROM boss_events WHERE id=?',(event['id'],)).fetchone()
        else:return stored
    if not stored or any(stored[k] != event[k] for k in ('boss','day','slot','opens_at','closes_at')) or stored['max_hp'] != hp:
        raise ValueError('Event identity already bound to different settings')
    return stored


def join(db, event_id, student_id, grade, now):
    e = db.execute('SELECT * FROM boss_events WHERE id=?', (event_id,)).fetchone()
    if not e or e['status'] != 'open' or not e['opens_at'] <= now < e['closes_at']:
        raise ValueError('Event not open')
    if type(grade) is not int or grade not in range(1, 6):
        raise ValueError('Invalid grade')
    db.execute('INSERT OR IGNORE INTO boss_members(event_id,student_id,grade) VALUES (?,?,?)', (event_id, student_id, grade))
    member = db.execute('SELECT * FROM boss_members WHERE event_id=? AND student_id=?', (event_id, student_id)).fetchone()
    if member['grade'] != grade:
        raise ValueError('Grade cannot change within an event')


def issue(db, event_id, student_id, bank, now):
    mode=db.execute('SELECT * FROM boss_events WHERE id=?',(event_id,)).fetchone()
    if mode and 'deck_mode' in mode.keys() and mode['deck_mode']==1:
        from .boss_decks import issue as fixed_issue
        return fixed_issue(db,event_id,student_id,now)
    event = db.execute('SELECT status,opens_at,closes_at FROM boss_events WHERE id=?', (event_id,)).fetchone()
    if not event or event['status'] != 'open' or not event['opens_at'] <= now < event['closes_at']:
        return None
    m = db.execute('SELECT * FROM boss_members WHERE event_id=? AND student_id=?', (event_id, student_id)).fetchone()
    if not m:
        raise ValueError('Student has not joined')
    if m['current_payload'] and now < m['current_issued'] + 60:
        return json.loads(m['current_payload'])
    if m['current_payload']:
        db.execute('UPDATE boss_members SET current_id=NULL,current_payload=NULL,current_issued=NULL WHERE event_id=? AND student_id=?', (event_id,student_id))
    # The limit applies to submitted answers, not questions that expired.
    if m['submitted'] >= MAX_QUESTIONS:
        return None
    used = {r[0] for r in db.execute('SELECT question_id FROM boss_issued WHERE event_id=? AND student_id=?', (event_id, student_id))}
    candidates = [q for q in bank if q['grade'] == m['grade'] and q['id'] not in used]
    if not candidates:
        return None
    question = secrets.choice(candidates)
    db.execute('INSERT INTO boss_issued VALUES (?,?,?)', (event_id,student_id,question['id']))
    db.execute('UPDATE boss_members SET current_id=?,current_payload=?,current_issued=?,issued=issued+1 WHERE event_id=? AND student_id=?',
               (question['id'], json.dumps(question, ensure_ascii=False), now, event_id, student_id))
    return question


def public_question(question):
    return {k: question[k] for k in ('id', 'text', 'responseMode', 'options', 'inputGuide', 'prompt', 'sampleDiagram','promptLines','optionDisplay','dataTable','curriculum') if k in question} if question else None


def answer(db, event_id, student_id, request_id, question_id, value, now, grade_match):
    if not isinstance(request_id, str) or not 8 <= len(request_id) <= 100:
        raise ValueError('Invalid request id')
    if not isinstance(value, str) or not value.strip() or len(value) > 500:
        raise ValueError('Invalid answer')
    answer_hash = hashlib.sha256(value.encode('utf-8')).hexdigest()
    prior = db.execute('SELECT question_id,answer_hash,correct,damage FROM boss_answers WHERE event_id=? AND student_id=? AND request_id=?',
                       (event_id, student_id, request_id)).fetchone()
    if prior:
        if prior['question_id'] != question_id or prior['answer_hash'] != answer_hash:
            raise ValueError('Request id reused for a different answer')
        return {'correct': bool(prior['correct']), 'damage': prior['damage'], 'replayed': True}
    e = db.execute('SELECT * FROM boss_events WHERE id=?', (event_id,)).fetchone()
    m = db.execute('SELECT * FROM boss_members WHERE event_id=? AND student_id=?', (event_id, student_id)).fetchone()
    if not e or e['status'] != 'open' or not e['opens_at'] <= now < e['closes_at']:
        raise ValueError('Event closed')
    if not m or m['current_id'] != question_id or not m['current_payload'] or now < m['current_issued'] or now >= m['current_issued'] + 60:
        raise ValueError('Question is not active for this student')
    question = json.loads(m['current_payload'])
    correct = value == question['answer'] if question['responseMode'] == 'choice' else bool(grade_match(value, question))
    damage = int(correct and e['hp'] > 0)
    db.execute('INSERT INTO boss_answers VALUES (?,?,?,?,?,?,?)', (event_id, student_id, request_id, question_id, answer_hash, int(correct), damage))
    db.execute('UPDATE boss_members SET submitted=submitted+1,correct=correct+?,answer_seconds=answer_seconds+?,current_id=NULL,current_payload=NULL,current_issued=NULL WHERE event_id=? AND student_id=?',
               (damage, max(0, now-m['current_issued']), event_id, student_id))
    if 'resolved' in m.keys():
        db.execute('UPDATE boss_members SET resolved=resolved+1 WHERE event_id=? AND student_id=?',(event_id,student_id))
    if damage:
        db.execute("UPDATE boss_events SET hp=hp-1,status=CASE WHEN hp=1 THEN 'defeated' ELSE status END,final_student=CASE WHEN hp=1 THEN ? ELSE final_student END WHERE id=? AND hp>0", (student_id, event_id))
    return {'correct': bool(correct), 'damage': damage, 'replayed': False}


def answer_and_next(db, event_id, student_id, request_id, question_id, value, now, grade_match, bank):
    result = answer(db, event_id, student_id, request_id, question_id, value, now, grade_match)
    result['nextQuestion'] = public_question(issue(db, event_id, student_id, bank, now))
    return result


def settle(db, event_id, now, *, return_rewards=True):
    if os.environ.get('MAM_TOAN_BULK_F14')=='1':
        from .boss_rewards_batch import settle as batch
        return batch(db,event_id,now,return_rewards=return_rewards)
    return _settle_legacy(db,event_id,now,_return_rewards=return_rewards)


def _settle_legacy(db, event_id, now, *, _event=None, _members=None, _return_rewards=True):
    """Grant the configured pilot reward once in the caller's transaction."""
    event = _event if _event is not None else db.execute('SELECT * FROM boss_events WHERE id=?', (event_id,)).fetchone()
    if not event:
        raise ValueError('Unknown event')
    if event['status'] == 'open':
        if now < event['closes_at']:
            raise ValueError('Cannot settle an active event')
        db.execute("UPDATE boss_events SET status='expired' WHERE id=?", (event_id,))
        event = db.execute('SELECT * FROM boss_events WHERE id=?', (event_id,)).fetchone()
    if event['settled']:
        return [dict(row) for row in db.execute('SELECT student_id,kind,xp FROM boss_rewards WHERE event_id=? ORDER BY student_id,kind', (event_id,))] if _return_rewards else None
    members = _members if _members is not None else list(db.execute('SELECT * FROM boss_members WHERE event_id=? AND submitted>0', (event_id,)))
    best_key = min(((-m['correct'],m['answer_seconds']) for m in members if m['correct']>0), default=None)
    weekend = date_from_iso(event['day']).weekday() >= 5
    participate, victory, top, last = (6,14,5,2) if weekend else (4,8,3,2)
    for member in members:
        # A successful boss grants its matching cosmetic for seven days. A
        # later win renews the same item rather than stacking expiry times.
        if event['status']=='defeated':
            db.execute('INSERT OR IGNORE INTO boss_decorations(event_id,student_id,boss,awarded_at,expires_at) VALUES (?,?,?,?,?)',
                       (event_id,member['student_id'],event['boss'],now,now+7*86400))
        first = db.execute('''SELECT e.id FROM boss_events e JOIN boss_members m ON m.event_id=e.id
                              WHERE e.day=? AND m.student_id=? AND m.submitted>0
                              ORDER BY e.opens_at,e.id LIMIT 1''', (event['day'],member['student_id'])).fetchone()
        if not first or first['id'] != event_id:
            continue
        awards = [('participation', participate)]
        if event['status'] == 'defeated':
            awards.append(('victory', victory))
            if best_key is not None and (-member['correct'],member['answer_seconds']) == best_key:
                awards.append(('top', top))
            if member['student_id'] == event['final_student']:
                awards.append(('final', last))
        for kind, amount in awards:
            inserted = db.execute('INSERT OR IGNORE INTO boss_rewards VALUES (?,?,?,?)', (event_id,member['student_id'],kind,amount)).rowcount
            if inserted:
                if db.execute('UPDATE student_companions SET xp=MIN(1000000000,xp+?) WHERE student_id=?', (amount,member['student_id'])).rowcount != 1:
                    raise ValueError('Missing student mascot; cannot settle reward')
    db.execute('UPDATE boss_events SET settled=1 WHERE id=?', (event_id,))
    return [dict(row) for row in db.execute('SELECT student_id,kind,xp FROM boss_rewards WHERE event_id=? ORDER BY student_id,kind', (event_id,))] if _return_rewards else None


def date_from_iso(value):
    return datetime.fromisoformat(value).date()
