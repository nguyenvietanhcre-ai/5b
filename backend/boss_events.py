"""Authenticated boss-event adapter; SQLite is authoritative for all hits/XP."""
import hmac
import json
import time
import logging
import threading
import re
from datetime import datetime, timedelta
from . import platform_api as api
from . import boss_core as core, game_claims as claims
from .answers import matches
from .nickname_policy import safe_nickname

BASE='/api/v1/boss'
# Pilot for a small community: one perfect participant can defeat a weekday
# boss; a weekend super boss requires at least two at the 30-question cap.
HP_WEEKDAY=3
HP_WEEKEND=3
TITLES=('Người Phá Sương','Người Gỡ Rối','Bạn Cú Thông Thái',
        'Nhà Thám Hiểm Nấm','Bạn Của Rồng Mây','Vệ Binh Dây Leo','Người Giữ Đảo Sao')

def _decorations(db,student_id,now):
    rows=db.execute('''SELECT boss,MAX(expires_at) expires_at,MAX(awarded_at) awarded_at
        FROM boss_decorations WHERE student_id=? GROUP BY boss''',(student_id,)).fetchall()
    earned={row['boss']:row for row in rows}
    selection=db.execute('SELECT boss FROM boss_decoration_selection WHERE student_id=?',(student_id,)).fetchone()
    result=[]
    for index,boss in enumerate(core.BOSSES):
        row=earned.get(boss)
        result.append({'boss':boss,'title':TITLES[index],'imageIndex':index,
                       'expiresAt':row['expires_at']*1000 if row else None,
                       'active':bool(row and row['expires_at']>now),
                       'selected':bool(row and row['expires_at']>now and selection and selection['boss']==boss)})
    return result

def start_cleanup_worker(database_path, *, frozen=lambda: False, interval_seconds=10):
    """Settle expired events even if no player keeps a browser open."""
    stop=threading.Event()
    def run():
        while not stop.wait(interval_seconds):
            try:
                if frozen():
                    continue
                with api.connect(database_path,True) as db:
                    if not frozen():
                        _settle_due(db,int(time.time()))
            except Exception:
                logging.exception('Could not settle boss events; will retry')
    worker=threading.Thread(target=run,name='boss-settlement',daemon=True)
    worker.start()
    return worker,stop


def _clock(handler):
    return int(getattr(handler.server,'boss_clock',time.time)())


def _minute_slot(timestamp):
    start=timestamp-timestamp%300
    local=datetime.fromtimestamp(start,core.VN)
    ordinal=start//300
    index=ordinal%len(core.BOSSES)
    return {'id':local.strftime('%Y-%m-%d-test%H%M'), 'day':local.date().isoformat(),
            'slot':local.strftime('test%H%M'), 'boss':core.BOSSES[index], 'super':index>=5,
            'opens_at':start, 'closes_at':start+1800}

def _window(now):
    return _minute_slot(now),_minute_slot(now-now%300+300)


def _bank(db, revision=None):
    if revision is None or revision.startswith('sgk-free-'):
        from .sgk_free_bank import boss_questions
        sgk_revision,sgk_bank=boss_questions(db,revision)
        if sgk_revision:return sgk_revision,sgk_bank
    row=db.execute('SELECT revision,payload_json FROM boss_banks WHERE '+('revision=?' if revision else 'active=1'),
                   (revision,) if revision else ()).fetchone()
    if not row:return None,None
    try:
        document=json.loads(row['payload_json'])
        return row['revision'],core.validate_bank(document['questions'])
    except (ValueError,TypeError,KeyError) as error:
        raise api.APIError('Nguồn câu boss không hợp lệ; sự kiện tạm dừng.',503) from error


def _settle_due(db,now):
    rows=db.execute("SELECT id FROM boss_events WHERE settled=0 AND (status='defeated' OR closes_at<=?)",(now,)).fetchall()
    for row in rows:
        core.settle(db,row['id'],now)
        for claim in db.execute("SELECT * FROM game_claims WHERE game='boss' AND room_id=?",(row['id'],)).fetchall():
            claims._close(db,claim,'finished')


