"""Authenticated boss-event adapter; SQLite is authoritative for all hits/XP."""
import hmac
import json
import time
import logging
import threading
import re
from datetime import datetime, timedelta
from . import platform_api as api
from . import boss_core as core, game_claims as claims, boss_decks, game_presence
from .answers import matches
from .nickname_policy import safe_nickname

BASE='/api/v1/boss'
# Pilot for a small community: one perfect participant can defeat a weekday
# boss; a weekend super boss requires at least two at the 30-question cap.
HP_WEEKDAY=100
HP_WEEKEND=100
TITLES=('Người Phá Sương','Người Gỡ Rối','Bạn Cú Thông Thái',
        'Nhà Thám Hiểm Nấm','Bạn Của Rồng Mây','Vệ Binh Dây Leo','Người Giữ Đảo Sao')
_prepare_lock=threading.Lock()
_prepared={}


def _prepare_source(database,event_id,revision_tag,pinned=None):
    # Coalesce simultaneous first admissions without holding the SQLite writer.
    key=(str(database),event_id,revision_tag,api.academic()[1])
    with _prepare_lock:
        cached=_prepared.get(key)
        if cached and time.monotonic()-cached[0]<5:return cached[1]
        with api.connect(database) as db:value=_bank(db,pinned,limit=30)
        _prepared[key]=(time.monotonic(),value)
        while len(_prepared)>8:_prepared.pop(next(iter(_prepared)))
        return value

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

def badges(db,sid):
    return [item for item in _decorations(db,sid,int(time.time())) if item['active']]


def start_cleanup_worker(database_path, *, frozen=lambda: False, interval_seconds=1):
    """Settle expired events even if no player keeps a browser open."""
    from .background_workers import selected, start_boss
    if selected(database_path):return start_boss(database_path, frozen, interval_seconds)
    stop=threading.Event()
    def run():
        while not stop.wait(interval_seconds):
            try:
                if frozen():
                    continue
                now=int(time.time())
                with api.connect(database_path) as db:
                    from .background_workers import boss_hint
                    pending=boss_hint(db,now)
                if pending:
                    with api.connect(database_path,True) as db:
                        if not frozen():
                            _advance_due(db,now)
                            _settle_due(db,now)
            except Exception:
                logging.exception('Could not settle boss events; will retry')
    worker=threading.Thread(target=run,name='boss-settlement',daemon=True)
    worker.start()
    return worker,stop


def _clock(handler):
    return int(getattr(handler.server,'boss_clock',time.time)())


def _window(now):
    """One immutable event per approved Vietnam-time window; end is exclusive."""
    day=datetime.fromtimestamp(now,core.VN).date()
    windows=[slot for offset in range(8) for slot in core.slots(day+timedelta(days=offset))]
    active=next((s for s in windows if s['opens_at']<=now<s['closes_at']),None)
    following=next(s for s in windows if s['opens_at']>now)
    return active,following


def _bank(db, revision=None, *, limit=100):
    if revision is None or revision.startswith('sgk-free-'):
        from .sgk_free_bank import boss_questions
        sgk_revision,sgk_bank=boss_questions(db,revision,count=limit)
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
    rows=db.execute("SELECT id FROM boss_events WHERE settled=0 AND (status='defeated' OR closes_at<=?)"+legacy_clause(db,'boss_events'),(now,)).fetchall()
    for row in rows:
        core.settle(db,row['id'],now,return_rewards=False)
        for claim in db.execute("SELECT * FROM game_claims WHERE game='boss' AND room_id=?",(row['id'],)).fetchall():
            claims._close(db,claim,'finished')


def _advance_due(db,now):
    rows=db.execute("SELECT m.event_id,m.student_id,e.deck_mode,e.bank_revision FROM boss_members m JOIN boss_events e ON e.id=m.event_id JOIN game_claims g ON g.student_id=m.student_id AND g.game='boss' AND g.room_id=e.id WHERE e.status='open' AND e.closes_at>? AND m.current_id IS NOT NULL AND m.current_issued+60<=?"+legacy_clause(db,'e'),(now,now)).fetchall()
    for row in rows:
        bank=None if row['deck_mode'] else _bank(db,row['bank_revision'])[1]
        core.issue(db,row['event_id'],row['student_id'],bank,now)


