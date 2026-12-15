"""Parent-owned referral vouchers. Authorization is enforced by family dispatch."""
import hashlib
import json
import re
import secrets
from . import platform_api as api
from .subscriptions import add_months


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def normalize(value):
    if not isinstance(value,str):raise api.APIError('Mã giới thiệu không hợp lệ.')
    value=value.strip().upper()
    if value and not re.fullmatch(r'5B[A-Z2-9]{10}',value):raise api.APIError('Mã giới thiệu không hợp lệ.')
    return value


def notice(db,fid,key,title,body):
    db.execute('INSERT OR IGNORE INTO family_notices_v4(family_id,event_key,title,body,created_at) VALUES(?,?,?,?,?)',
               (fid,key,title,body,api.stamp()))


def attribute(db,fid,code):
    code=normalize(code)
    if not code:return
    old=db.execute('SELECT code FROM family_referral_links_v4 WHERE invitee_id=?',(fid,)).fetchone()
    if old:
        if old[0]!=code:raise api.APIError('Tài khoản đã gắn một người giới thiệu khác.',409)
        return
    target=db.execute("SELECT c.family_id FROM family_referral_codes_v4 c JOIN family_accounts f ON f.id=c.family_id WHERE c.code=? AND f.status='active'",(code,)).fetchone()
    if not target or target[0]==fid:raise api.APIError('Mã không tồn tại hoặc không thể tự giới thiệu.')
    if not eligible(db,fid):
        raise api.APIError('Chỉ nhập mã trước lần mua VIP/VIP+ đầu tiên.',409)
    db.execute('INSERT INTO family_referral_links_v4 VALUES(?,?,?,?)',(fid,target[0],code,api.stamp()))


def settled(db,order):
    if order['kind']!='vip' or order['purchase_type']!='subscription':return
    fid=db.execute('SELECT c.family_id FROM family_children c JOIN students s ON s.id=c.student_id WHERE s.account_id=?',(order['account_id'],)).fetchone()
    if not fid:return
    # Caller holds BEGIN IMMEDIATE: concurrent settlements cannot win twice.
    if not db.execute('INSERT OR IGNORE INTO family_first_subscription_v4 VALUES(?,?,?)',(fid[0],order['id'],api.stamp())).rowcount:return
    link=db.execute('SELECT inviter_id FROM family_referral_links_v4 WHERE invitee_id=?',(fid[0],)).fetchone()
    if not link or db.execute('SELECT 1 FROM family_prior_subscribers_v4 WHERE family_id=?',(fid[0],)).fetchone():return
    rid=db.execute('INSERT INTO family_referral_rewards_v4(inviter_id,invitee_id,order_id,tier,granted_at) VALUES(?,?,?,?,?)',
                   (link[0],fid[0],order['id'],order['subscription_plan'],api.stamp())).lastrowid
    notice(db,link[0],'reward:'+str(rid),'Bạn nhận được gói thưởng giới thiệu',
           'Bạn nhận 1 tháng '+order['subscription_plan']+'. Vào Tài khoản → Giới thiệu & phần thưởng để chọn con và áp dụng khi cần.')
    notice(db,fid[0],'first-subscription:'+str(order['id']),'Đã ghi nhận lượt mua gói đầu tiên',
           'Giao dịch VIP/VIP+ đầu tiên đã được ghi nhận. Người giới thiệu nhận 1 tháng cùng hạng gói.')


def periods(db,aid):
    return db.execute('SELECT r.* FROM family_referral_rewards_v4 r JOIN students s ON s.id=r.student_id WHERE s.account_id=? AND r.revoked_at IS NULL AND r.starts_at IS NOT NULL',(aid,)).fetchall()


def preview(db,fid,body):
    rid,sid=body.get('rewardId'),body.get('childId')
    if type(rid)is not int or type(sid)is not int:raise api.APIError('Hãy chọn gói thưởng và hồ sơ con.')
    r=db.execute('SELECT * FROM family_referral_rewards_v4 WHERE id=? AND inviter_id=?',(rid,fid)).fetchone()
    if not r:raise api.APIError('Không tìm thấy gói thưởng.',404)
    if r['revoked_at']:raise api.APIError('Gói thưởng đã được thu hồi.',409)
    if r['student_id'] is not None:
        if r['student_id']!=sid:raise api.APIError('Gói thưởng đã áp dụng cho một con khác.',409)
        return {'rewardId':rid,'childId':sid,'tier':r['tier'],'startsAt':r['starts_at'],'endsAt':r['ends_at'],'applied':True}
    child=db.execute("SELECT s.account_id,s.full_name,a.vip_expires_at,a.vip_plus_expires_at FROM family_children c JOIN students s ON s.id=c.student_id JOIN accounts a ON a.id=s.account_id WHERE c.family_id=? AND s.id=? AND s.status='active' AND a.status='active' AND a.deleted_at IS NULL",(fid,sid)).fetchone()
    if not child:raise api.APIError('Con không thuộc tài khoản phụ huynh này.',403)
    if db.execute('SELECT 1 FROM access_entitlements WHERE account_id=? AND (ends_at IS NULL OR ends_at>?)',(child['account_id'],api.stamp())).fetchone():
        raise api.APIError('Con đang có quyền nội bộ. Ba mẹ giữ gói thưởng để dùng sau hoặc chọn con khác.',409)
    latest=[r['ends_at'] for r in periods(db,child['account_id'])]
    start=max([api.stamp(),child['vip_expires_at'] or '',child['vip_plus_expires_at'] or '',*latest])
    result={'rewardId':rid,'childId':sid,'childName':child['full_name'],'tier':r['tier'],'startsAt':start,'endsAt':add_months(start,1),'applied':False}
    # Bind authorization to current rights, not the second at which preview ran.
    result['previewToken']=fingerprint({'reward':dict(r),'child':dict(child),'periods':[dict(p)for p in periods(db,child['account_id'])]})
    return result


