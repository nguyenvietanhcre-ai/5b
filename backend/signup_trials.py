"""One registration offer, bound to the first child and an explicit separate bank."""
from .schema_capabilities import schema_probe
import json
from datetime import datetime,timedelta
from . import platform_api as api

ALLOWANCES={'question_advanced':5,'question_thinking':3,'exam_general':1,'exam_school':1}
POLICY='family-signup-vip-plus-20261213-v1'

def installed(db):
    return bool(schema_probe(db,'family_signup_trials_v1').fetchone())

def register(db,family_id):
    if not installed(db):return
    row=db.execute('SELECT created_at FROM family_accounts WHERE id=?',(family_id,)).fetchone()
    if not row:return
    start=row[0];end=api.stamp(datetime.fromisoformat(start.replace('Z','+00:00'))+timedelta(days=7))
    db.execute('INSERT OR IGNORE INTO family_signup_trials_v1 VALUES(?,NULL,?,?,?,?,?)',(family_id,start,end,api.packed(ALLOWANCES),POLICY,api.stamp()))

def bind_first_child(db,family_id,student_id):
    if not installed(db):return
    first=db.execute('SELECT student_id FROM family_children WHERE family_id=?ORDER BY created_at,student_id LIMIT 1',(family_id,)).fetchone()
    if first and first[0]==student_id:
        db.execute('UPDATE family_signup_trials_v1 SET student_id=?WHERE family_id=?AND student_id IS NULL',(student_id,family_id))

def current(db,student_id):
    if not student_id or not installed(db):return None
    row=db.execute('SELECT t.* FROM family_signup_trials_v1 t JOIN students s ON s.id=t.student_id JOIN accounts a ON a.id=s.account_id WHERE t.student_id=?AND t.starts_at<=?AND t.ends_at>?AND s.status=\'active\'AND a.status=\'active\'',(student_id,api.stamp(),api.stamp())).fetchone()
    if not row:return None
    account=db.execute('SELECT a.id,a.vip_expires_at,a.vip_plus_expires_at FROM accounts a JOIN students s ON s.account_id=a.id WHERE s.id=?',(student_id,)).fetchone()
    if any(value and value>api.stamp()for value in account[1:]):return None
    if db.execute('SELECT 1 FROM access_entitlements WHERE account_id=?AND starts_at<=?AND(ends_at IS NULL OR ends_at>?)',(account[0],api.stamp(),api.stamp())).fetchone():return None
    from .family_personal import bonus_tier
    if bonus_tier(db,account[0]) in ('VIP','VIP+'):return None
    return row

def by_account(db,account_id):
    student=db.execute('SELECT id FROM students WHERE account_id=?',(account_id,)).fetchone()
    return current(db,student[0]) if student else None

def snapshot(db,student_id):
    row=current(db,student_id)
    if not row:return None
    caps=json.loads(row['allowances_json']);used=dict(db.execute('SELECT kind,sum(quantity)FROM signup_trial_issues_v1 WHERE family_id=?GROUP BY kind',(row['family_id'],)))
    if schema_probe(db,'question_feedback_notices_v1').fetchone():
        for kind,count in db.execute('SELECT wallet_kind,count(*)FROM question_feedback_notices_v1 WHERE student_id=?AND refund_source=?AND claimed_at IS NOT NULL GROUP BY wallet_kind',(student_id,'trial:'+str(row['family_id']))):used[kind]=max(0,used.get(kind,0)-count)
    return {'active':True,'tier':'VIP+','startsAt':row['starts_at'],'endsAt':row['ends_at'],'sourceScope':'signup-trial-only','policyVersion':row['policy_version'],'balances':{kind:{'granted':count,'used':used.get(kind,0),'remaining':max(0,count-used.get(kind,0))}for kind,count in caps.items()}}


def snapshots(db,children,*,base_memberships=None):
    children=list(children);result={c['student_id']:None for c in children}
    if not children or not installed(db):return result
    from .learning_update import memberships
    base=base_memberships if base_memberships is not None else memberships(db,children,include_trial=False)
    ids=api.packed([c['student_id']for c in children if base[c['account_id']]=='Free'])
    rows=list(db.execute("SELECT t.* FROM family_signup_trials_v1 t JOIN students s ON s.id=t.student_id JOIN accounts a ON a.id=s.account_id WHERE t.student_id IN(SELECT value FROM json_each(?))AND t.starts_at<=?AND t.ends_at>?AND s.status='active'AND a.status='active'",(ids,api.stamp(),api.stamp())))
    if not rows:return result
    used={(r[0],r[1]):r[2]for r in db.execute('SELECT family_id,kind,sum(quantity)FROM signup_trial_issues_v1 WHERE family_id IN(SELECT value FROM json_each(?))GROUP BY family_id,kind',(api.packed([r['family_id']for r in rows]),))}
    refunds={}
    if schema_probe(db,'question_feedback_notices_v1').fetchone():refunds={(r[0],r[1],r[2]):r[3]for r in db.execute('SELECT student_id,wallet_kind,refund_source,count(*)FROM question_feedback_notices_v1 WHERE student_id IN(SELECT value FROM json_each(?))AND claimed_at IS NOT NULL GROUP BY student_id,wallet_kind,refund_source',(ids,))}
    for r in rows:
        caps=json.loads(r['allowances_json']);balances={}
        for kind,count in caps.items():
            spent=max(0,used.get((r['family_id'],kind),0)-refunds.get((r['student_id'],kind,'trial:'+str(r['family_id'])),0))
            balances[kind]={'granted':count,'used':spent,'remaining':max(0,count-spent)}
        result[r['student_id']]={'active':True,'tier':'VIP+','startsAt':r['starts_at'],'endsAt':r['ends_at'],'sourceScope':'signup-trial-only','policyVersion':r['policy_version'],'balances':balances}
    return result

