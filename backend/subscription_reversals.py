"""Audited compensation, never destructive account-snapshot restoration."""
import json
from . import platform_api as api
from .subscriptions import add_months
from . import family_referrals as referrals


def dates(db,aid):
    return dict(db.execute('SELECT vip_expires_at,vip_plus_expires_at FROM accounts WHERE id=?',(aid,)).fetchone())


def before_payment(db,order):
    if order['kind']!='vip' or order['purchase_type']!='subscription':return None
    before=dates(db,order['account_id'])
    db.execute('INSERT OR IGNORE INTO subscription_baselines_v4 VALUES(?,?,?,?)',
               (order['account_id'],before['vip_expires_at'],before['vip_plus_expires_at'],api.stamp()))
    return before


def after_payment(db,order,before,confirmed):
    if before is None:return
    db.execute('INSERT INTO subscription_effects_v4 VALUES(?,?,?,?,?,?,?)',
               (order['id'],order['account_id'],confirmed,order['subscription_plan'],order['vip_months'],api.packed(before),api.packed(dates(db,order['account_id']))))
    referrals.settled(db,order)


def replay(db,aid,exclude=None):
    base=db.execute('SELECT vip_expires_at,vip_plus_expires_at FROM subscription_baselines_v4 WHERE account_id=?',(aid,)).fetchone()
    if base is None:raise api.APIError('Giao dịch cũ chưa có bản ghi quyền trước nạp. Cần đối soát thủ công, không tự ghi đè quyền hiện tại.',409)
    state=dict(base);schedule={}
    for r in db.execute('SELECT e.*,p.subscription_period FROM subscription_effects_v4 e JOIN payment_orders p ON p.id=e.order_id WHERE e.account_id=? AND NOT EXISTS(SELECT 1 FROM subscription_reversals_v4 v WHERE v.order_id=p.id) ORDER BY e.confirmed_at,e.order_id',(aid,)):
        if r['order_id']==exclude:continue
        # Same calendar-month semantics as the existing paid-settlement trigger.
        vip_start=max(r['confirmed_at'],state['vip_expires_at'] or '')
        plus_start=max(r['confirmed_at'],state['vip_plus_expires_at'] or '')
        start=plus_start if r['tier']=='VIP+' and r['subscription_period']=='month' else vip_start
        end=add_months(start,r['months']);schedule[r['order_id']]=(start,end)
        state['vip_expires_at']=add_months(vip_start,r['months'])
        if r['tier']=='VIP+':state['vip_plus_expires_at']=add_months(plus_start,r['months'])
    return state,schedule


def same_dates(a,b):
    from datetime import datetime
    return all((datetime.fromisoformat(a[k].replace('Z','+00:00')) if a[k]else None)==
               (datetime.fromisoformat(b[k].replace('Z','+00:00')) if b[k]else None) for k in a)