def apply(db,fid,body):
    p=preview(db,fid,body)
    if p['applied']:return p
    if body.get('previewToken')!=p['previewToken']:raise api.APIError('Quyền học đã thay đổi. Xem lại trước khi áp dụng.',409)
    db.execute('UPDATE family_referral_rewards_v4 SET student_id=?,applied_at=?,starts_at=?,ends_at=? WHERE id=? AND student_id IS NULL AND revoked_at IS NULL',
               (p['childId'],api.stamp(),p['startsAt'],p['endsAt'],p['rewardId']))
    aid=db.execute('SELECT account_id FROM students WHERE id=?',(p['childId'],)).fetchone()[0]
    db.execute('DELETE FROM entitlement_sync_state_v3 WHERE student_id=?',(p['childId'],))
    from .member_entitlements import after_payment
    after_payment(db,aid)
    from datetime import datetime
    local_date=lambda value:datetime.fromisoformat(value.replace('Z','+00:00')).astimezone(api.VN).strftime('%H:%M %d/%m/%Y')
    notice(db,fid,'reward-applied:'+str(p['rewardId']),'Đã áp dụng gói thưởng',
           'Gói 1 tháng '+p['tier']+' đã được áp dụng cho '+p['childName']+'. Thời hạn: '+local_date(p['startsAt'])+' đến '+local_date(p['endsAt'])+' (giờ Việt Nam).')
    return {**p,'applied':True}


def state(db,fid):
    code=db.execute('SELECT code FROM family_referral_codes_v4 WHERE family_id=?',(fid,)).fetchone()
    if not code:
        while True:
            value='5B'+''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789')for _ in range(10))
            if not db.execute('SELECT 1 FROM family_referral_codes_v4 WHERE code=?',(value,)).fetchone():break
        db.execute('INSERT INTO family_referral_codes_v4 VALUES(?,?)',(fid,value));code=(value,)
    link=db.execute('SELECT code FROM family_referral_links_v4 WHERE invitee_id=?',(fid,)).fetchone()
    rewards=[dict(r)for r in db.execute('SELECT r.id,r.tier,r.granted_at,r.student_id,r.applied_at,r.starts_at,r.ends_at,r.revoked_at,s.full_name child_name FROM family_referral_rewards_v4 r LEFT JOIN students s ON s.id=r.student_id WHERE r.inviter_id=? ORDER BY r.id DESC LIMIT 200',(fid,))]
    for r in rewards:r['status']='revoked' if r['revoked_at'] else 'applied' if r['student_id'] else 'available'
    notices=[dict(r)for r in db.execute('SELECT id,title,body,created_at,read_at FROM family_notices_v4 WHERE family_id=? ORDER BY id DESC LIMIT 100',(fid,))]
    first=db.execute('SELECT order_id FROM family_first_subscription_v4 WHERE family_id=?',(fid,)).fetchone()
    return {'code':code[0],'referrerCode':link[0]if link else None,'eligible':eligible(db,fid),'firstSubscriptionOrderId':first[0]if first else None,'rewards':rewards,'notices':notices,
            'unread':db.execute('SELECT count(*) FROM family_notices_v4 WHERE family_id=? AND read_at IS NULL',(fid,)).fetchone()[0]}


def read_notices(db,fid,body):
    ids=body.get('ids')
    if not isinstance(ids,list)or len(ids)>100 or any(type(i)is not int for i in ids):raise api.APIError('Danh sách thông báo không hợp lệ.')
    for identity in ids:
        db.execute('UPDATE family_notices_v4 SET read_at=coalesce(read_at,?) WHERE family_id=? AND id=?',(api.stamp(),fid,identity))


def eligible(db,fid):
    return not db.execute('SELECT 1 FROM family_first_subscription_v4 WHERE family_id=? UNION ALL SELECT 1 FROM family_prior_subscribers_v4 WHERE family_id=?',(fid,fid)).fetchone()
