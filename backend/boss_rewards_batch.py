"""Batch the existing Boss award policy; only newly inserted ledger earns XP."""
from collections import defaultdict
from .bulk_sql import BIND_LIMIT, consecutive_groups, insert_rows


def reward_rows(db, event_id, wanted):
    if not wanted:
        return None
    return [dict(row) for row in db.execute(
        'SELECT student_id,kind,xp FROM boss_rewards WHERE event_id=? ORDER BY student_id,kind',
        (event_id,))]


def settle(db, event_id, now, *, return_rewards=True):
    from . import boss_core as core
    event = db.execute('SELECT *FROM boss_events WHERE id=?', (event_id,)).fetchone()
    if event is None:
        raise ValueError('Unknown event')
    if event['status'] == 'open':
        if now < event['closes_at']:
            raise ValueError('Cannot settle an active event')
        db.execute("UPDATE boss_events SET status='expired'WHERE id=?", (event_id,))
        event = db.execute('SELECT *FROM boss_events WHERE id=?', (event_id,)).fetchone()
    if event['settled']:
        return reward_rows(db, event_id, return_rewards)
    # Keep the original point path for zero/one member, without another event
    # lookup or private payload read. Multi-member work uses a bounded ledger
    # policy with one engine statement instead of one round trip per person.
    small = db.execute('SELECT student_id,correct,answer_seconds FROM boss_members '
                       'WHERE event_id=?AND submitted>0 LIMIT 2', (event_id,)).fetchall()
    if len(small) < 2:
        return core._settle_legacy(db, event_id, now, _event=event,
                                   _members=small, _return_rewards=return_rewards)
    weekend = core.date_from_iso(event['day']).weekday() >= 5
    participate, victory, top, final = (6, 14, 5, 2) if weekend else (4, 8, 3, 2)
    defeated = int(event['status'] == 'defeated')
    # Evaluate the correlated first-event test once per member. Putting it
    # beside a CROSS JOIN of award kinds repeats the index probes per award.
    members = db.execute("""SELECT m.student_id,m.correct,m.answer_seconds,
        NOT EXISTS(
            SELECT 1 FROM boss_events e JOIN boss_members other ON other.event_id=e.id
            WHERE e.day=? AND other.student_id=m.student_id AND other.submitted>0
              AND(e.opens_at<? OR(e.opens_at=? AND e.id<?))) eligible
        FROM boss_members m WHERE m.event_id=? AND m.submitted>0""",
        (event['day'], event['opens_at'], event['opens_at'], event_id, event_id)).fetchall()
    best = min(((-m['correct'], m['answer_seconds']) for m in members if m['correct'] > 0), default=None)
    if defeated:
        insert_rows(db, 'INSERT OR IGNORE INTO boss_decorations(event_id,student_id,boss,awarded_at,expires_at)',
                    [[event_id,m['student_id'],event['boss'],now,now+7*86400] for m in members])
    awards = []
    for member in members:
        if not member['eligible']:
            continue
        sid = member['student_id']
        awards.append([event_id, sid, 'participation', participate])
        if defeated:
            awards.append([event_id, sid, 'victory', victory])
            if best is not None and (-member['correct'], member['answer_seconds']) == best:
                awards.append([event_id, sid, 'top', top])
            if sid == event['final_student']:
                awards.append([event_id, sid, 'final', final])
    # The caller holds the writer transaction for this entire function. Read
    # the existing unique keys once, then require every prefiltered new row to
    # be inserted before any XP is applied. Unexpected ignored inserts abort
    # the transaction, so retries cannot grant XP for an older ledger row.
    existing = [dict(row) for row in db.execute(
        'SELECT student_id,kind,xp FROM boss_rewards WHERE event_id=?', (event_id,))]
    known = {(row['student_id'], row['kind']) for row in existing}
    new_awards = [row for row in awards if (row[1], row[2]) not in known]
    insert_rows(db, 'INSERT OR IGNORE INTO boss_rewards(event_id,student_id,kind,xp)',
                new_awards, require_all=True)
    totals = defaultdict(int)
    for _,sid,_,xp in new_awards:
        totals[sid] += xp
    if totals:
        updated = 0
        for group in consecutive_groups(totals.items(), (BIND_LIMIT - 2) // 2):
            sql = 'UPDATE student_companions SET xp=MIN(1000000000,xp+CASE student_id '
            sql += ' '.join('WHEN ? THEN ?' for _ in group) + ' ELSE 0 END)'
            sql += ' WHERE student_id BETWEEN ? AND ?'
            result = db.execute(sql, [v for pair in group for v in pair] + [group[0][0],group[-1][0]])
            updated += result.rowcount
        if updated != len(totals):
            raise ValueError('Missing student mascot; cannot settle reward')
    db.execute('UPDATE boss_events SET settled=1 WHERE id=?', (event_id,))
    if not return_rewards:
        return None
    result = existing + [{'student_id':sid,'kind':kind,'xp':xp} for _,sid,kind,xp in new_awards]
    return sorted(result, key=lambda row:(row['student_id'],row['kind']))