def legacy_clause(db,alias):
    from .schema_capabilities import schema_probe
    if alias not in ('e','boss_events'):raise ValueError('Invalid Boss alias')
    if not schema_probe(db,'game_room_routes_v1','table').fetchone():return ''
    return " AND NOT EXISTS(SELECT 1 FROM game_room_routes_v1 route WHERE route.game='boss' AND route.room_id="+alias+".id AND route.owner='room-v1')"


def _ready(db,grade):
    from .sgk_free_bank import active,editorial
    if active(db) and editorial(db):
        return db.execute("SELECT count(*) FROM (SELECT 1 FROM sgk_editorial_versions s JOIN sgk_editorial_batches b ON b.revision=s.edition JOIN question_versions v ON v.id=s.version_id WHERE b.active=1 AND s.grade=? AND s.status='ready' AND v.status='published' AND s.available_week<=? AND s.revision=(SELECT max(n.revision) FROM sgk_editorial_versions n WHERE n.content_key=s.content_key) LIMIT 30)",(grade,api.academic()[1])).fetchone()[0]>=30
    row=db.execute('SELECT payload_json FROM boss_banks WHERE active=1').fetchone()
    return bool(row and sum(q['grade']==grade for q in core.validate_bank(json.loads(row[0])['questions']))>=30)


def _view(db,event,student_id,bank,now,grade=None,database=None,cached=None):
    record=cached['record'] if cached is not None else db.execute('SELECT * FROM boss_events WHERE id=?',(event['id'],)).fetchone()
    if not record:return None
    member=cached['member'] if cached is not None else db.execute('SELECT * FROM boss_members WHERE event_id=? AND student_id=?',(event['id'],student_id)).fetchone()
    claim=cached['claim'] if cached is not None else claims._row(db,student_id)
    playing=bool(claim and claim['game']=='boss' and claim['room_id']==event['id'] and record['status']=='open' and now<record['closes_at'])
    question=json.loads(member['current_payload']) if member and playing and member['current_payload'] else None
    if member:grade=member['grade']
    online=game_presence.touch(database,event['id'],student_id) if playing else game_presence.online(database,event['id'])
    placeholders=','.join('?' for _ in online) or 'NULL'
    players=db.execute("""SELECT s.id,s.full_name,m.name mascot,c.xp FROM boss_members b
      JOIN students s ON s.id=b.student_id JOIN student_companions c ON c.student_id=s.id
      JOIN mascots m ON m.id=c.mascot_id JOIN game_claims g ON g.student_id=b.student_id AND g.game='boss' AND g.room_id=b.event_id
      WHERE b.event_id=? AND s.id IN ("""+placeholders+') ORDER BY s.id LIMIT 6',(event['id'],*online)).fetchall()
    count=db.execute("SELECT count(*) FROM boss_members b JOIN game_claims g ON g.student_id=b.student_id AND g.game='boss' AND g.room_id=b.event_id WHERE b.event_id=? AND b.student_id IN ("+placeholders+')',(event['id'],*online)).fetchone()[0]
    reward=db.execute('SELECT COALESCE(SUM(xp),0) FROM boss_rewards WHERE event_id=? AND student_id=?',(event['id'],student_id)).fetchone()[0]
    ranking=cached['ranking'] if cached is not None else db.execute("""SELECT b.student_id,s.full_name,b.correct,b.answer_seconds FROM boss_members b JOIN students s ON s.id=b.student_id
        WHERE b.event_id=? AND b.grade=? AND b.submitted>0 ORDER BY b.correct DESC,b.answer_seconds ASC,b.student_id ASC LIMIT 50""",(event['id'],grade)).fetchall()
    grade_rank=None
    if member and member['submitted'] and member['correct']>0:
        if cached is not None:grade_rank=next((i+1 for i,p in enumerate(ranking)if p['student_id']==student_id),None)
        if grade_rank is None:
            grade_rank=1+db.execute("""SELECT count(*) FROM boss_members WHERE event_id=? AND grade=? AND submitted>0 AND
              (correct>? OR (correct=? AND answer_seconds<?) OR (correct=? AND answer_seconds=? AND student_id<?))""",
              (event['id'],member['grade'],member['correct'],member['correct'],member['answer_seconds'],member['correct'],member['answer_seconds'],student_id)).fetchone()[0]
    deck=cached['deck'] if cached is not None else db.execute('SELECT sha256 FROM boss_decks WHERE event_id=? AND grade=?',(event['id'],grade)).fetchone()
    return {'id':record['id'],'boss':record['boss'],'status':record['status'],'hp':record['hp'],'maxHp':record['max_hp'],
            'leaderboard':[{'name':safe_nickname(p['full_name']),'damage':p['correct'],'seconds':p['answer_seconds'],'mine':p['student_id']==student_id} for p in ranking],
            'leaderboardGrade':grade,'deckHash':(deck['sha256'] if cached is not None else deck[0]) if deck else None,'deckMode':record['deck_mode'],
            'opensAt':record['opens_at']*1000,'closesAt':record['closes_at']*1000,'question':core.public_question(question),
            'questionStartsAt':member['current_issued']*1000 if member and member['current_issued'] is not None and question else None,
            'questionDeadline':(member['current_issued']+60)*1000 if member and member['current_issued'] is not None and question else None,
            'feedbackCorrect':bool(db.execute('SELECT CASE WHEN EXISTS(SELECT 1 FROM boss_timeouts WHERE event_id=? AND student_id=? AND ordinal=?) THEN 0 ELSE (SELECT correct FROM boss_answers WHERE event_id=? AND student_id=? ORDER BY rowid DESC LIMIT 1) END',(event['id'],student_id,member['resolved'],event['id'],student_id)).fetchone()[0]) if member and question and member['current_issued']>now else None,
            'issued':member['issued'] if member else 0,'submitted':member['submitted'] if member else 0,
            'resolved':member['resolved'] if member else 0,'timedOut':member['timed_out'] if member else 0,
            'contribution':member['correct'] if member else 0,
            'playersOnline':count,'players':[{'name':safe_nickname(p['full_name']),'mascot':api.mascot_code(p['mascot']),'xp':p['xp'],'mine':p['id']==student_id} for p in players],
            'rewardXp':reward,'joined':playing,'participated':bool(member),'gradeRank':grade_rank,
            'grade':member['grade'] if member else grade,'finalBlow':record['final_student']==student_id}


