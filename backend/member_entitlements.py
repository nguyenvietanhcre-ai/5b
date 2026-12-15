"""Subscription cycle reconciliation against confirmed payment history."""
from datetime import datetime,timedelta,timezone
from . import platform_api as api
from . import membership_policy as policy
from . import entitlement_ledger as ledger


def sync(db, student_id):
    from .entitlement_reconciliation import needs_sync,record
    if not needs_sync(db,student_id):return
    _sync_full(db,student_id)
    record(db,student_id)


def _sync_full(db, student_id):
    from .mascot_unlocks import grant_purchases
    grant_purchases(db,student_id)
    epoch = db.execute('SELECT starts_at FROM membership_epoch_v1 WHERE id=1').fetchone()[0]
    student = db.execute('SELECT account_id FROM students WHERE id=?', (student_id,)).fetchone()
    if not student:
        raise api.APIError('Không tìm thấy hồ sơ.', 404)
    rows = db.execute("SELECT p.subscription_plan,coalesce(c.starts_at,p.subscription_starts_at),coalesce(c.ends_at,p.subscription_ends_at) "
                      "FROM payment_orders p LEFT JOIN subscription_periods_v4 c ON c.order_id=p.id "
                      "WHERE p.account_id=? AND p.status='paid' AND p.kind='vip' AND p.purchase_type='subscription' "
                      "AND NOT EXISTS(SELECT 1 FROM subscription_reversals_v4 v WHERE v.order_id=p.id) "
                      "AND p.subscription_starts_at IS NOT NULL AND coalesce(c.ends_at,p.subscription_ends_at)>? "
                      "ORDER BY coalesce(c.starts_at,p.subscription_starts_at)", (student[0], epoch)).fetchall()
    from .family_referrals import periods
    reward_periods = periods(db,student[0])
    rows = list(rows) + [(r['tier'],r['starts_at'],r['ends_at']) for r in reward_periods]
    for r in reward_periods:
        if r['starts_at'] <= api.stamp():
            ledger.grant(db,student_id,policy.MASCOT,'referral-v4:'+str(r['id']),2 if r['tier']=='VIP+' else 1,r['starts_at'])
    current = api.now()
    cutoff = datetime.fromisoformat(epoch)
    # Already active legacy/admin accounts receive the new policy from activation,
    # without fabricating a payment or touching their existing expiry.
    if not rows and not db.execute('SELECT 1 FROM subscription_baselines_v4 WHERE account_id=?',(student[0],)).fetchone() and db.execute("SELECT 1 FROM sqlite_master WHERE name='accounts'").fetchone():
        account=db.execute('SELECT vip_expires_at,vip_plus_expires_at FROM accounts WHERE id=?',(student[0],)).fetchone()
        for tier,end in zip(('VIP','VIP+'),account or ()):
            if end and datetime.fromisoformat(end)>cutoff:
                db.execute('INSERT INTO membership_legacy_periods_v1 VALUES(?,?,?,?) ON CONFLICT(student_id,tier) DO UPDATE SET ends_at=excluded.ends_at WHERE excluded.ends_at>membership_legacy_periods_v1.ends_at',(student_id,tier,epoch,end))
    rows=list(rows)+[tuple(r) for r in db.execute('SELECT tier,starts_at,ends_at FROM membership_legacy_periods_v1 WHERE student_id=?',(student_id,))]
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='access_entitlements'").fetchone():
        for start,end in db.execute('SELECT starts_at,ends_at FROM access_entitlements WHERE account_id=?',(student[0],)):
            rows.append(('VIP+',max(start,epoch),end or api.stamp(policy.add_months(current,1))))
    if not rows:
        return
    # Each uninterrupted subscription segment has its own calendar anchor.
    segments=[]
    for row in sorted(rows,key=lambda r:r[1]):
        start,end=datetime.fromisoformat(row[1]).astimezone(timezone(timedelta(hours=7))),datetime.fromisoformat(row[2])
        if not segments or start>segments[-1][1]:
            segments.append([start,end,[row]])
        else:
            segments[-1][1]=max(segments[-1][1],end);segments[-1][2].append(row)
    for anchor,coverage,periods in segments:
        _segment(db,student_id,current,cutoff,anchor,coverage,periods)


