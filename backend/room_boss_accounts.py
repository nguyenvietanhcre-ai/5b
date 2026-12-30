"""Main-side Boss admission, bounded final inbox and compatible HTTP DTOs.

No live hits/questions/progress are written to SchoolBackend. Event/deck hashes,
occupancy and final history/XP remain account-authoritative.
"""
import hashlib
import json
import secrets
import re
from . import platform_api as api, game_claims as claims, boss_events as events, boss_core as core, boss_decks
from .room_protocol import identity, packed, fingerprint, bounded, RoomError, OBSERVER
from .room_admission import reservation


def source(db):
    revision,bank=events._bank(db,limit=30)
    if not revision or not bank:raise api.APIError('Boss đang chờ nguồn câu hỏi phù hợp.',503)
    return revision,bank


def prepare_source(revision,bank):
    decks={grade:boss_decks.balanced(q for q in bank if q['grade']==grade)for grade in range(1,6)}
    decks={grade:deck for grade,deck in decks.items()if len(deck)==30}
    manifest=[{'grade':grade,'count':30,'sha256':fingerprint(deck)}for grade,deck in decks.items()]
    pages=[]
    for grade,deck in decks.items():
        start=0
        while start<len(deck):
            chunk=[]
            while start+len(chunk)<len(deck):
                candidate=chunk+[deck[start+len(chunk)]]
                if len(packed(candidate).encode())>1024*1024:
                    if not chunk:raise RoomError('Boss question exceeds pin page',413)
                    break
                chunk=candidate
            pages.append({'grade':grade,'start':start,'questions':chunk});start+=len(chunk)
    return {'revision':revision,'decks':manifest,'pages':pages}