def pool(db,student_id,grade,kind,school='',level=None,topic=''):
    if not current(db,student_id)or kind not in ALLOWANCES:return []
    if kind=='exam_school':
        from .practice_schools import find
        item=find(school)
        if not item:return []
    from .question_access import version,digest
    records=db.execute("SELECT b.version_id,b.content_sha256 FROM signup_trial_bank_v1 b JOIN question_versions v ON v.id=b.version_id JOIN questions q ON q.id=v.question_id WHERE b.grade=?AND q.grade_id=?AND b.kind=?AND b.school_slug=?AND b.approved=1 AND v.status='published'AND NOT EXISTS(SELECT 1 FROM question_withdrawals_v1 w WHERE(w.source_kind='native'AND w.source_key=CAST(v.id AS TEXT))OR(w.source_kind='core'AND w.source_key=CAST(q.id AS TEXT)))",(grade,grade,kind,school)).fetchall()
    if kind=='exam_school':
        records=db.execute("SELECT b.version_id,b.content_sha256 FROM signup_trial_bank_v1 b JOIN question_versions v ON v.id=b.version_id JOIN questions q ON q.id=v.question_id WHERE b.grade=?AND q.grade_id=?AND b.kind=?AND b.school_slug IN(?,?,?)AND b.approved=1 AND v.status='published'AND NOT EXISTS(SELECT 1 FROM question_withdrawals_v1 w WHERE(w.source_kind='native'AND w.source_key=CAST(v.id AS TEXT))OR(w.source_kind='core'AND w.source_key=CAST(q.id AS TEXT)))",(grade,grade,kind,*item[:3])).fetchall()
    from .question_access import versions
    selected=versions(db,(row[0]for row in records))if records else{}
    result=[row[0]for row in records if digest(selected[row[0]])==row[1]]
    if topic.startswith(('group:','native:')):
        from .practice_topics import matches
        records={r[0]:r[1]for r in db.execute('SELECT v.id,t.client_key FROM json_each(?) selected JOIN question_versions v ON v.id=selected.value JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id',(json.dumps(result),))}
        result=[vid for vid in result if matches(grade,topic,records.get(vid,''))];topic=''
    if level or topic:
        matched={r[0]for r in db.execute("SELECT v.id FROM question_versions v JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id WHERE v.id IN(SELECT value FROM json_each(?))AND(?IS NULL OR EXISTS(SELECT 1 FROM member_bank_levels_v1 m WHERE m.version_id=v.id AND m.practice_level=?))AND(?=''OR t.client_key=?)",(json.dumps(result),level or None,level,topic,topic))}
        result=[vid for vid in result if vid in matched]
    return result

def prior(db,student_id,kind,key,criteria):
    if not installed(db):return None
    row=db.execute('SELECT criteria_json,exam_id FROM signup_trial_issues_v1 WHERE student_id=?AND kind=?AND request_key=?',(student_id,kind,key)).fetchone()
    if row and row[0]!=criteria:raise api.APIError('Mã yêu cầu đã dùng cho lựa chọn khác.',409)
    return row[1] if row else None

def check(db,student_id,kind,quantity):
    data=snapshot(db,student_id)
    if not data or kind not in ALLOWANCES:raise api.APIError('Ưu đãi tài khoản mới đã hết hiệu lực.',403)
    if data['balances'][kind]['remaining']<quantity:raise api.APIError('Đã hết số lượt tặng của ưu đãi tài khoản mới.',402)
    return current(db,student_id)

def issue(db,student_id,kind,key,criteria,exam_id,quantity):
    row=check(db,student_id,kind,quantity)
    db.execute('INSERT INTO signup_trial_issues_v1(family_id,student_id,kind,request_key,criteria_json,exam_id,quantity,created_at)VALUES(?,?,?,?,?,?,?,?)',(row['family_id'],student_id,kind,key,criteria,exam_id,quantity,api.stamp()))


def inventory(db,sid,grade):
    from .sgk_free_bank import catalogue as sgk_catalogue
    values={'sgk':sgk_catalogue(db,grade),'advancedTopics':[],'levelCounts':{},'schools':[],'sourceCounts':{'exam_general':len(pool(db,sid,grade,'exam_general'))}}
    for level,kind in (('+1','question_advanced'),('+2','question_advanced'),('+3','question_thinking'),('+3+','question_thinking')):
        # Unlabelled imported trial questions belong to the first band of each kind.
        count=len(pool(db,sid,grade,kind)) if level in ('+1','+3') else 0
        values['levelCounts'][level]={'count':count,'topics':{}}
    if grade==5:
        for (school,) in db.execute("SELECT DISTINCT school_slug FROM signup_trial_bank_v1 WHERE kind='exam_school' AND grade=? AND approved=1",(grade,)):
            from .practice_schools import find
            if not find(school):continue
            count=len(pool(db,sid,grade,'exam_school',school))
            values['schools'].append({'id':school,'name':school,'years':[],'availability':{},'simulationAvailable':count>=10})
    from .practice_schools import project
    values['schools']=project(values['schools'])
    return values