def _segment(db,student_id,current,cutoff,anchor,coverage,rows):
    index = max(0, (cutoff.year-anchor.year)*12+cutoff.month-anchor.month-1)
    while True:
        begins = policy.add_months(anchor, index)
        ends = min(policy.add_months(anchor, index+1),coverage)
        if begins > current or begins>=coverage:
            break
        index += 1
        if ends <= cutoff:
            continue
        start = max(begins, cutoff)
        active = [r for r in rows if datetime.fromisoformat(r[1]) < ends
                  and datetime.fromisoformat(r[2]) > start
                  and datetime.fromisoformat(r[1]) <= current]
        if not active:
            continue
        tier = 'VIP+' if any(r[0]=='VIP+' for r in active) else 'VIP'
        cycle_key = 'subscription:' + api.stamp(begins) + ':'
        for kind, desired in policy.MONTHLY[tier].items():
            if kind==policy.MASCOT or not desired:
                continue
            prefix = cycle_key + kind + ':'
            issued = db.execute('SELECT COALESCE(SUM(quantity-COALESCE((SELECT SUM(v.quantity) FROM entitlement_revocations_v4 v WHERE v.grant_id=entitlement_grants_v1.id),0)),0) FROM entitlement_grants_v1 '
                                'WHERE student_id=? AND kind=? AND substr(source_key,1,?)=?',
                                (student_id,kind,len(prefix),prefix)).fetchone()[0]
            if desired > issued:
                serial=db.execute('SELECT count(*) FROM entitlement_grants_v1 WHERE student_id=? AND kind=? AND substr(source_key,1,?)=?',(student_id,kind,len(prefix),prefix)).fetchone()[0]
                ledger.grant(db,student_id,kind,prefix+str(desired)+((':r'+str(serial)) if serial else ''),desired-issued,
                             api.stamp(start),None if kind==policy.MASCOT else api.stamp(ends))


def snapshot(db, student_id, *, reconcile=True):
    if reconcile:
        sync(db, student_id)
    now = api.stamp()
    rows = db.execute('SELECT g.kind,g.ends_at,g.quantity-COALESCE(SUM(s.quantity),0)-COALESCE((SELECT SUM(v.quantity) FROM entitlement_revocations_v4 v WHERE v.grant_id=g.id),0) remaining '
                      'FROM entitlement_grants_v1 g LEFT JOIN entitlement_spends_v1 s ON s.grant_id=g.id '
                      'WHERE g.student_id=? AND g.starts_at<=? AND (g.ends_at IS NULL OR g.ends_at>?) '
                      'GROUP BY g.id', (student_id,now,now)).fetchall()
    result = {kind:{'monthly':0,'purchased':0,'remaining':0} for kind in ledger.ALLOWED}
    for kind, end, count in rows:
        if count < 0:
            raise api.APIError('Số dư cần được đối soát.',503)
        result[kind]['monthly' if end else 'purchased'] += count
        result[kind]['remaining'] += count
    next_cycle=db.execute('SELECT MIN(ends_at) FROM entitlement_grants_v1 WHERE student_id=? AND ends_at>?',(student_id,now)).fetchone()[0]
    from .mascot_unlocks import owned
    unlocked=owned(db,student_id)
    initial=0
    from .signup_trials import snapshot as trial_snapshot
    trial=trial_snapshot(db,student_id)
    if trial:
        for kind,value in trial['balances'].items():result[kind]={'monthly':0,'purchased':0,'trial':value['remaining'],'remaining':value['remaining']}
        next_cycle=trial['endsAt']
    return {'studentId':student_id,'signupTrial':trial,'balances':result,'serverTime':now,'cycleEndsAt':next_cycle,'initialMascotChanges':initial,
            'difficultyLabels':list(policy.DIFFICULTIES),'policyVersion':'membership-v2','unlockedMascots':unlocked}


def after_payment(db, account_id):
    for row in db.execute('SELECT id FROM students WHERE account_id=?',(account_id,)).fetchall():
        sync(db,row[0])