def _view(db,event,student_id,bank,now):
    record=db.execute('SELECT * FROM boss_events WHERE id=?',(event['id'],)).fetchone()
    if not record:return None
    member=db.execute('SELECT * FROM boss_members WHERE event_id=? AND student_id=?',(event['id'],student_id)).fetchone()
    claim=claims._row(db,student_id)
    playing=bool(claim and claim['game']=='boss' and claim['room_id']==event['id'])
    question=core.issue(db,event['id'],student_id,bank,now) if member and playing and record['status']=='open' else None
    if member:
        member=db.execute('SELECT * FROM boss_members WHERE event_id=? AND student_id=?',(event['id'],student_id)).fetchone()
    if member and playing:db.execute('UPDATE boss_members SET last_seen=? WHERE event_id=? AND student_id=?',(now,event['id'],student_id))
    players=db.execute('''SELECT s.id, s.full_name, m.name mascot, c.xp FROM boss_members b
      JOIN students s ON s.id=b.student_id JOIN student_companions c ON c.student_id=s.id
      JOIN mascots m ON m.id=c.mascot_id JOIN game_claims g ON g.student_id=b.student_id AND g.game='boss' AND g.room_id=b.event_id WHERE b.event_id=? AND b.last_seen>=?
      ORDER BY b.last_seen DESC,b.student_id LIMIT 6''',(event['id'],now-30)).fetchall()
    count=db.execute("SELECT count(*) FROM boss_members b JOIN game_claims g ON g.student_id=b.student_id AND g.game='boss' AND g.room_id=b.event_id WHERE b.event_id=? AND b.last_seen>=?",(event['id'],now-30)).fetchone()[0]
    reward=db.execute('SELECT COALESCE(SUM(xp),0) FROM boss_rewards WHERE event_id=? AND student_id=?',(event['id'],student_id)).fetchone()[0]
    ranking=db.execute('''SELECT b.student_id,s.full_name,b.correct,b.answer_seconds FROM boss_members b JOIN students s ON s.id=b.student_id WHERE b.event_id=? AND b.submitted>0 ORDER BY b.correct DESC,b.answer_seconds ASC,b.student_id ASC LIMIT 50''',(event['id'],)).fetchall()
    grade_rank=None
    if member and member['submitted'] and member['correct']>0:
        grade_rank=1+db.execute('''SELECT count(*) FROM boss_members WHERE event_id=? AND grade=? AND submitted>0 AND
          (correct>? OR (correct=? AND answer_seconds<?) OR (correct=? AND answer_seconds=? AND student_id<?))''',
          (event['id'],member['grade'],member['correct'],member['correct'],member['answer_seconds'],member['correct'],member['answer_seconds'],student_id)).fetchone()[0]
    return {'id':record['id'],'boss':record['boss'],'status':record['status'],'hp':record['hp'],'maxHp':record['max_hp'],
            'leaderboard':[{'name':safe_nickname(p['full_name']),'damage':p['correct'],'seconds':p['answer_seconds'],'mine':p['student_id']==student_id} for p in ranking],
            'closesAt':record['closes_at']*1000,'question':core.public_question(question),
            'questionStartsAt':member['current_issued']*1000 if member and member['current_issued'] and question else None,
            'questionDeadline':(member['current_issued']+60)*1000 if member and member['current_issued'] and question else None,
            'feedbackCorrect':(lambda row: bool(row['correct']) if row else None)(db.execute('SELECT correct FROM boss_answers WHERE event_id=? AND student_id=? ORDER BY rowid DESC LIMIT 1',(event['id'],student_id)).fetchone()) if member and question and member['current_issued']>now else None,
            'issued':member['issued'] if member else 0,'submitted':member['submitted'] if member else 0,'contribution':member['correct'] if member else 0,
            'playersOnline':count,'players':[{'name':safe_nickname(p['full_name']),'mascot':api.mascot_code(p['mascot']),'xp':p['xp'],'mine':p['id']==student_id} for p in players],
            'rewardXp':reward,'joined':playing,'participated':bool(member),'gradeRank':grade_rank,
            'grade':member['grade'] if member else None,'finalBlow':record['final_student']==student_id}


