"""Student-only personal aggregates and first confirmed paid referral policy."""
import json
from datetime import datetime, timedelta
from . import platform_api as api

POLICY = 'child-first-paid-v1'

def first_paid(db, aid):
    return not db.execute('SELECT 1 FROM vip_purchases WHERE account_id=? LIMIT 1',(aid,)).fetchone() and not db.execute("SELECT 1 FROM payment_orders WHERE account_id=? AND status='paid' AND kind='vip' AND purchase_type='subscription' LIMIT 1",(aid,)).fetchone() and not db.execute('SELECT 1 FROM account_referrals WHERE invitee_account_id=?',(aid,)).fetchone()

def referral(db, session, body):
    # Retired program: old attribution and granted periods remain archival data.
    if body.get('referralCode') or body.get('inviteCode'):
        raise api.APIError('Chức năng này đã ngừng sử dụng.', 410)
    return {'referralEligible':False,'referralPolicy':None,'referralCode':'','referrer':None}

def pin_order(db, session, body, create):
    referral(db,session,body)
    return create(db,session,body)


def bonus_tier(db, aid):
    from .family_referrals import periods
    rewards=[r['tier'] for r in periods(db,aid) if r['starts_at']<=api.stamp()<r['ends_at']]
    if 'VIP+' in rewards:return 'VIP+'
    rows=db.execute('SELECT tier FROM child_referral_periods WHERE account_id=? AND starts_at<=? AND ends_at>?',(aid,api.stamp(),api.stamp())).fetchall()
    return 'VIP+' if any(r[0]=='VIP+' for r in rows) else 'VIP' if rows or rewards else None

def effective_dates(db, aid):
    account=db.execute('SELECT vip_expires_at,vip_plus_expires_at FROM accounts WHERE id=?',(aid,)).fetchone()
    result=dict(account)
    for row in db.execute('SELECT tier,max(ends_at) expiry FROM child_referral_periods WHERE account_id=? AND starts_at<=? AND ends_at>? GROUP BY tier',(aid,api.stamp(),api.stamp())):
        column='vip_plus_expires_at' if row['tier']=='VIP+' else 'vip_expires_at'
        result[column]=max(result[column] or '',row['expiry'])
    from .family_referrals import periods
    for reward in periods(db,aid):
        if reward['starts_at']<=api.stamp()<reward['ends_at']:
            column='vip_plus_expires_at' if reward['tier']=='VIP+' else 'vip_expires_at'
            result[column]=max(result[column] or '',reward['ends_at'])
    # Technical pilot wallet needs base paid capability for either paid tier.
    result['vip_expires_at']=max(result['vip_expires_at'] or '',result['vip_plus_expires_at'] or '') or None
    return result

def activate_held(db, aid):
    if db.execute('SELECT 1 FROM access_entitlements WHERE account_id=? AND starts_at<=? AND (ends_at IS NULL OR ends_at>?)',(aid,api.stamp(),api.stamp())).fetchone():return
    account=db.execute('SELECT * FROM accounts WHERE id=?',(aid,)).fetchone()
    for row in db.execute('SELECT * FROM child_referral_periods WHERE account_id=? AND starts_at IS NULL ORDER BY order_id',(aid,)).fetchall():
        previous=db.execute('SELECT max(ends_at) FROM child_referral_periods WHERE account_id=? AND (tier=? OR ?=\'VIP\')',(aid,row['tier'],row['tier'])).fetchone()[0]
        anchor=max(api.stamp(),account['vip_plus_expires_at'] or '',account['vip_expires_at'] or '' if row['tier']=='VIP' else '',previous or '')
        end=api.stamp(datetime.fromisoformat(anchor.replace('Z','+00:00'))+timedelta(days=7))
        db.execute('UPDATE child_referral_periods SET starts_at=?,ends_at=? WHERE order_id=?',(anchor,end,row['order_id']))
        if row['tier']=='VIP+':shift_vip(db,aid,end)

def shift_vip(db, aid, plus_end):
    """Preserve only unconsumed lower-tier bonus seconds, behind higher access."""
    shift_tier(db,aid,'VIP',plus_end)

def shift_tier(db, aid, tier, paid_end):
    anchor=max(api.stamp(),paid_end or api.stamp())
    for row in db.execute("SELECT * FROM child_referral_periods WHERE account_id=? AND tier=? AND ends_at>? ORDER BY starts_at,order_id",(aid,tier,api.stamp())).fetchall():
        if row['starts_at']>=anchor:
            anchor=max(anchor,row['ends_at']);continue
        remaining=(datetime.fromisoformat(row['ends_at'].replace('Z','+00:00'))-datetime.fromisoformat(max(row['starts_at'],api.stamp()).replace('Z','+00:00'))).total_seconds()
        end=api.stamp(datetime.fromisoformat(anchor.replace('Z','+00:00'))+timedelta(seconds=remaining))
        db.execute('UPDATE child_referral_periods SET starts_at=?,ends_at=? WHERE order_id=?',(anchor,end,row['order_id']))
        anchor=end

