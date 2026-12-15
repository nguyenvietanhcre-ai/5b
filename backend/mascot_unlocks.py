"""Permanent ownership. Selecting an owned companion never spends."""
from . import platform_api as api

def owned(db,sid):
    # Snapshot reads must not acquire a writer lock. The default and a companion
    # explicitly assigned by staff are authoritative existing ownership too.
    return [api.mascot_code(r[0]) for r in db.execute("SELECT name FROM mascots WHERE name='Mầm Sách' OR id IN (SELECT mascot_id FROM mascot_unlocks_v2 WHERE student_id=? UNION SELECT mascot_id FROM student_companions WHERE student_id=?) ORDER BY id",(sid,sid))]

def select(db,sid,code):
    if not isinstance(code,str) or code not in api.MASCOT_NAMES:raise api.APIError('Linh vật không hợp lệ.')
    unlocked=owned(db,sid)
    target=db.execute('SELECT id FROM mascots WHERE name=?',(api.MASCOT_NAMES[code],)).fetchone()
    if not target or not db.execute('SELECT 1 FROM student_companions WHERE student_id=?',(sid,)).fetchone():raise api.APIError('Chưa có Bạn Đồng Hành.',409)
    if code not in unlocked:
        from .member_entitlements import snapshot
        if snapshot(db,sid)['balances']['mascot']['remaining']<1:raise api.APIError('Cần 1 lượt mở khóa linh vật mới. Linh vật đã mở vẫn chọn lại miễn phí.',402)
        from .entitlement_ledger import spend
        spend(db,sid,'mascot','unlock-v2:'+code,1,api.stamp())
        db.execute('INSERT INTO mascot_unlocks_v2 VALUES(?,?,?,?)',(sid,target[0],api.stamp(),'wallet'))
    db.execute("INSERT OR IGNORE INTO mascot_unlocks_v2 SELECT student_id,mascot_id,?,'previous-current' FROM student_companions WHERE student_id=?",(api.stamp(),sid))
    db.execute('UPDATE student_companions SET mascot_id=? WHERE student_id=?',(target[0],sid))

def grant_purchases(db,sid):
    from .entitlement_ledger import grant
    cutoff=db.execute('SELECT starts_at FROM mascot_unlock_policy_v2 WHERE id=1').fetchone()[0]
    rows=db.execute("SELECT p.id,p.subscription_plan,p.subscription_period,p.paid_at,p.vip_months FROM payment_orders p JOIN students s ON s.account_id=p.account_id WHERE s.id=? AND p.status='paid' AND p.kind='vip' AND p.purchase_type='subscription' AND NOT EXISTS(SELECT 1 FROM subscription_reversals_v4 v WHERE v.order_id=p.id) AND p.paid_at>=? AND p.subscription_plan IN ('VIP','VIP+')",(sid,cutoff)).fetchall()
    for r in rows:
        amount=(10 if r[2]=='year' else r[4] or 1)*(2 if r[1]=='VIP+' else 1)
        grant(db,sid,'mascot','unlock-v2:payment:'+str(r[0]),amount,r[3])
