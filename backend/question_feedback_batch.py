"""Apply the existing report decision atomically in the caller's transaction."""
from .bulk_sql import BIND_LIMIT, chunks, insert_rows


def counts(db, status):
    if status == 'pending':
        value = db.execute("SELECT count(*)FROM question_reports_v1 WHERE status='pending'").fetchone()[0]
        return value, value
    total = 'SELECT count(*)FROM question_reports_v1'
    args = ()
    if status != 'all':
        total += ' WHERE status=?'
        args = (status,)
    row = db.execute('SELECT (' + total + "),(SELECT count(*)FROM question_reports_v1 WHERE status='pending')", args).fetchone()
    return row[0], row[1]


def decide_related(db, related, action, message, scope, user):
    from .question_feedback import api, KINDS
    probes = []
    for row in related:
        eligible = action == 'accepted' and row['wallet_kind'] in KINDS and row['charge_key']
        key = row['charge_key'] + ':' + str(row['core_id']) if eligible else None
        probes.append([row['student_id'], row['id'], key])
    # Both joins use existing unique indexes. A report collision must not
    # consume a claim which INSERT OR IGNORE would never have recorded.
    existing = []
    for column in ('claim_key','report_id'):
        if column=='claim_key':
            pairs=list(dict.fromkeys((sid,key)for sid,_,key in probes if key is not None))
        else:
            claimed={(r['student_id'],r['claim_key'])for r in existing}
            pairs=list(dict.fromkeys((sid,rid)for sid,rid,key in probes if key is not None and(sid,key)not in claimed))
        for group in chunks(pairs, BIND_LIMIT // 2):
            sql='SELECT student_id,report_id,claim_key FROM question_feedback_notices_v1 WHERE '
            sql+=' OR '.join('(student_id=? AND '+column+'=?)' for _ in group)
            existing.extend(db.execute(sql,[value for pair in group for value in pair]).fetchall())
    reports = {(r['student_id'], r['report_id']) for r in existing}
    claims = {(r['student_id'], r['claim_key']) for r in existing if r['claim_key'] is not None}
    updates, notices = [], []
    for row, probe in zip(related, probes):
        updates.append([row['id'], api.stamp()])
        claim_key = probe[2]
        pair = (row['student_id'], claim_key)
        if claim_key and pair in claims:
            claim_key = None
        text = ('Báo cáo câu hỏi #' + str(row['id']) + ' đã được chấp nhận. ' if action == 'accepted'
                else 'Phản hồi báo cáo câu hỏi #' + str(row['id']) + ': ') + message
        if claim_key:
            text += ' Em được hoàn 1 câu vào ' + ('ví Nâng Cao' if row['wallet_kind'] == 'question_advanced'
                                                else 'ví Tư Duy') + '. Bấm Nhận để cộng vào ví.'
        notices.append([row['student_id'], row['id'], text, row['wallet_kind'] if claim_key else None,
                        claim_key, row['refund_source'], api.stamp()])
        report_pair = (row['student_id'], row['id'])
        if report_pair not in reports:
            reports.add(report_pair)
            if claim_key:
                claims.add((row['student_id'], claim_key))
    # Multi-row UPDATE on this FK/indexed table reads more physical rows in
    # Workerd. Keep indexed point updates; batch the notice writes and claim
    # lookups, which remove round trips without that storage-read penalty.
    for identity,at in updates:
        db.execute('UPDATE question_reports_v1 SET status=?,decision_message=?,decision_scope=?,staff_id=?,decided_at=? WHERE id=?',
                   (action,message,scope if action=='accepted'else None,user['id'],at,identity))
    insert_rows(db,'INSERT OR IGNORE INTO question_feedback_notices_v1(student_id,report_id,message,wallet_kind,claim_key,refund_source,created_at)',notices)