def reserve(handler,db,session,tenant,body,window,prepared,now):
    sid=session['student_id'];event_id=window['id'];key=identity(tenant,'boss',event_id);nonce=claims.key(body)
    signature=fingerprint([claims.signature('boss','room-admission:join',body,claims.pool(handler,db,'boss')),event_id])
    replay=db.execute('SELECT room_key,generation,state,signature FROM game_room_admissions_v1 WHERE student_id=? AND request_key=?',(sid,nonce)).fetchone()
    if replay:
        current=claims._row(db,sid)
        if replay['signature']!=signature or replay['state']=='closed' or not current or current['claim_id']!=replay['generation']:
            raise api.APIError('Lượt Boss này đã thay đổi.',409)
        return reservation(db,key,sid)
    if db.execute('SELECT 1 FROM game_claim_requests WHERE student_id=? AND request_key=?',(sid,nonce)).fetchone():
        raise api.APIError('Yêu cầu Boss này đã kết thúc. Em hãy bắt đầu lượt mới.',409)
    route=db.execute("SELECT * FROM game_room_routes_v1 WHERE room_key=? AND owner='room-v1'",(key,)).fetchone()
    grade=api.grade_for_student(db,sid,session['birth_year'])
    if not route:
        if db.execute('SELECT 1 FROM boss_events WHERE id=?',(event_id,)).fetchone():return None
        if not prepared or grade not in {d['grade']for d in prepared['decks']}:raise api.APIError('Chưa có đủ 30 câu cho khối của em trong lượt này.',503)
        revision=prepared['revision']
        from .sgk_free_bank import namespace
        current=namespace(db)
        if revision.startswith('sgk-free-'):
            if not current or revision!=current.replace('sgk-free:','sgk-free-'):raise api.APIError('Nguồn câu vừa cập nhật. Em hãy thử lại.',409)
            versions=[q['questionVersionId']for page in prepared['pages']for q in page['questions']]
            unique=list(set(versions))
            count=db.execute("SELECT count(*) FROM question_versions WHERE status='published' AND id IN(SELECT value FROM json_each(?))",(packed(unique),)).fetchone()[0]
            if count!=len(unique):raise api.APIError('Nguồn câu vừa được điều chỉnh.',409)
        elif not db.execute('SELECT 1 FROM boss_banks WHERE revision=? AND active=1',(revision,)).fetchone():raise api.APIError('Nguồn câu vừa cập nhật.',409)
        core.ensure_event(db,window,100,revision)
        metadata={'bootstrap':{'game':'boss','room':{'id':event_id,'code':event_id,'grade':0,'sourcePool':claims.pool(handler,db,'boss'),
                   'status':'open','hp':100,'revision':revision,'event':window,'decks':prepared['decks']}},'roomStatus':'open'}
        generation=secrets.token_hex(16)
        db.execute('INSERT INTO game_room_routes_v1 VALUES(?,?,?,?,?,?,?,?,?,?,?)',(key,'boss',event_id,event_id,claims.pool(handler,db,'boss'),0,'room-v1','open',generation,packed(metadata),now))
        envelope={'tenant':tenant,'game':'boss','roomId':event_id,'snapshot':metadata['bootstrap'],'admissions':[]}
        db.execute('INSERT INTO game_room_control_outbox_v1(control_id,room_key,kind,payload_json,due_at) VALUES(?,?,?,?,?)',('bootstrap:'+generation,key,'initialize_room',packed(envelope),now))
        for index,page in enumerate(prepared['pages']):
            envelope={'tenant':tenant,'game':'boss','roomId':event_id,**page}
            db.execute('INSERT INTO game_room_control_outbox_v1(control_id,room_key,kind,payload_json,due_at) VALUES(?,?,?,?,?)',('pin:'+generation+':'+str(index).zfill(3),key,'pin_boss_deck',packed(envelope),now+1))
        for deck in prepared['decks']:
            # Main holds only the historical deck identity, never active questions.
            db.execute("INSERT INTO boss_decks VALUES(?,?,?,?, '[]')",(event_id,deck['grade'],revision,deck['sha256']))
        route=db.execute('SELECT * FROM game_room_routes_v1 WHERE room_key=?',(key,)).fetchone()
    manifest=json.loads(route['metadata_json'])['bootstrap']['room']['decks']
    if route['status']!='open' or grade not in {d['grade']for d in manifest}:raise api.APIError('Lượt Boss không còn mở cho khối của em.',409)
    current=claims.current(handler,db,session)
    if current:claims.conflict(handler,db,session,row=current)
    from .room_blueprints import participant
    profile=participant(handler,db,session)
    profile={'name':profile['name'],'grade':grade,'mascot':profile['stats']['mascot'],'xp':profile['stats']['xp']}
    payload={'runtime':'room-v1','resumeUrl':'/dau-tri/?game=boss&room='+event_id,'roomStatus':'open','roomRevision':0,
             'bossDeckHash':next(d['sha256']for d in manifest if d['grade']==grade)}
    row=claims.bind(handler,db,session,'boss','human',event_id,route['source_pool'],payload,window['closes_at']*1000)
    actor={'studentId':sid,'generation':row['claim_id']}
    previous=db.execute('SELECT * FROM game_room_admissions_v1 WHERE room_key=? AND student_id=?',(key,sid)).fetchone()
    db.execute('INSERT INTO game_room_admissions_v1 VALUES(?,?,?,?,?,?,?) ON CONFLICT(room_key,student_id) DO UPDATE SET generation=excluded.generation,state=excluded.state,request_key=excluded.request_key,signature=excluded.signature,participant_json=excluded.participant_json',
               (key,sid,row['claim_id'],'reserved',nonce,signature,packed(profile)))
    control='admit:'+row['claim_id'];envelope={'tenant':tenant,'game':'boss','roomId':event_id,'actor':actor,'participant':profile,
                                            'previousAdmission':dict(previous)if previous else None}
    db.execute('INSERT INTO game_room_control_outbox_v1(control_id,room_key,kind,payload_json,due_at) VALUES(?,?,?,?,?)',(control,key,'admit_room',packed(envelope),now+2))
    claims.remember(handler,db,session,nonce,signature,row,{'roomRoute':{'runtime':'room-v1','roomId':event_id}})
    return reservation(db,key,sid)


