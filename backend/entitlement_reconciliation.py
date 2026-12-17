"""Durable input revisions and cycle deadlines. Wallet amounts stay in the ledger."""
from .schema_capabilities import schema_probe
from datetime import timedelta,datetime
import hashlib
from . import platform_api as api

def revision(db,sid):
    return db.execute('SELECT s.account_id,coalesce(r.revision,0),p.revision FROM students s LEFT JOIN entitlement_input_revisions_v3 r ON r.account_id=s.account_id CROSS JOIN entitlement_policy_revision_v3 p WHERE s.id=? AND p.id=1',(sid,)).fetchone()

def needs_sync(db,sid):
    if not schema_probe(db,'entitlement_sync_state_v3').fetchone():return True
    inputs=revision(db,sid)
    if inputs is None:raise api.APIError('Không tìm thấy hồ sơ.',404)
    marker=db.execute('SELECT account_id,inputs_revision,policy_revision,next_due_at FROM entitlement_sync_state_v3 WHERE student_id=?',(sid,)).fetchone()
    return not marker or tuple(marker[:3])!=tuple(inputs) or marker[3]<=api.stamp()


def due_students(db,student_ids):
    ids=list(dict.fromkeys(student_ids))
    if not ids:return[]
    if not schema_probe(db,'entitlement_sync_state_v3').fetchone():return ids
    rows=list(db.execute('SELECT s.id,CASE WHEN m.student_id IS NULL OR m.account_id<>s.account_id OR m.inputs_revision<>coalesce(r.revision,0)OR m.policy_revision<>p.revision OR m.next_due_at<=?THEN 1 ELSE 0 END due FROM students s LEFT JOIN entitlement_input_revisions_v3 r ON r.account_id=s.account_id CROSS JOIN entitlement_policy_revision_v3 p LEFT JOIN entitlement_sync_state_v3 m ON m.student_id=s.id WHERE p.id=1 AND s.id IN(SELECT value FROM json_each(?))',(api.stamp(),api.packed(ids))))
    if len(rows)!=len(ids):raise api.APIError('Không tìm thấy hồ sơ.',404)
    return [r[0]for r in rows if r[1]]

def record(db,sid):
    if not schema_probe(db,'entitlement_sync_state_v3').fetchone():return
    current=api.now();inputs=revision(db,sid)
    # Only the safety check is spread. Actual grant/subscription/expiry edges
    # below always take precedence, and request-time reconciliation is retained.
    seconds=int.from_bytes(hashlib.sha256(('wallet-safety:'+str(sid)).encode()).digest()[:4],'big')%86400
    safety=current.replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(seconds=seconds)
    if safety<=current:safety+=timedelta(days=1)
    deadlines=[safety]
    from .family_referrals import periods
    for reward in periods(db,inputs[0]):
        for value in (reward['starts_at'],reward['ends_at']):
            edge=datetime.fromisoformat(value.replace('Z','+00:00'))
            if edge>current:deadlines.append(edge)
    from .subscription_sources import future_edges
    for row in future_edges(db,sid,inputs[0]):
        for value in row:
            if value:
                parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
                if parsed>current:deadlines.append(parsed)
    db.execute('INSERT INTO entitlement_sync_state_v3 VALUES(?,?,?,?,?) ON CONFLICT(student_id) DO UPDATE SET account_id=excluded.account_id,inputs_revision=excluded.inputs_revision,policy_revision=excluded.policy_revision,next_due_at=excluded.next_due_at',(sid,*inputs,api.stamp(min(deadlines))))