def preview(db,oid):
    if type(oid)is not int or oid<=0:raise api.APIError('Mã giao dịch không hợp lệ.')
    order=db.execute("SELECT p.*,v.created_at subscription_reversed_at FROM payment_orders p LEFT JOIN subscription_reversals_v4 v ON v.order_id=p.id WHERE p.id=? AND p.status='paid' AND p.kind='vip' AND p.purchase_type='subscription'",(oid,)).fetchone()
    if not order:raise api.APIError('Không tìm thấy giao dịch VIP/VIP+ đã thanh toán.',404)
    effect=db.execute('SELECT * FROM subscription_effects_v4 WHERE order_id=?',(oid,)).fetchone()
    if not effect:raise api.APIError('Giao dịch cũ chưa có bản ghi quyền trước nạp. Cần đối soát thủ công.',409)
    reward=db.execute('SELECT * FROM family_referral_rewards_v4 WHERE order_id=?',(oid,)).fetchone()
    current=dates(db,order['account_id'])
    if order['subscription_reversed_at']:
        return {'orderId':oid,'reversed':True,'before':current,'after':current,'rewardRevoked':bool(reward)}
    expected,_=replay(db,order['account_id'])
    if not same_dates(current,expected):raise api.APIError('Quyền tài khoản đã được điều chỉnh ngoài các giao dịch đã ghi. Cần đối soát trước khi rollback.',409)
    after,schedule=replay(db,order['account_id'],oid)
    child=db.execute('SELECT id,full_name FROM students WHERE account_id=?',(order['account_id'],)).fetchone()
    affected=[child['id']] if child else []
    if reward and reward['student_id']:affected.append(reward['student_id'])
    digest={'order':dict(order),'current':current,'after':after,'reward':dict(reward)if reward else None,
            'effects':[dict(r)for r in db.execute('SELECT * FROM subscription_effects_v4 WHERE account_id=? ORDER BY order_id',(order['account_id'],))],
            'grants':[],'spends':[]}
    for sid in set(affected):
        digest['grants'] += [tuple(r)for r in db.execute('SELECT * FROM entitlement_grants_v1 WHERE student_id=? ORDER BY id',(sid,))]
        digest['spends'] += [tuple(r)for r in db.execute('SELECT * FROM entitlement_spends_v1 WHERE student_id=? ORDER BY id',(sid,))]
    return {'orderId':oid,'reference':order['reference'],'tier':order['subscription_plan'],'childName':child['full_name'] if child else '',
            'before':current,'after':after,'reversed':False,'reward':{'id':reward['id'],'tier':reward['tier'],'applied':reward['student_id'] is not None,'revoked':bool(reward['revoked_at'])}if reward else None,
            'previewToken':referrals.fingerprint(digest)}


def revoke_grants(db,sid,event,source=None):
    sql="SELECT g.id,g.quantity-coalesce((SELECT sum(s.quantity)FROM entitlement_spends_v1 s WHERE s.grant_id=g.id),0)-coalesce((SELECT sum(v.quantity)FROM entitlement_revocations_v4 v WHERE v.grant_id=g.id),0) remaining FROM entitlement_grants_v1 g WHERE g.student_id=? AND "
    rows=db.execute(sql+('g.source_key=?' if source else "g.source_key LIKE 'subscription:%'"),(sid,source) if source else (sid,)).fetchall()
    for gid,remaining in rows:
        if remaining>0:db.execute('INSERT OR IGNORE INTO entitlement_revocations_v4(grant_id,event_key,quantity,created_at) VALUES(?,?,?,?)',(gid,event,remaining,api.stamp()))