def _authenticate(handler,db,method,path):
    session=api.read_session(handler,db)
    if not session:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
    if method=='POST' and (not api.same_origin(handler) or not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''),session['csrf_token'])):
        raise api.APIError('Phiên đăng nhập cần được tải lại.',403)
    from .system_settings import require_feature
    if not path.startswith(BASE+'/decorations'):require_feature(db,'arena_open')
    return session


def dispatch(handler,method,path,body):
    if body is not None and not isinstance(body,dict):raise api.APIError('Dữ liệu yêu cầu không hợp lệ.')
    body=body or {};now=_clock(handler);prepared=None
    # Cold source work is outside the writer transaction and only on admission.
    prepare_args=None
    if method=='POST' and path==BASE+'/join':
        with api.connect(handler.server.database_path) as db:
            _authenticate(handler,db,method,path)
            active,_=_window(now)
            if not active:raise api.APIError('Boss chưa mở. Em hãy quay lại đúng khung giờ.',409)
            existing=db.execute('SELECT * FROM boss_events WHERE id=?',(active['id'],)).fetchone()
            if not existing or not existing['deck_mode']:
                from .sgk_free_bank import namespace
                source_tag=namespace(db)
                if not source_tag:
                    source=db.execute('SELECT revision FROM boss_banks WHERE active=1').fetchone()
                    source_tag=source[0] if source else None
                prepare_args=(handler.server.database_path,active['id'],source_tag,existing['bank_revision'] if existing else None)
        if prepare_args:prepared=_prepare_source(*prepare_args)
    read_path=getattr(handler.server,'game_reads',handler.server.database_path) if method=='GET' else handler.server.database_path
    with api.connect(read_path,method=='POST') as db:
        session=_authenticate(handler,db,method,path)
        if method=='POST':_settle_due(db,now)
        sid=session['student_id']
        if path==BASE+'/decorations' and method=='GET':
            return {'items':_decorations(db,sid,now),'serverTime':now*1000},200
        if path==BASE+'/decorations/select' and method=='POST':
            boss=body.get('boss')
            if boss is None:db.execute('DELETE FROM boss_decoration_selection WHERE student_id=?',(sid,))
            else:
                if not isinstance(boss,str) or boss not in core.BOSSES:raise api.APIError('Huy hiệu không hợp lệ.')
                if not db.execute('SELECT 1 FROM boss_decorations WHERE student_id=? AND boss=? AND expires_at>? LIMIT 1',(sid,boss,now)).fetchone():raise api.APIError('Huy hiệu chưa có hoặc đã hết hạn.',409)
                db.execute('INSERT INTO boss_decoration_selection VALUES(?,?,?) ON CONFLICT(student_id) DO UPDATE SET boss=excluded.boss,selected_at=excluded.selected_at',(sid,boss,now))
            return {'items':_decorations(db,sid,now),'serverTime':now*1000},200
        grade=api.grade_for_student(db,sid,session['birth_year'])
        active,next_window=_window(now)
        scheduled=db.execute('SELECT * FROM boss_events WHERE id=?',(active['id'],)).fetchone() if active else None
        if scheduled:active={**active,**dict(scheduled)}
        claim=claims._row(db,sid)
        if method=='GET' and path==BASE+'/state':
            from .boss_board import enabled,Unavailable
            if enabled(db):
                from .boss_state import read
                try:return read(handler,db,session,now,grade,active,next_window,scheduled,claim)
                except Unavailable:pass
            event=_view(db,active,sid,None,now,grade,handler.server.database_path) if active else None
            ready=bool(event['deckHash']) if event and event['deckMode'] else _ready(db,grade)
            latest=db.execute('SELECT e.* FROM boss_events e JOIN boss_members m ON m.event_id=e.id WHERE m.student_id=? AND e.settled=1 ORDER BY e.opens_at DESC LIMIT 1',(sid,)).fetchone()
            recent=_view(db,dict(latest),sid,None,now,grade,handler.server.database_path) if latest else None
            # Shared standings are independent of this student's participation/result.
            # Pool separation follows the admission pool; historical pilot rows stay intact.
            pool=claims.pool(handler,db,'boss')
            official=pool.startswith('sgk-free:')
            previous=db.execute("""SELECT e.* FROM boss_events e WHERE (e.settled=1 OR e.closes_at<=? OR e.status='defeated')
                AND EXISTS(SELECT 1 FROM boss_members m WHERE m.event_id=e.id AND m.grade=?)
                AND ((?=1 AND e.bank_revision LIKE 'sgk-free-%')
                     OR (?=0 AND e.bank_revision NOT LIKE 'sgk-free-%'))
                ORDER BY e.opens_at DESC,e.id DESC LIMIT 1""",(now,grade,official,official)).fetchone()
            previous_board=None
            if previous:
                ranking=db.execute("""SELECT m.student_id,s.full_name,m.correct,m.answer_seconds FROM boss_members m
                    JOIN students s ON s.id=m.student_id WHERE m.event_id=? AND m.grade=? AND m.submitted>0
                    ORDER BY m.correct DESC,m.answer_seconds ASC,m.student_id ASC LIMIT 50""",(previous['id'],grade)).fetchall()
                previous_board={'id':previous['id'],'boss':previous['boss'],'opensAt':previous['opens_at']*1000,
                    'leaderboardGrade':grade,'previous':True,'leaderboard':[{'name':safe_nickname(p['full_name']),
                    'damage':p['correct'],'seconds':p['answer_seconds'],'mine':p['student_id']==sid}for p in ranking]}
            return {'previousBoard':previous_board,'curriculumWeek':api.academic()[1],'serverTime':now*1000,'current':active,'next':next_window,'sourceReady':ready,'event':event,'recent':recent,
                    'reason':'' if ready else 'Boss đang chờ nguồn câu hỏi phù hợp.',
                    'gameClaim':claims.public(handler,db,claim)},200
        if method=='POST' and path==BASE+'/join':
            if not active:raise api.APIError('Boss chưa mở. Em hãy quay lại đúng khung giờ.',409)
            existing=db.execute('SELECT * FROM boss_events WHERE id=?',(active['id'],)).fetchone()
            revision,bank=prepared or (existing['bank_revision'] if existing else None,None)
            if not existing:
                if not bank or sum(q['grade']==grade for q in bank)<30:raise api.APIError('Chưa có đủ câu hỏi phù hợp cho lượt chơi.',503)
                from .sgk_free_bank import namespace
                current_namespace=namespace(db)
                if revision.startswith('sgk-free-') and (not current_namespace or revision!=current_namespace.replace('sgk-free:','sgk-free-')):raise api.APIError('Nguồn câu vừa cập nhật. Em hãy thử lại.',409)
                if not revision.startswith('sgk-free-') and not db.execute('SELECT 1 FROM boss_banks WHERE revision=? AND active=1',(revision,)).fetchone():raise api.APIError('Nguồn câu vừa cập nhật. Em hãy thử lại.',409)
                if revision.startswith('sgk-free-'):
                    identities=tuple(q['questionVersionId'] for q in bank)
                    count=db.execute("SELECT count(*) FROM question_versions WHERE status='published' AND id IN (SELECT value FROM json_each(?))",(api.packed(identities),)).fetchone()[0]
                    if count!=len(identities):raise api.APIError('Nguồn câu vừa được điều chỉnh. Em hãy thử lại.',409)
            elif existing['deck_mode'] and not db.execute('SELECT 1 FROM boss_decks WHERE event_id=? AND grade=?',(active['id'],grade)).fetchone():
                raise api.APIError('Chưa có đủ 30 câu cho khối của em trong lượt này.',503)
            if existing and existing['status']!='open':raise api.APIError('Boss đã kết thúc. Em hãy chờ khung giờ tiếp theo.',409)
            nonce,sig,replay=claims.begin(handler,db,session,'boss','join',body)
            if replay:return replay,200
            event=core.ensure_event(db,active,HP_WEEKEND if active['super'] else HP_WEEKDAY,revision)
            if event['deck_mode']:boss_decks.create(db,event['id'],revision,bank or ())
            try:
                core.join(db,event['id'],sid,grade,now)
                core.issue(db,event['id'],sid,bank,now)
            except ValueError as error:raise api.APIError(str(error),409) from error
            row=claims.bind(handler,db,session,'boss','human',event['id'],claims.pool(handler,db,'boss'),{'resumeUrl':'/dau-tri/?game=boss&room='+event['id']},event['closes_at']*1000)
            result={'serverTime':now*1000,'event':_view(db,active,sid,None,now,grade,handler.server.database_path)}
            return claims.remember(handler,db,session,nonce,sig,row,result),200
        if method=='POST' and path in (BASE+'/answer',BASE+'/advance'):
            event_id=body.get('eventId');request_id=body.get('requestKey')
            if not isinstance(event_id,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}-(?:sang|toi|test\d{4}|test-h(?:[01][0-9]|2[0-3]))',event_id):raise api.APIError('Mã sự kiện không hợp lệ.')
            valid=bool(claim and claim['game']=='boss' and claim['room_id']==event_id and body.get('claimId')==claim['claim_id'])
            prior=None
            if path.endswith('/answer'):
                if not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{8,100}',request_id):raise api.APIError('Mã yêu cầu không hợp lệ.')
                prior=db.execute('SELECT 1 FROM boss_answers WHERE event_id=? AND student_id=? AND request_id=?',(event_id,sid,request_id)).fetchone()
            if not valid and not prior:raise api.APIError('Phiên chơi đã thay đổi. Hãy tải lại.',409)
            record=db.execute('SELECT * FROM boss_events WHERE id=?',(event_id,)).fetchone()
            if not record:raise api.APIError('Không tìm thấy sự kiện.',404)
            if not prior and (not active or active['id']!=event_id):raise api.APIError('Lượt Boss đã kết thúc. Em hãy chờ khung giờ tiếp theo.',409)
            bank=None if record['deck_mode'] else _bank(db,record['bank_revision'])[1]
            now=_clock(handler)
            try:
                result=core.answer(db,event_id,sid,request_id,body.get('questionId'),body.get('answer'),now,matches) if path.endswith('/answer') else None
                if valid:core.issue(db,event_id,sid,bank,now)
            except ValueError as error:raise api.APIError(str(error),409) from error
            if valid and result and not result['replayed']:
                db.execute('UPDATE boss_members SET current_issued=? WHERE event_id=? AND student_id=? AND current_id IS NOT NULL',(now+3,event_id,sid))
            _settle_due(db,now)
            view=_view(db,dict(record),sid,None,now,grade,handler.server.database_path)
            if result:result['nextQuestion']=view['question']
            return {'serverTime':now*1000,'answer':result,'event':view,'gameClaim':claims.public(handler,db,claims._row(db,sid))},200
        raise api.APIError('Đường dẫn boss không tồn tại.',404)
