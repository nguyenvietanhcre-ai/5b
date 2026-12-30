"""One global Boss event per room, point SQL per learner, no account/XP tables.

Reuse the approved answer/deck engine. Only immutable final aggregates cross
to Main in bounded, ordered pages; reward policy remains entirely in Main.
"""
import json
import hashlib
from . import boss_core as core, boss_decks
from .answers import matches
from .room_store import RoomStore, SCHEMA, RETENTION_MS
from .room_protocol import RoomError, actor_key, command_key, identity, packed, bounded, fingerprint, finite_time, OBSERVER

PAGE = 200
# The transport verifies on a 60-second cadence; avoid false offline gaps.
ONLINE_GRACE_SECONDS = 75
BOSS_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS boss_events(id TEXT PRIMARY KEY,boss TEXT NOT NULL,day TEXT NOT NULL,slot TEXT NOT NULL,opens_at INTEGER NOT NULL,closes_at INTEGER NOT NULL,max_hp INTEGER NOT NULL,hp INTEGER NOT NULL,status TEXT NOT NULL,final_student INTEGER,settled INTEGER NOT NULL DEFAULT 0,bank_revision TEXT NOT NULL,deck_mode INTEGER NOT NULL DEFAULT 1)",
    "CREATE TABLE IF NOT EXISTS boss_members(event_id TEXT NOT NULL,student_id INTEGER NOT NULL,grade INTEGER NOT NULL,submitted INTEGER NOT NULL DEFAULT 0,correct INTEGER NOT NULL DEFAULT 0,current_id TEXT,current_payload TEXT,current_issued INTEGER,issued INTEGER NOT NULL DEFAULT 0,resolved INTEGER NOT NULL DEFAULT 0,timed_out INTEGER NOT NULL DEFAULT 0,answer_seconds INTEGER NOT NULL DEFAULT 0,last_seen INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(event_id,student_id))",
    "CREATE TABLE IF NOT EXISTS boss_issued(event_id TEXT NOT NULL,student_id INTEGER NOT NULL,question_id TEXT NOT NULL,PRIMARY KEY(event_id,student_id,question_id))",
    "CREATE TABLE IF NOT EXISTS boss_answers(event_id TEXT NOT NULL,student_id INTEGER NOT NULL,request_id TEXT NOT NULL,question_id TEXT NOT NULL,answer_hash TEXT NOT NULL,correct INTEGER NOT NULL,damage INTEGER NOT NULL,PRIMARY KEY(event_id,student_id,request_id),UNIQUE(event_id,student_id,question_id))",
    "CREATE TABLE IF NOT EXISTS boss_timeouts(event_id TEXT NOT NULL,student_id INTEGER NOT NULL,ordinal INTEGER NOT NULL,question_id TEXT NOT NULL,expired_at INTEGER NOT NULL,PRIMARY KEY(event_id,student_id,ordinal))",
    "CREATE TABLE IF NOT EXISTS boss_decks(event_id TEXT NOT NULL,grade INTEGER NOT NULL,bank_revision TEXT NOT NULL,sha256 TEXT NOT NULL,payload_json TEXT NOT NULL,PRIMARY KEY(event_id,grade))",
    "CREATE TABLE IF NOT EXISTS room_boss_profiles(student_id INTEGER PRIMARY KEY,participant TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 1)",
    "CREATE TABLE IF NOT EXISTS room_boss_pins(grade INTEGER NOT NULL,ordinal INTEGER NOT NULL,payload TEXT NOT NULL,signature TEXT NOT NULL,PRIMARY KEY(grade,ordinal))",
    "CREATE INDEX IF NOT EXISTS boss_room_due ON boss_members(current_issued,student_id) WHERE current_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS boss_room_board ON boss_members(event_id,grade,correct DESC,answer_seconds,student_id) WHERE submitted>0",
    "CREATE INDEX IF NOT EXISTS boss_room_online ON boss_members(last_seen,student_id)",
)