def preserve_after_purchase(db, aid, tier):
    account=db.execute('SELECT vip_expires_at,vip_plus_expires_at FROM accounts WHERE id=?',(aid,)).fetchone()
    if tier=='VIP+':shift_tier(db,aid,'VIP+',account['vip_plus_expires_at'])
    plus_bonus=db.execute("SELECT max(ends_at) FROM child_referral_periods WHERE account_id=? AND tier='VIP+'",(aid,)).fetchone()[0]
    shift_vip(db,aid,max(account['vip_expires_at'] or '',account['vip_plus_expires_at'] or '',plus_bonus or '',api.stamp()))

def settle_referral(db, order):
    # A pre-retirement pending order still grants its paid product, no new bonus.
    return None


def summary(db, session, provider=None):
    sid=session['student_id']
    def study(store, identity):
        return {'completedLessons':store.execute('SELECT count(*) FROM lesson_progress WHERE student_id=?',(identity,)).fetchone()[0],
                'submittedExams':store.execute("SELECT count(*) FROM exam_attempts WHERE student_id=? AND status='submitted'",(identity,)).fetchone()[0],
                'answeredQuestions':store.execute("SELECT count(*) FROM exam_answers a JOIN exam_attempts e ON e.id=a.attempt_id WHERE e.student_id=? AND e.status='submitted' AND trim(COALESCE(json_extract(a.response_json,'$.answer'),''))<>''",(identity,)).fetchone()[0]}
    counts=study(db,sid)
    if provider:
        with api.connect(provider.path) as pilot:
            mapped=pilot.execute('SELECT pilot_student_id FROM local_principals WHERE main_student_id=?',(sid,)).fetchone()
            if mapped:
                for key,value in study(pilot,mapped[0]).items():counts[key]+=value
                from .study_retake import exists
                if exists(pilot,'knowledge_checks'):
                    completed={(row[0],row[1]) for row in pilot.execute('SELECT DISTINCT lesson_key,lesson_revision FROM knowledge_checks WHERE student_id=?',(mapped[0],))}
                    if exists(pilot,'study_knowledge_completions'):
                        completed.update((row[0],row[1]) for row in pilot.execute('SELECT lesson_key,lesson_revision FROM study_knowledge_completions WHERE student_id=?',(mapped[0],)))
                    counts['completedLessons']+=len(completed)
    games={'wins':0,'losses':0,'draws':0,'total':0}
    for row in db.execute("SELECT p.outcome,count(*) n FROM duel_players p JOIN duels d ON d.id=p.duel_id WHERE p.student_id=? AND d.status='completed' GROUP BY p.outcome",(sid,)):
        key={'win':'wins','lose':'losses','draw':'draws'}.get(row['outcome'])
        if key:games[key]+=row['n']
    for row in db.execute("SELECT payload_json FROM group_game_rooms WHERE status='finished' AND mode IN ('capture_flag','animal_race')"):
        room=json.loads(row[0]);player=next((p for p in room.get('players',[]) if p.get('studentId')==sid),None)
        if player:
            key='wins' if room.get('winnerId')==sid else 'losses' if room.get('winnerId') is not None or player.get('forfeited') else 'draws'
            games[key]+=1
    games['total']=sum(games[k] for k in ('wins','losses','draws'))
    from .study_retake import continuation
    return {'continueStudy':continuation(db,session,provider),'study':counts,'games':games}

def safe_notices(db, session, read_ids=None):
    from .learning_update import membership
    if membership(db,session)!='SVip':
        return {'rows':[],'unreadCount':0,'total':0}
    rows=[dict(r) for r in db.execute("SELECT n.id,a.title,n.created_at createdAt,n.read_at readAt FROM class_notices n JOIN class_assignments a ON a.id=n.source_id JOIN class_sessions cs ON cs.id=a.session_id AND cs.class_id=n.class_id JOIN online_classes c ON c.id=n.class_id JOIN class_enrollments e ON e.class_id=n.class_id AND e.student_id=n.student_id WHERE n.student_id=? AND n.section='assignments' AND e.left_at IS NULL AND c.status='active' ORDER BY n.id DESC LIMIT 100",(session['student_id'],))]
    if read_ids is not None:
        if not isinstance(read_ids,list) or len(read_ids)>100 or any(type(i) is not int for i in read_ids):
            raise api.APIError('Danh sách thông báo không hợp lệ.')
        allowed={r['id'] for r in rows}
        if any(i not in allowed for i in read_ids):
            raise api.APIError('Thông báo không thuộc nội dung học tập của con.',403)
        for identity in read_ids:
            db.execute("UPDATE class_notices SET read_at=coalesce(read_at,?) WHERE id=? AND student_id=? AND section='assignments'",(api.stamp(),identity,session['student_id']))
        for row in rows:
            if row['id'] in read_ids:row['readAt']=row['readAt'] or api.stamp()
    for row in rows:
        row.update(kind='learning_assignment',body='Con có bài tập lớp học được giao.',senderName='5BMath',senderRole='system')
    return {'rows':rows,'unreadCount':sum(not r['readAt'] for r in rows),'total':len(rows)}