def dispatch(handler,method,path,body):
    if body is not None and not isinstance(body,dict):
        raise api.APIError('Dữ liệu yêu cầu không hợp lệ.')
    body=body or {};now=_clock(handler)
    with api.connect(handler.server.database_path,True) as db:
        session=api.read_session(handler,db)
        if not session:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
        if method=='POST' and (not api.same_origin(handler) or not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''),session['csrf_token'])):
            raise api.APIError('Phiên đăng nhập cần được tải lại.',403)
        from .system_settings import require_feature
        if not path.startswith(BASE+'/decorations'):
            require_feature(db,'arena_open')
        _settle_due(db,now)
        if path==BASE+'/decorations' and method=='GET':
            return {'items':_decorations(db,session['student_id'],now),'serverTime':now*1000},200
        if path==BASE+'/decorations/select' and method=='POST':
            boss=body.get('boss')
            if boss is None:
                db.execute('DELETE FROM boss_decoration_selection WHERE student_id=?',(session['student_id'],))
            else:
                if not isinstance(boss,str) or boss not in core.BOSSES:
                    raise api.APIError('Huy hiệu không hợp lệ.')
                available=db.execute('SELECT 1 FROM boss_decorations WHERE student_id=? AND boss=? AND expires_at>? LIMIT 1',
                                     (session['student_id'],boss,now)).fetchone()
                if not available:raise api.APIError('Huy hiệu chưa có hoặc đã hết hạn.',409)
                db.execute('''INSERT INTO boss_decoration_selection(student_id,boss,selected_at) VALUES (?,?,?)
                    ON CONFLICT(student_id) DO UPDATE SET boss=excluded.boss,selected_at=excluded.selected_at''',
                    (session['student_id'],boss,now))
            return {'items':_decorations(db,session['student_id'],now),'serverTime':now*1000},200
        grade=api.grade_for_student(db,session['student_id'],session['birth_year'])
        active,next_window=_window(now);revision,bank=_bank(db)
        if active:
            scheduled=db.execute('SELECT * FROM boss_events WHERE id=?',(active['id'],)).fetchone()
            if scheduled:
                active=dict(scheduled);active['super']=active['boss'] in core.BOSSES[5:]
        current_claim=claims._row(db,session['student_id'])
        if current_claim and current_claim['game']=='boss':
            ongoing=db.execute("SELECT * FROM boss_events WHERE id=? AND status='open' AND closes_at>?",(current_claim['room_id'],now)).fetchone()
            if ongoing: active=dict(ongoing);active['super']=active['boss'] in core.BOSSES[5:]
        ready=bool(bank and sum(q['grade']==grade for q in bank)>=core.MAX_QUESTIONS)
        if method=='GET' and path==BASE+'/state':
            event=None;recent=None
            if active:
                existing=db.execute('SELECT bank_revision FROM boss_events WHERE id=?',(active['id'],)).fetchone()
                if existing:
                    _,pinned=_bank(db,existing['bank_revision'])
                    ready=bool(pinned and sum(q['grade']==grade for q in pinned)>=core.MAX_QUESTIONS)
                    event=_view(db,active,session['student_id'],pinned,now)
            if True:
                latest=db.execute('''SELECT e.* FROM boss_events e JOIN boss_members m ON m.event_id=e.id
                    WHERE m.student_id=? AND e.settled=1 ORDER BY e.opens_at DESC LIMIT 1''',
                    (session['student_id'],)).fetchone()
                if latest:
                    _,pinned=_bank(db,latest['bank_revision'])
                    recent=_view(db,dict(latest),session['student_id'],pinned,now)
            return {'curriculumWeek':api.academic()[1],'serverTime':now*1000,'current':active,'next':next_window,'sourceReady':ready,'event':event,
                    'recent':recent,
                    'reason':'' if ready else 'Boss đang chờ nguồn câu hỏi phù hợp.',
                    'gameClaim':claims.public(handler,db,claims.current(handler,db,session))},200
        if method=='POST' and path==BASE+'/join':
            if not active:raise api.APIError('Boss chưa mở trong khung giờ này.',409)
            existing=db.execute('SELECT bank_revision FROM boss_events WHERE id=?',(active['id'],)).fetchone()
            if existing:revision,bank=_bank(db,existing['bank_revision'])
            if not bank or sum(q['grade']==grade for q in bank)<core.MAX_QUESTIONS:
                raise api.APIError('Chưa có đủ câu hỏi phù hợp cho lượt chơi.',503)
            nonce,sig,replay=claims.begin(handler,db,session,'boss','join',body)
            if replay:return replay,200
            event=core.ensure_event(db,active,HP_WEEKEND if active['super'] else HP_WEEKDAY,revision)
            try:core.join(db,event['id'],session['student_id'],grade,now)
            except ValueError as error:raise api.APIError(str(error),409) from error
            row=claims.bind(handler,db,session,'boss','human',event['id'],claims.pool(handler,db,'boss'),
                            {'resumeUrl':'/dau-tri/?game=boss&room='+event['id']},event['closes_at']*1000)
            result={'event':_view(db,active,session['student_id'],bank,now)}
            return claims.remember(handler,db,session,nonce,sig,row,result),200
        if method=='POST' and path==BASE+'/answer':
            event_id=body.get('eventId')
            request_id=body.get('requestKey')
            if (not isinstance(event_id,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}-(?:sang|toi|test\d{4})',event_id)
                or not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{8,100}',request_id)):
                raise api.APIError('Mã sự kiện hoặc yêu cầu không hợp lệ.')
            row=claims._row(db,session['student_id'])
            valid_claim=bool(row and row['game']=='boss' and row['room_id']==event_id and body.get('claimId')==row['claim_id'])
            prior=db.execute('SELECT 1 FROM boss_answers WHERE event_id=? AND student_id=? AND request_id=?',
                             (event_id,session['student_id'],request_id)).fetchone()
            if not valid_claim and not prior:
                raise api.APIError('Phiên chơi đã thay đổi. Hãy tải lại.',409)
            record=db.execute('SELECT * FROM boss_events WHERE id=?',(event_id,)).fetchone()
            if not record:raise api.APIError('Không tìm thấy sự kiện.',404)
            _,bank=_bank(db,record['bank_revision'])
            if not bank:raise api.APIError('Nguồn câu của sự kiện hiện không sẵn sàng.',503)
            now=_clock(handler)
            try:
                result=core.answer(db,event_id,session['student_id'],body.get('requestKey'),body.get('questionId'),body.get('answer'),now,matches)
                result['nextQuestion']=core.public_question(core.issue(db,event_id,session['student_id'],bank,now)) if valid_claim else None
            except ValueError as error:raise api.APIError(str(error),409) from error
            _settle_due(db,now)
            latest=db.execute('SELECT * FROM boss_events WHERE id=?',(event_id,)).fetchone()
            view=_view(db,dict(latest),session['student_id'],bank,now)
            game_claim=claims.public(handler,db,claims._row(db,session['student_id']))
            present=_clock(handler)
            if valid_claim and result['nextQuestion'] and not result['replayed']:
                starts=present+3
                db.execute('UPDATE boss_members SET current_issued=? WHERE event_id=? AND student_id=? AND current_id=?',
                           (starts,event_id,session['student_id'],result['nextQuestion']['id']))
                view.update(questionStartsAt=starts*1000,questionDeadline=(starts+60)*1000,feedbackCorrect=result['correct'])
            return {'serverTime':present*1000,'answer':result,'event':view,'gameClaim':game_claim},200
        raise api.APIError('Đường dẫn boss không tồn tại.',404)