class BossRoomStore(RoomStore):
    def install(self):
        def work():
            for sql in (*SCHEMA,*BOSS_SCHEMA):self.db.execute(sql)
        return self.transaction(work)

    def initialize(self, tenant, game, room_id, snapshot, admissions):
        key=identity(tenant,game,room_id)
        if game!='boss' or snapshot.get('game')!='boss' or snapshot.get('room',{}).get('id')!=room_id or admissions:
            raise RoomError('Invalid Boss bootstrap')
        bounded(snapshot)
        room=snapshot['room'];event=room['event'];manifest=room['decks']
        if event['id']!=room_id or event['opens_at']>=event['closes_at'] or room['hp']!=100:
            raise RoomError('Invalid Boss event')
        if not isinstance(manifest,list) or len({d['grade'] for d in manifest})!=len(manifest) or any(d['grade'] not in range(1,6) or d['count']!=30 or len(d['sha256'])!=64 for d in manifest):
            raise RoomError('Invalid Boss deck manifest')
        signature=fingerprint(snapshot)
        def work():
            old=self.db.execute('SELECT identity,payload FROM room_state_v1 WHERE singleton=1').fetchone()
            if old:
                state=json.loads(old[1])
                if old[0]!=key or state.get('_bootstrap')!=signature:raise RoomError('Boss identity already pinned',409)
                return {'identity':key,'initialized':True,'replayed':True}
            core.ensure_event(self.db,event,100,room['revision'])
            state={'game':'boss','room':room,'members':{},'_bootstrap':signature,
                   '_final':{'part':0,'last':0,'chain':fingerprint([])}}
            self.db.execute('INSERT INTO room_state_v1 VALUES(1,?,?,?)',(key,0,packed(state)))
            return {'identity':key,'initialized':True,'replayed':False}
        return self.transaction(work)

    def _load(self, expected_identity):
        row=self.db.execute('SELECT identity,revision,payload FROM room_state_v1 WHERE singleton=1').fetchone()
        if not row:raise RoomError('Boss not initialized',404)
        if row[0]!=expected_identity:raise RoomError('Boss route mismatch',403)
        self._identity=expected_identity
        state=json.loads(row[2])
        event=self.db.execute('SELECT status,hp FROM boss_events WHERE id=?',(state['room']['id'],)).fetchone()
        state['room']['status']=event[0];state['room']['hp']=event[1]
        due=self.db.execute('SELECT (MIN(current_issued)+60)*1000 FROM boss_members WHERE current_id IS NOT NULL').fetchone()[0] if event[0]=='open' else None
        state['room']['nextDue']=due
        return row[1],state

    def pin(self,key,grade,start,questions):
        if type(start)is not int or not isinstance(questions,list) or not questions or start<0 or start+len(questions)>30:
            raise RoomError('Invalid Boss pin page')
        bounded(questions)
        def work():
            _,state=self._load(key);room=state['room']
            expected=next((d for d in room['decks'] if d['grade']==grade),None)
            if not expected:raise RoomError('Boss grade not in manifest',403)
            if state.get('_compacted'):raise RoomError('Boss archived',410)
            for offset,question in enumerate(questions,start):
                if question.get('grade')!=grade or question.get('purpose')!='boss':raise RoomError('Wrong Boss grade')
                raw=packed(question);sig=fingerprint(question)
                old=self.db.execute('SELECT signature FROM room_boss_pins WHERE grade=? AND ordinal=?',(grade,offset)).fetchone()
                if old and old[0]!=sig:raise RoomError('Boss pin changed',409)
                if not old:self.db.execute('INSERT INTO room_boss_pins VALUES(?,?,?,?)',(grade,offset,raw,sig))
            rows=self.db.execute('SELECT payload FROM room_boss_pins WHERE grade=? ORDER BY ordinal',(grade,)).fetchall()
            if len(rows)==30:
                deck=[json.loads(row[0])for row in rows];raw=packed(deck)
                if fingerprint(deck)!=expected['sha256'] or len({q['id']for q in deck})!=30:raise RoomError('Boss deck hash mismatch',409)
                self.db.execute('INSERT OR IGNORE INTO boss_decks VALUES(?,?,?,?,?)',(room['id'],grade,room['revision'],expected['sha256'],raw))
            return {'identity':key,'pinned':True,'grade':grade,'start':start}
        return self.transaction(work)

    def _deck(self, db, event, grade):
        row=db.execute('SELECT sha256 FROM boss_decks WHERE event_id=? AND grade=?',(event,grade)).fetchone()
        if not row:raise RoomError('Boss deck pending',503)
        cache_key=(self._identity,grade,row[0]);deck=self.question_cache.get(cache_key)
        if deck is None:
            deck=boss_decks.load(db,event,grade);self.question_cache.put(cache_key,packed(deck),deck)
        return deck

    def _issue(self,event,sid,now):
        return boss_decks.issue(self.db,event,sid,now,loader=self._deck)

    def admit(self,key,actor,participant,reducer,now):
        actor_key(actor);bounded(participant);seconds=finite_time(now)//1000
        signature=fingerprint([actor,participant])
        def work():
            revision,state=self._load(key);event=state['room']['id'];self._deck(self.db,event,participant['grade'])
            prior=self.db.execute('SELECT signature,response FROM room_commands_v1 WHERE actor=? AND command_id=?',('system','admit:'+actor_key(actor))).fetchone()
            if prior:
                if prior[0]!=signature:raise RoomError('Boss admission reused',409)
                return json.loads(prior[1])
            try:core.join(self.db,event,actor['studentId'],participant['grade'],seconds)
            except ValueError as error:raise RoomError(str(error),409)from error
            self.db.execute('INSERT INTO room_members_v1 VALUES(?,?,0) ON CONFLICT(student_id) DO UPDATE SET generation=excluded.generation,revoked=0',(actor['studentId'],actor['generation']))
            self.db.execute('INSERT INTO room_boss_profiles VALUES(?,?,1) ON CONFLICT(student_id) DO UPDATE SET participant=excluded.participant,active=1',(actor['studentId'],packed(participant)))
            self._issue(event,actor['studentId'],seconds)
            self.db.execute('UPDATE boss_members SET last_seen=? WHERE event_id=? AND student_id=?',(seconds,event,actor['studentId']))
            self.db.execute('UPDATE room_state_v1 SET revision=revision+1 WHERE singleton=1')
            response={'identity':key,'admitted':True,'revision':revision+1,'room':self._view(state,actor,seconds)}
            # Admission replay is metadata only; a fresh HTTP read supplies the
            # current question. It never rewinds a learner's progress.
            saved={**response,'room':{k:v for k,v in response['room'].items() if k!='question'}}
            self.db.execute('INSERT INTO room_commands_v1 VALUES(?,?,?,?)',('system','admit:'+actor_key(actor),signature,packed(saved)))
            return response
        return self.transaction(work)

    def _authorize(self,actor):
        if actor.get('generation')==OBSERVER:
            actor_key(actor)
            if type(actor.get('grade'))is not int or actor['grade']not in range(1,6):raise RoomError('Boss observer grade required',403)
            return actor_key(actor)
        return super()._authorize(actor)

    def _view(self,state,actor,now):
        room=state['room'];event=self.db.execute('SELECT * FROM boss_events WHERE id=?',(room['id'],)).fetchone()
        member=self.db.execute('SELECT * FROM boss_members WHERE event_id=? AND student_id=?',(room['id'],actor['studentId'])).fetchone()
        profile=self.db.execute('SELECT active FROM room_boss_profiles WHERE student_id=?',(actor['studentId'],)).fetchone()
        playing=bool(member and profile and profile[0] and actor.get('generation')!=OBSERVER and event['status']=='open' and now<event['closes_at'])
        grade=member['grade']if member else actor['grade']
        question=json.loads(member['current_payload'])if playing and member['current_payload']else None
        ranking=self.db.execute('SELECT m.student_id,m.correct,m.answer_seconds,p.participant FROM boss_members m JOIN room_boss_profiles p ON p.student_id=m.student_id WHERE m.event_id=? AND m.grade=? AND m.submitted>0 ORDER BY m.correct DESC,m.answer_seconds,m.student_id LIMIT 50',(room['id'],grade)).fetchall()
        online=self.db.execute('SELECT m.student_id,p.participant FROM boss_members m JOIN room_boss_profiles p ON p.student_id=m.student_id AND p.active=1 WHERE m.last_seen>=? ORDER BY m.last_seen DESC,m.student_id LIMIT 6',(now-ONLINE_GRACE_SECONDS,)).fetchall()if event['status']=='open' else[]
        online_count=self.db.execute('SELECT count(*) FROM boss_members m JOIN room_boss_profiles p ON p.student_id=m.student_id AND p.active=1 WHERE m.last_seen>=?',(now-ONLINE_GRACE_SECONDS,)).fetchone()[0]if event['status']=='open' else 0
        rank=None
        if member and member['submitted']and member['correct']>0:
            rank=1+self.db.execute('SELECT count(*) FROM boss_members WHERE event_id=? AND grade=? AND submitted>0 AND(correct>? OR(correct=? AND answer_seconds<?)OR(correct=? AND answer_seconds=? AND student_id<?))',(room['id'],grade,member['correct'],member['correct'],member['answer_seconds'],member['correct'],member['answer_seconds'],actor['studentId'])).fetchone()[0]
        deck=self.db.execute('SELECT sha256 FROM boss_decks WHERE event_id=? AND grade=?',(room['id'],grade)).fetchone()
        feedback=None
        if member and question and member['current_issued']>now:
            timeout=self.db.execute('SELECT 1 FROM boss_timeouts WHERE event_id=? AND student_id=? AND ordinal=?',(room['id'],actor['studentId'],member['resolved'])).fetchone()
            previous=self.db.execute('SELECT correct FROM boss_answers WHERE event_id=? AND student_id=? ORDER BY rowid DESC LIMIT 1',(room['id'],actor['studentId'])).fetchone()
            feedback=bool(not timeout and previous and previous[0])
        return {'id':room['id'],'boss':event['boss'],'status':event['status'],'hp':event['hp'],'maxHp':event['max_hp'],
                'opensAt':event['opens_at']*1000,'closesAt':event['closes_at']*1000,'deckMode':1,'deckHash':deck[0]if deck else None,
                'question':core.public_question(question),'questionStartsAt':member['current_issued']*1000 if question else None,
                'questionDeadline':(member['current_issued']+60)*1000 if question else None,'feedbackCorrect':feedback,
                'issued':member['issued']if member else 0,'submitted':member['submitted']if member else 0,'resolved':member['resolved']if member else 0,
                'timedOut':member['timed_out']if member else 0,'contribution':member['correct']if member else 0,'rewardXp':0,
                'joined':playing,'participated':bool(member),'gradeRank':rank,'grade':grade,'leaderboardGrade':grade,
                'finalBlow':event['final_student']==actor['studentId'],'playersOnline':online_count,
                'leaderboard':[{'name':json.loads(p['participant'])['name'],'damage':p['correct'],'seconds':p['answer_seconds'],'mine':p['student_id']==actor['studentId']}for p in ranking],
                'players':[{'name':json.loads(p['participant'])['name'],'mascot':json.loads(p['participant'])['mascot'],'xp':json.loads(p['participant'])['xp'],'mine':p['student_id']==actor['studentId']}for p in online],
                'settlementPending':event['status']!='open' and not event['settled']}

    def read(self,key,actor,view,now,**kwargs):
        def work():
            self._authorize(actor);revision,state=self._load(key)
            if state.get('_compacted'):raise RoomError('Boss history is held by account authority',410)
            seconds=finite_time(now)//1000
            if actor.get('generation')!=OBSERVER:
                self.db.execute('UPDATE boss_members SET last_seen=? WHERE event_id=? AND student_id=? AND last_seen<?',(seconds,state['room']['id'],actor['studentId'],seconds-15))
            return {'revision':revision,'room':self._view(state,actor,seconds)}
        return self.transaction(work)

    def command(self,key,actor,command_id,expected_revision,body,reducer,now,*,legacy=False):
        command_key(command_id);bounded(body);seconds=finite_time(now)//1000
        def work():
            if actor.get('generation')==OBSERVER:raise RoomError('Boss admission required',403)
            member_key=super(BossRoomStore,self)._authorize(actor);revision,state=self._load(key)
            if state.get('_compacted'):raise RoomError('Boss archived',410)
            if state['room']['status']=='open'and body.get('action')!='leave':
                profile=self.db.execute('SELECT active FROM room_boss_profiles WHERE student_id=?',(actor['studentId'],)).fetchone()
                if not profile or not profile[0]:raise RoomError('Boss admission closed',403)
            signature=fingerprint(body)
            previous=self.db.execute('SELECT signature,response FROM room_commands_v1 WHERE actor=? AND command_id=?',(member_key,command_id)).fetchone()
            if previous:
                if previous[0]!=signature:raise RoomError('Boss command reused',409)
                result=json.loads(previous[1])
                return {**result,'room':self._view(state,actor,seconds)}
            if expected_revision is not None and revision!=expected_revision:raise RoomError('Boss revision changed',409)
            event=state['room']['id'];action=body.get('action');answer=None
            if action=='leave':
                self.db.execute('UPDATE room_boss_profiles SET active=0 WHERE student_id=?',(actor['studentId'],))
            elif action in ('answer','advance'):
                try:
                    if action=='answer':answer=core.answer(self.db,event,actor['studentId'],body.get('requestKey'),body.get('questionId'),body.get('answer'),seconds,matches)
                    self._issue(event,actor['studentId'],seconds)
                    if answer and not answer['replayed']:
                        self.db.execute('UPDATE boss_members SET current_issued=? WHERE event_id=? AND student_id=? AND current_id IS NOT NULL',(seconds+3,event,actor['studentId']))
                except ValueError as error:raise RoomError(str(error),409)from error
            else:raise RoomError('Invalid Boss command')
            self.db.execute('UPDATE room_state_v1 SET revision=revision+1 WHERE singleton=1')
            self._finalize(key,state,seconds)
            response={'revision':revision+1,'answer':answer}
            self.db.execute('INSERT INTO room_commands_v1 VALUES(?,?,?,?)',(member_key,command_id,signature,packed(response)))
            return {**response,'room':self._view(state,actor,seconds)}
        return self.transaction(work)

    def _finalize(self,key,state,now):
        event=self.db.execute('SELECT * FROM boss_events WHERE id=?',(state['room']['id'],)).fetchone()
        if event['status']=='open' and now>=event['closes_at']:
            self.db.execute("UPDATE boss_events SET status='expired' WHERE id=?",(event['id'],))
        event=dict(self.db.execute('SELECT * FROM boss_events WHERE id=?',(event['id'],)).fetchone())
        if event['status']=='open' or event['settled']:return
        if self.db.execute('SELECT 1 FROM room_outbox_v1 WHERE acknowledged=0 LIMIT 1').fetchone():return
        progress=state['_final'];members=self.db.execute('SELECT m.student_id,m.grade,m.submitted,m.correct,m.answer_seconds,m.issued,m.resolved,m.timed_out,g.generation FROM boss_members m JOIN room_members_v1 g ON g.student_id=m.student_id WHERE m.student_id>? ORDER BY m.student_id LIMIT ?',(progress['last'],PAGE)).fetchall()
        page=[dict(row)for row in members]
        head={k:event[k]for k in ('id','boss','day','slot','opens_at','closes_at','max_hp','hp','status','final_student','bank_revision','deck_mode')}
        payload={'protocol':1,'game':'boss','snapshot':{'game':'boss','room':{'id':event['id']}},'head':head,
                 'part':progress['part'],'previousChain':progress['chain'],'members':page,'final':not bool(page)}
        payload['chain']=fingerprint([progress['chain'],page])
        event_id=key+':boss:1:'+('final'if not page else str(progress['part']))
        raw=bounded(payload);signature=fingerprint(payload)
        self.db.execute('INSERT OR IGNORE INTO room_outbox_v1(event_id,signature,payload) VALUES(?,?,?)',(event_id,signature,raw))

    def advance(self,key,reducer,now):
        seconds=finite_time(now)//1000
        def work():
            revision,state=self._load(key)
            if state.get('_compacted'):return {'revision':revision}
            rows=self.db.execute('SELECT student_id FROM boss_members WHERE current_id IS NOT NULL AND current_issued<=? ORDER BY current_issued,student_id LIMIT 32',(seconds-60,)).fetchall()
            for row in rows:self._issue(state['room']['id'],row[0],seconds)
            if rows:self.db.execute('UPDATE room_state_v1 SET revision=revision+1 WHERE singleton=1')
            self._finalize(key,state,seconds)
            return {'revision':revision+int(bool(rows))}
        return self.transaction(work)

    def acknowledge(self,key,event_id,signature,receipt,*,now=None):
        if receipt.get('accepted')is not True or receipt.get('eventId')!=event_id:raise RoomError('Invalid Boss receipt',409)
        def work():
            _,state=self._load(key)
            old=self.db.execute('SELECT signature,payload,acknowledged,receipt FROM room_outbox_v1 WHERE event_id=?',(event_id,)).fetchone()
            if not old or old[0]!=signature:raise RoomError('Unknown Boss receipt',409)
            if old[2]:
                if old[3]!=packed(receipt):raise RoomError('Boss receipt changed',409)
                return {'acknowledged':True}
            payload=json.loads(old[1]);progress=state['_final']
            if payload['part']!=progress['part']or payload['previousChain']!=progress['chain']:raise RoomError('Boss receipt reordered',409)
            self.db.execute('UPDATE room_outbox_v1 SET acknowledged=1,receipt=? WHERE event_id=?',(packed(receipt),event_id))
            if payload['final']:
                self.db.execute('UPDATE boss_events SET settled=1 WHERE id=?',(state['room']['id'],))
                self.db.execute("INSERT OR IGNORE INTO room_delivery_v1 VALUES('retention',?,?,0)",(event_id,finite_time(now)+RETENTION_MS))
            else:
                state['_final']={'part':progress['part']+1,'last':payload['members'][-1]['student_id'],'chain':payload['chain']}
                self.db.execute('UPDATE room_state_v1 SET payload=? WHERE singleton=1',(packed(state),))
            self._finalize(key,state,finite_time(now)//1000)
            return {'acknowledged':True}
        return self.transaction(work)

    def directory_work(self,*args):return None,None

    def common(self,key,now):
        """Read a shared public board once per change, not once per socket."""
        _,state=self._load(key);rid=state['room']['id'];seconds=now//1000
        if state['room']['status']!='open':return None
        ranking=self.db.execute('SELECT student_id,grade,correct,answer_seconds FROM boss_members WHERE event_id=? AND submitted>0 ORDER BY grade,correct DESC,answer_seconds,student_id',(rid,)).fetchall()
        boards={};ranks={};counts={}
        for row in ranking:
            grade=row['grade'];counts[grade]=counts.get(grade,0)+1
            if row['correct']>0:ranks[row['student_id']]=counts[grade]
            board=boards.setdefault(grade,[])
            if len(board)<50:
                profile=json.loads(self.db.execute('SELECT participant FROM room_boss_profiles WHERE student_id=?',(row['student_id'],)).fetchone()[0])
                board.append({'sid':row['student_id'],'name':profile['name'],'damage':row['correct'],'seconds':row['answer_seconds']})
        online=self.db.execute('SELECT m.student_id,p.participant FROM boss_members m JOIN room_boss_profiles p ON p.student_id=m.student_id AND p.active=1 WHERE m.last_seen>=? ORDER BY m.last_seen DESC,m.student_id LIMIT 6',(seconds-ONLINE_GRACE_SECONDS,)).fetchall()
        count=self.db.execute('SELECT count(*) FROM boss_members m JOIN room_boss_profiles p ON p.student_id=m.student_id AND p.active=1 WHERE m.last_seen>=?',(seconds-ONLINE_GRACE_SECONDS,)).fetchone()[0]
        players=[{'sid':p['student_id'],**{k:json.loads(p['participant'])[k]for k in ('name','mascot','xp')}}for p in online]
        return {'base':{'id':rid,'status':'open','hp':state['room']['hp'],'maxHp':100,'closesAt':state['room']['event']['closes_at']*1000,'playersOnline':count},
                'players':players,'boards':boards,'ranks':ranks,'serverTime':now}

    def retain(self,key,now):
        def work():
            _,state=self._load(key)
            due=self.db.execute("SELECT due_at FROM room_delivery_v1 WHERE kind='retention'").fetchone()
            if not due or state.get('_compacted'):return None
            if due[0]>now:return due[0]
            event=self.db.execute('SELECT settled FROM boss_events WHERE id=?',(state['room']['id'],)).fetchone()
            if not event[0]or self.db.execute('SELECT 1 FROM room_outbox_v1 WHERE acknowledged=0 LIMIT 1').fetchone():return now+300000
            for table in ('boss_decks','room_boss_pins','boss_answers','boss_timeouts','boss_issued','room_commands_v1'):
                self.db.execute('DELETE FROM '+table)
            self.db.execute('UPDATE boss_members SET current_id=NULL,current_payload=NULL,current_issued=NULL')
            self.db.execute("UPDATE room_outbox_v1 SET payload='{}' WHERE acknowledged=1")
            state['_compacted']=True
            self.db.execute('UPDATE room_state_v1 SET payload=? WHERE singleton=1',(packed(state),))
            self.db.execute("DELETE FROM room_delivery_v1 WHERE kind='retention'")
            return None
        return self.transaction(work)
