"""Bank-neutral issuance within the same SQLite transaction as the debit.

The authenticated caller supplies the student and a trusted bank adapter. The
adapter must apply publication, grade and ownership checks before returning a
public snapshot. No client-supplied question payload is accepted here.
"""
import hashlib
import json

from .entitlement_ledger import spend

KINDS = frozenset(('question_advanced', 'question_thinking', 'exam_general', 'exam_school'))


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def issue(db, student_id, tier, kind, request_key, criteria, at, provider):
    if not db.in_transaction:
        raise RuntimeError('Issuance requires a caller-held write transaction')
    if type(student_id) is not int or student_id <= 0:
        raise ValueError('Invalid owner')
    if kind not in KINDS or not isinstance(request_key, str) or not 8 <= len(request_key) <= 100:
        raise ValueError('Invalid issue request')
    if not isinstance(criteria, dict):
        raise ValueError('Invalid criteria')
    count = criteria.get('count')
    if count is not None and (type(count) is not int or not 1 <= count <= 100):
        raise ValueError('Invalid requested question count')
    if tier not in ('VIP', 'VIP+') or (kind in ('question_thinking', 'exam_school') and tier != 'VIP+'):
        raise PermissionError('This subscription does not allow this content')
    fingerprint = hashlib.sha256(encode({'kind': kind, 'criteria': criteria}).encode()).hexdigest()
    previous = db.execute('SELECT request_hash,payload_json FROM entitlement_issues_v1 '
                          'WHERE student_id=? AND request_key=?', (student_id, request_key)).fetchone()
    if previous:
        if previous[0] != fingerprint:
            raise ValueError('Request key already used with different criteria')
        return json.loads(previous[1])
    # Adapter execution and validation precede the debit. A failed/empty bank
    # cannot consume credits or fall back to fabricated content.
    snapshot = provider(student_id=student_id, kind=kind, criteria=dict(criteria))
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get('questions'), list) or not snapshot['questions']:
        raise ValueError('Question bank has no matching published content')
    questions = snapshot['questions']
    if count is not None and len(questions) != count:
        raise ValueError('Question bank cannot supply the full requested set')
    if any(not isinstance(q, dict) or not isinstance(q.get('id'), str) or not q['id'] for q in questions):
        raise ValueError('Question bank returned invalid identities')
    if len({q['id'] for q in questions}) != len(questions):
        raise ValueError('Question bank returned duplicate questions')
    if kind.startswith('question_'):
        expected_level = 4 if kind == 'question_advanced' else 5
        if any(q.get('difficulty') != expected_level for q in questions):
            raise ValueError('Question bank returned the wrong difficulty')
        quantity = len(questions)
    else:
        quantity = 1
    serialized = encode(snapshot)
    db.execute('SAVEPOINT membership_issue')
    try:
        spend(db, student_id, kind, request_key, quantity, at)
        db.execute('INSERT INTO entitlement_issues_v1 '
                   '(student_id,request_key,request_hash,kind,quantity,payload_json,created_at) '
                   'VALUES(?,?,?,?,?,?,?)',
                   (student_id, request_key, fingerprint, kind, quantity, serialized, at))
    except Exception:
        db.execute('ROLLBACK TO membership_issue')
        db.execute('RELEASE membership_issue')
        raise
    db.execute('RELEASE membership_issue')
    return snapshot