def reverse(db,user,body):
    if user.get('role')!='admin':raise api.APIError('Chỉ quản trị viên được rollback gói.',403)
    p=preview(db,body.get('orderId'))
    if p['reversed']:return p
    if body.get('confirm')!='HUY GOI' or body.get('previewToken')!=p['previewToken']:
        raise api.APIError('Hãy xem lại quyền và xác nhận HUY GOI trước khi rollback.',409)
    reason=api.text_field(body,'reason',2000,3)
    order=db.execute('SELECT * FROM payment_orders WHERE id=?',(p['orderId'],)).fetchone()
    after,schedule=replay(db,order['account_id'],p['orderId']);when=api.stamp();event='reverse:'+str(p['orderId'])
    reward=db.execute('SELECT * FROM family_referral_rewards_v4 WHERE order_id=?',(p['orderId'],)).fetchone()
    db.execute('INSERT INTO subscription_reversals_v4 VALUES(?,?,?,?,?,?,?)',
               (p['orderId'],user['id'],reason,when,api.packed(p['before']),api.packed(after),reward['id']if reward else None))
    db.execute('UPDATE accounts SET vip_expires_at=?,vip_plus_expires_at=?,revision=revision+1 WHERE id=?',
               (after['vip_expires_at'],after['vip_plus_expires_at'],order['account_id']))
    for oid,(start,end)in schedule.items():
        db.execute('INSERT INTO subscription_periods_v4 VALUES(?,?,?) ON CONFLICT(order_id) DO UPDATE SET starts_at=excluded.starts_at,ends_at=excluded.ends_at',(oid,start,end))
    affected={r[0]for r in db.execute('SELECT id FROM students WHERE account_id=?',(order['account_id'],))}
    if reward:
        db.execute('UPDATE family_referral_rewards_v4 SET revoked_at=coalesce(revoked_at,?) WHERE id=?',(when,reward['id']))
        if reward['student_id']:
            affected.add(reward['student_id'])
            revoke_grants(db,reward['student_id'],event,'referral-v4:'+str(reward['id']))
        referrals.notice(db,reward['inviter_id'],event,'Thu hồi gói thưởng giới thiệu',
                         'Gói thưởng 1 tháng '+reward['tier']+' đã được thu hồi vì giao dịch mua gói đầu tiên được quản trị viên hủy/hoàn tiền. Quyền học khác được giữ.')
    fid=db.execute('SELECT c.family_id FROM family_children c JOIN students s ON s.id=c.student_id WHERE s.account_id=?',(order['account_id'],)).fetchone()
    if fid:referrals.notice(db,fid[0],event,'Đã rollback gói học',
                           'Quản trị viên đã hủy quyền của giao dịch '+order['reference']+'. '+('Phần thưởng giới thiệu đi kèm đã được thu hồi. 'if reward else '')+'Các giao dịch khác và tiến độ học được giữ. Lý do: '+reason)
    for sid in affected:
        revoke_grants(db,sid,event)
        if db.execute('SELECT account_id FROM students WHERE id=?',(sid,)).fetchone()[0]==order['account_id']:
            revoke_grants(db,sid,event,'unlock-v2:payment:'+str(p['orderId']))
        db.execute('DELETE FROM entitlement_sync_state_v3 WHERE student_id=?',(sid,))
        from .member_entitlements import sync
        sync(db,sid)
    db.execute('UPDATE subscription_requests_v4 SET resolved_at=?,staff_id=?,resolution=? WHERE order_id=? AND resolved_at IS NULL',
               (when,user['id'],reason,p['orderId']))
    from .staff_api import audit
    audit(db,user,'reverse_subscription','payment_order',p['orderId'],'Rollback quyền giao dịch; '+('thu hồi thưởng; 'if reward else '')+reason)
    return {**p,'reversed':True,'after':after,'rewardRevoked':bool(reward)}


def parent_orders(db,fid):
    return [dict(r)for r in db.execute("SELECT p.id,p.reference,p.subscription_plan tier,p.subscription_period period,p.paid_at,v.created_at subscription_reversed_at,s.full_name child_name,q.id request_id,q.kind request_kind,q.resolved_at FROM payment_orders p JOIN students s ON s.account_id=p.account_id JOIN family_children c ON c.student_id=s.id LEFT JOIN subscription_reversals_v4 v ON v.order_id=p.id LEFT JOIN subscription_requests_v4 q ON q.order_id=p.id AND q.family_id=c.family_id WHERE c.family_id=? AND p.status='paid' AND p.kind='vip' AND p.purchase_type='subscription' ORDER BY p.id DESC LIMIT 100",(fid,))]


def request(db,fid,body):
    oid=body.get('orderId');kind=body.get('kind');message=api.text_field(body,'message',2000,3)
    if type(oid)is not int or kind not in ('cancel','refund'):raise api.APIError('Chọn giao dịch và loại yêu cầu hợp lệ.')
    order=next((r for r in parent_orders(db,fid)if r['id']==oid),None)
    if not order:raise api.APIError('Giao dịch không thuộc gia đình.',404)
    if order['subscription_reversed_at']:raise api.APIError('Gói này đã được rollback.',409)
    db.execute('INSERT OR IGNORE INTO subscription_requests_v4(family_id,order_id,kind,message,created_at) VALUES(?,?,?,?,?)',(fid,oid,kind,message,api.stamp()))
    return {'received':True}


def admin_requests(db):
    return [dict(r)for r in db.execute('SELECT q.*,f.email,p.reference,p.subscription_plan tier,v.created_at subscription_reversed_at,s.full_name child_name FROM subscription_requests_v4 q JOIN family_accounts f ON f.id=q.family_id JOIN payment_orders p ON p.id=q.order_id LEFT JOIN subscription_reversals_v4 v ON v.order_id=p.id JOIN students s ON s.account_id=p.account_id ORDER BY q.resolved_at IS NOT NULL,q.id DESC LIMIT 200')]
