"""Durable input revisions and cycle deadlines. Wallet amounts stay in the ledger."""
from datetime import timedelta,datetime
import hashlib
from . import platform_api as api

def revision(db,sid):
    return db.execute('SELECT s.account_id,coalesce(r.revision,0),p.revision FROM students s LEFT JOIN entitlement_input_revisions_v3 r ON r.account_id=s.account_id CROSS JOIN entitlement_policy_revision_v3 p WHERE s.id=? AND p.id=1',(sid,)).fetchone()

def needs_sync(db,sid):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='entitlement_sync_state_v3'").fetchone():return True
    inputs=revision(db,sid)
    if inputs is None:raise api.APIError('Không tìm thấy hồ sơ.',404)
    marker=db.execute('SELECT account_id,inputs_revision,policy_revision,next_due_at FROM entitlement_sync_state_v3 WHERE student_id=?',(sid,)).fetchone()
    return not marker or tuple(marker[:3])!=tuple(inputs) or marker[3]<=api.stamp()

def record(db,sid):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='entitlement_sync_state_v3'").fetchone():return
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
    for row in db.execute('SELECT starts_at,ends_at FROM entitlement_grants_v1 WHERE student_id=? UNION ALL SELECT starts_at,ends_at FROM access_entitlements WHERE account_id=? UNION ALL SELECT subscription_starts_at,subscription_ends_at FROM payment_orders WHERE account_id=? AND status=\'paid\' UNION ALL SELECT starts_at,ends_at FROM membership_legacy_periods_v1 WHERE student_id=? UNION ALL SELECT vip_expires_at,vip_plus_expires_at FROM accounts WHERE id=?',(sid,inputs[0],inputs[0],sid,inputs[0])):
        for value in row:
            if value:
                parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
                if parsed>current:deadlines.append(parsed)
    db.execute('INSERT INTO entitlement_sync_state_v3 VALUES(?,?,?,?,?) ON CONFLICT(student_id) DO UPDATE SET account_id=excluded.account_id,inputs_revision=excluded.inputs_revision,policy_revision=excluded.policy_revision,next_due_at=excluded.next_due_at',(sid,*inputs,api.stamp(min(deadlines))))