def settle(db,envelope,now):
    payload=envelope['payload'];head=payload['head'];event_id=head['id'];room_key=envelope['eventId'].split(':boss:1:')[0]
    if payload.get('protocol')!=1 or payload.get('game')!='boss' or fingerprint(payload)!=envelope['signature']:
        raise RoomError('Invalid Boss final page',409)
    route=db.execute("SELECT * FROM game_room_routes_v1 WHERE room_key=? AND game='boss' AND room_id=? AND owner='room-v1'",(room_key,event_id)).fetchone()
    if not route:raise RoomError('Unknown Boss owner',403)
    prior=db.execute('SELECT signature,receipt_json FROM game_room_receipts_v1 WHERE event_id=?',(envelope['eventId'],)).fetchone()
    if prior:
        if prior[0]!=envelope['signature']:raise RoomError('Boss receipt conflict',409)
        return json.loads(prior[1])
    metadata=json.loads(route['metadata_json']);initial=metadata['bootstrap']['room']
    if (head['status']not in ('defeated','expired')or type(head['hp'])is not int or not 0<=head['hp']<=100 or (head['status']=='defeated')!=(head['hp']==0) or head['bank_revision']!=initial['revision']or head['max_hp']!=100
        or any(head[k]!=initial['event'][k]for k in ('id','boss','day','slot','opens_at','closes_at'))):raise RoomError('Boss final settings changed',409)
    progress=metadata.get('bossFinal',{'part':0,'last':0,'chain':fingerprint([]),'head':fingerprint(head)})
    page=payload['members'];final=payload['final']
    suffix='final'if final else str(progress['part'])
    if (payload['part']!=progress['part']or payload['previousChain']!=progress['chain']or payload['chain']!=fingerprint([progress['chain'],page])
        or progress['head']!=fingerprint(head)or envelope['eventId']!=room_key+':boss:1:'+suffix
        or type(final)is not bool or bool(page)==final or not isinstance(page,list)or len(page)>200):raise RoomError('Boss page missing or reordered',409)
    last=progress['last']
    for member in page:
        sid=member['student_id']
        if type(sid)is not int or sid<=last:raise RoomError('Boss member order changed',409)
        admission=db.execute('SELECT generation,participant_json FROM game_room_admissions_v1 WHERE room_key=? AND student_id=?',(room_key,sid)).fetchone()
        if not admission or admission[0]!=member['generation']or json.loads(admission[1])['grade']!=member['grade']:raise RoomError('Unregistered Boss final member',403)
        if any(type(member[k])is not int or member[k]<0 for k in ('submitted','correct','answer_seconds','issued','resolved','timed_out'))or not 0<=member['correct']<=member['submitted']<=member['resolved']<=30 or member['timed_out']+member['submitted']!=member['resolved']or not member['resolved']<=member['issued']<=30:
            raise RoomError('Invalid Boss final counters',409)
        db.execute('INSERT INTO boss_members(event_id,student_id,grade,submitted,correct,answer_seconds,issued,resolved,timed_out) VALUES(?,?,?,?,?,?,?,?,?)',
                   (event_id,sid,member['grade'],member['submitted'],member['correct'],member['answer_seconds'],member['issued'],member['resolved'],member['timed_out']))
        last=sid
    if final:
        # An older isolated event can still be delivering its final pages.
        # Preserve the original first-event-of-day reward policy by waiting.
        earlier=db.execute("SELECT 1 FROM boss_events e JOIN game_room_routes_v1 r ON r.game='boss' AND r.room_id=e.id AND r.owner='room-v1' WHERE e.day=? AND e.settled=0 AND(e.opens_at<? OR(e.opens_at=? AND e.id<?)) LIMIT 1",(head['day'],head['opens_at'],head['opens_at'],event_id)).fetchone()
        if earlier:raise RoomError('Earlier Boss result is still being confirmed',503)
        db.execute('UPDATE boss_events SET hp=?,status=?,final_student=? WHERE id=?',(head['hp'],head['status'],head['final_student'],event_id))
        core.settle(db,event_id,now//1000,return_rewards=False)
        for admission in db.execute('SELECT student_id,generation FROM game_room_admissions_v1 WHERE room_key=?',(room_key,)).fetchall():
            if not db.execute('SELECT 1 FROM boss_members WHERE event_id=? AND student_id=?',(event_id,admission['student_id'])).fetchone():
                db.execute("UPDATE game_claim_requests SET status='rejected' WHERE student_id=? AND claim_id=?",(admission['student_id'],admission['generation']))
            claim=claims._row(db,admission['student_id'])
            if claim and claim['game']=='boss'and claim['room_id']==event_id and claim['claim_id']==admission['generation']:claims._close(db,claim)
        db.execute("UPDATE game_room_admissions_v1 SET state='closed' WHERE room_key=?",(room_key,))
        db.execute("UPDATE game_room_control_outbox_v1 SET acknowledged=1,payload_json='{}' WHERE room_key=? AND acknowledged=0",(room_key,))
        db.execute('UPDATE game_room_routes_v1 SET status=? WHERE room_key=?',(head['status'],room_key))
    else:
        metadata['bossFinal']={'part':progress['part']+1,'last':last,'chain':payload['chain'],'head':progress['head']}
        db.execute('UPDATE game_room_routes_v1 SET metadata_json=? WHERE room_key=?',(packed(metadata),room_key))
    receipt={'accepted':True,'eventId':envelope['eventId'],'results':{},'historyReady':final}
    db.execute('INSERT INTO game_room_receipts_v1 VALUES(?,?,?,?,?)',(envelope['eventId'],room_key,envelope['signature'],packed(receipt),now))
    return receipt


async def dispatch(requests,handler,method,path,body):
    from .room_requests import session_for
    from .room_authority import authorize
    base='/api/v1/boss/'
    if not path.startswith(base)or path.endswith(('decorations','decorations/select')):return None
    now=requests.clock();seconds=now//1000
    def initial(db):
        session=session_for(handler,db,method);window,following=events._window(seconds)
        rid=window['id']if path==base+'state'and window else body.get('eventId')if path!=base+'join'else window['id']if window else None
        route=db.execute("SELECT * FROM game_room_routes_v1 WHERE game='boss' AND room_id=? AND owner='room-v1'",(rid,)).fetchone()if rid else None
        old=db.execute('SELECT 1 FROM boss_events WHERE id=?',(rid,)).fetchone()if rid else None
        return session,window,following,dict(route)if route else None,bool(old)
    session,window,following,route,legacy=requests.run(False,initial)
    if method=='POST'and path==base+'join':
        if not window:raise api.APIError('Boss chưa mở. Em hãy quay lại đúng khung giờ.',409)
        if not route and(legacy or 'boss'not in requests.new_games):return None
        prepared=prepare_source(*requests.run(False,source))if not route else None
        reserved=requests.run(True,lambda db:reserve(handler,db,session_for(handler,db,'POST'),requests.tenant,body,window,prepared,now))
        if reserved is None:return None
        def setup(db):
            return [dict(r)for r in db.execute("SELECT * FROM game_room_control_outbox_v1 WHERE room_key=? AND acknowledged=0 AND kind IN('initialize_room','pin_boss_deck') ORDER BY due_at,control_id",(reserved['roomKey'],))]
        for item in requests.run(False,setup):
            await requests.deliver({'controlId':item['control_id'],'roomKey':item['room_key'],'method':item['kind'],'envelope':json.loads(item['payload_json'])})
        await requests.deliver(reserved)
        route={'room_id':window['id']}
        action='state'
    elif not route:return None
    elif method=='GET'and path==base+'state':action='state'
    elif method=='POST'and path in(base+'answer',base+'advance'):action=path.rsplit('/',1)[1]
    else:return None
    rid=route['room_id']
    principal=requests.run(False,lambda db:authorize(handler,db,'boss',rid,method,{**body,'action':action}))
    if action in ('answer','advance'):
        if body.get('claimId')!=principal['actor']['generation']:raise api.APIError('Phiên Boss đã thay đổi.',409)
        if action=='answer'and(not isinstance(body.get('requestKey'),str)or not re.fullmatch(r'[A-Za-z0-9_.:-]{8,100}',body['requestKey'])):
            raise api.APIError('Mã yêu cầu không hợp lệ.')
    if action=='state' and principal['terminal']:value={'room':None,'revision':None}
    elif action=='state':value=await requests.remote('read_room',{'tenant':requests.tenant,'game':'boss','roomId':rid,'actor':principal['actor']})
    else:
        command=hashlib.sha256(packed([principal['actor'],action,body.get('requestKey')or body.get('questionId')or now]).encode()).hexdigest()
        value=await requests.remote('compat_command_room',{'tenant':requests.tenant,'game':'boss','roomId':rid,'actor':principal['actor'],
                        'commandId':command,'expectedRevision':None,'body':{**body,'action':action}})
        if value.get('rejected'):raise RoomError('Boss command rejected',value['status'])
    def recheck(db):
        live=authorize(handler,db,'boss',rid,'GET',{'action':'state'})
        if live['actor']!=principal['actor']:raise api.APIError('Phiên Boss đã thay đổi.',409)
        session=session_for(handler,db,'GET');grade=api.grade_for_student(db,session['student_id'],session['birth_year'])
        record=db.execute('SELECT * FROM boss_events WHERE id=?',(rid,)).fetchone()
        event=value['room']
        if record and record['settled']:event=events._view(db,dict(record),session['student_id'],None,seconds,grade,handler.server.database_path)
        if method=='GET':
            from .boss_state import read
            response,_=read(handler,db,session,seconds,grade,window,following,record,claims._row(db,session['student_id']))
            response.update(event=event,sourceReady=bool(event['deckHash']),reason=''if event['deckHash']else'Boss đang chờ nguồn câu hỏi phù hợp.')
        else:response={'serverTime':now,'event':event,'gameClaim':live['claim']}
        response['roomRoute']={'runtime':'room-v1','roomId':rid,'revision':value['revision']}
        if value.get('answer')is not None:
            response['answer']={**value['answer'],'nextQuestion':event['question']}
        return response,200
    return requests.run(False,recheck)
