"""Admin-only balance adjustments; the caller owns authorization and transaction."""
import hashlib,hmac,json,re
from . import platform_api as api,member_entitlements as wallets,entitlement_ledger as ledger,signup_trials
from .entitlement_reconciliation import needs_sync

KINDS={'question_advanced':'Câu Nâng cao','question_thinking':'Câu Tư duy','exam_general':'Đề chung','exam_school':'Đề theo trường'}
TRIAL_MARKER=':admin-wallet-v1'

def student(db,account_id):
    row=db.execute('SELECT a.id,a.revision,a.deleted_at,s.id student_id FROM accounts a JOIN students s ON s.account_id=a.id WHERE a.id=?',(account_id,)).fetchone()
    if not row:raise api.APIError('Không tìm thấy học sinh.',404)
    if row['deleted_at']:raise api.APIError('Khôi phục học sinh trước khi sửa ví.',409)
    return row

def state(db,account_id):
    owner=student(db,account_id);sid=owner['student_id'];at=api.stamp()
    grants=[dict(r)for r in db.execute("SELECT id,kind,remaining,starts_at,ends_at FROM entitlements WHERE student_id=? AND kind IN ('question_advanced','question_thinking','exam_general','exam_school') AND starts_at<=? AND(ends_at IS NULL OR ends_at>?) ORDER BY ends_at IS NULL,ends_at,id",(sid,at,at))]
    if any(r['remaining']<0 for r in grants):raise api.APIError('Số dư cần được đối soát.',503)
    balances={kind:sum(r['remaining']for r in grants if r['kind']==kind)for kind in KINDS}
    trial=signup_trials.snapshot(db,sid)
    trial_row=None
    if trial:
        trial_row=dict(db.execute('SELECT family_id,starts_at,ends_at,policy_version FROM family_signup_trials_v1 WHERE student_id=?',(sid,)).fetchone())
        balances={kind:trial['balances'][kind]['remaining']for kind in KINDS}
    digest=json.dumps([sid,owner['revision'],grants,trial_row,balances],sort_keys=True,separators=(',',':'))
    return {'studentId':sid,'accountRevision':owner['revision'],'balances':balances,'token':hashlib.sha256(digest.encode()).hexdigest(),
            'trial':bool(trial),'expiresAt':trial_row['ends_at']if trial_row else None,'refreshRequired':needs_sync(db,sid),
            '_grants':grants,'_trial':trial_row}

def public(data):return {k:v for k,v in data.items()if not k.startswith('_')}

def preview(db,account_id,body=None):
    row=student(db,account_id)
    if body is not None:
        if set(body)!={'revision'}or type(body['revision'])is not int or body['revision']!=row['revision']:raise api.APIError('Hồ sơ vừa thay đổi. Tải lại danh sách học sinh.',409)
        if needs_sync(db,row['student_id']):wallets.sync(db,row['student_id'])
    return public(state(db,account_id))

def prepare(db,account_id,value):
    if not isinstance(value,dict)or set(value)!={'token','requestKey','balances'}:raise api.APIError('Thông tin sửa ví không hợp lệ.')
    changes=value['balances']
    if not isinstance(changes,dict)or not changes or set(changes)-KINDS.keys():raise api.APIError('Chọn đúng ví cần sửa.')
    if any(type(v)is not int or not 0<=v<=1_000_000_000 for v in changes.values()):raise api.APIError('Số dư ví cần là số nguyên từ 0 đến 1.000.000.000.')
    if not isinstance(value['requestKey'],str)or not re.fullmatch('[a-f0-9]{32}',value['requestKey']):raise api.APIError('Mã điều chỉnh ví không hợp lệ.')
    current=state(db,account_id)
    if not isinstance(value['token'],str)or not hmac.compare_digest(value['token'],current['token'])or current['refreshRequired']:
        raise api.APIError('Số dư hoặc kỳ ví vừa thay đổi. Mở lại hồ sơ trước khi lưu.',409)
    if db.execute('SELECT 1 FROM admin_wallet_edits_v1 WHERE student_id=? AND request_key=? LIMIT 1',(current['studentId'],value['requestKey'])).fetchone():
        raise api.APIError('Điều chỉnh này đã được lưu. Mở lại hồ sơ để kiểm tra.',409)
    return value

def apply(db,user,account_id,value):
    sid=student(db,account_id)['student_id']
    if needs_sync(db,sid):wallets.sync(db,sid)
    current=state(db,account_id);trial=current['_trial'];key=value['requestKey'];at=api.stamp();summaries=[]
    for kind,target in value['balances'].items():
        before=current['balances'][kind];delta=target-before
        if not delta:continue
        if not trial:
            if delta>0:ledger.grant(db,sid,kind,'staff-wallet:'+str(user['id'])+':'+key,delta,at)
            else:
                remaining=-delta
                for row in current['_grants']:
                    if row['kind']!=kind or row['remaining']<=0:continue
                    amount=min(remaining,row['remaining'])
                    db.execute('INSERT INTO entitlement_revocations_v4(grant_id,event_key,quantity,created_at)VALUES(?,?,?,?)',(row['id'],'staff-wallet:'+key,amount,at))
                    remaining-=amount
                    if not remaining:break
                if remaining:raise api.APIError('Số dư vừa thay đổi. Mở lại hồ sơ.',409)
        db.execute('INSERT INTO admin_wallet_edits_v1(student_id,staff_id,request_key,kind,delta,before_quantity,after_quantity,trial_family_id,trial_starts_at,trial_ends_at,created_at)VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                   (sid,user['id'],key,kind,delta,before,target,trial['family_id']if trial else None,trial['starts_at']if trial else None,trial['ends_at']if trial else None,at))
        summaries.append(KINDS[kind]+': '+str(before)+' → '+str(target))
    if trial and summaries and not trial['policy_version'].endswith(TRIAL_MARKER):
        db.execute('UPDATE family_signup_trials_v1 SET policy_version=policy_version||? WHERE family_id=?',(TRIAL_MARKER,trial['family_id']))
    return summaries
