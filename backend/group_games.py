"""Durable, server-authoritative five-player games, separately gated question source.

All mutations, timer advances and XP settlement occur in one SQLite writer
transaction. No client clock, result, rank, identity or reward is trusted.
"""
import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import datetime, timezone, timedelta
from copy import deepcopy
from urllib.parse import parse_qs, urlsplit

from .game_engine_api import api
from .answers import matches, validate_rule, validate_choices, requires_choice, MAX_ANSWER
from .nickname_policy import safe_nickname

BASE = '/api/v1/group-games'
MODES = {'capture_flag': 'Cướp Cờ', 'animal_race': 'Đua Thú'}
ACTIVE = ('waiting', 'playing', 'intermission')
ROUND_MS = 60_000
BREAK_MS = 3_000
TARGET = 5
PLAYERS = 5
WAITING_MS = 300_000


def fail(message, status=400):
    raise api.APIError(message, status)


def request_key(body):
    value = body.get('requestKey')
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{8,100}', value):
        fail('Mã yêu cầu không hợp lệ.')
    return value


class QuestionSource:
    """Explicit separate bank. Never discovers old, paid, fixed or demo sources."""
    def __init__(self, questions=(), *, approved=False, qa_only=False, revision='unconfigured'):
        self.approved = approved
        self.qa_only = qa_only
        self.revision = revision
        self.questions = []
        seen = set()
        for raw in questions:
            q = deepcopy(raw)
            if not qa_only and (q.get('tier') != 'free' or q.get('reviewStatus') != 'approved'):
                raise ValueError('Public group games require explicit reviewed Free content')
            if q.get('purpose') != 'group-games' or type(q.get('grade')) is not int or q.get('grade') not in range(1, 6):
                raise ValueError('Separate group-games purpose and grade required')
            if not isinstance(q.get('id'), str) or not q['id'] or type(q.get('revision')) is not int or q['revision'] < 1:
                raise ValueError('Pinned source identity/revision required')
            identity = (q['id'], q['revision'])
            if identity in seen:
                raise ValueError('Duplicate source question identity')
            if not isinstance(q.get('text'), str) or not q['text'] or len(q['text']) > 10000:
                raise ValueError('Question text required')
            modes = q.get('modes', list(MODES))
            if not isinstance(modes, list) or not modes or any(not isinstance(mode,str) or mode not in MODES for mode in modes) or len(modes)!=len(set(modes)):
                raise ValueError('Invalid source modes')
            if q.get('responseMode') == 'choice':
                options = q.get('options')
                if not isinstance(options, list) or len(options) != 4 or len(set(options)) != 4 or any(not isinstance(x, str) or not x.strip() for x in options) or q.get('answer') not in options:
                    raise ValueError('Four distinct complete choices required')
                # Production source review must verify distractor rationale.
                if not qa_only:
                    validate_choices(q['answer'], options, q.get('choiceRationales'), q.get('answerTargets'))
            elif q.get('responseMode') == 'typed' and not requires_choice(q):
                validate_rule(q.get('answer'), q.get('answerKind', 'number'))
            else:
                raise ValueError('Single result typed, multiple results complete choice')
            q['modes'] = q.get('modes', list(MODES))
            self.questions.append(q)
            seen.add(identity)
        self._content_hash = self._fingerprint()

    def _fingerprint(self):
        return hashlib.sha256(json.dumps(self.questions,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

    def select(self, grade, mode):
        if not hmac.compare_digest(self._content_hash,self._fingerprint()):
            fail('Phiên bản nguồn game đã thay đổi, cần duyệt lại trước khi cấp trận.',503)
        result = [deepcopy(q) for q in self.questions if q['grade'] == grade and mode in q['modes']]
        if len(result) < TARGET:
            fail('Chưa đủ nguồn câu riêng đã được duyệt cho game này.', 503)
        secrets.SystemRandom().shuffle(result)
        return result


class GroupGames:
    def __init__(self, source=None, *, policy_approved=False, qa_only=False, clock=None):
        self.source = source or QuestionSource()
        self.policy_approved = policy_approved
        self.qa_only = qa_only
        self.clock = clock or (lambda: int(time.time() * 1000))

    def enabled(self):
        return bool(self.policy_approved and (self.source.approved or self.qa_only and self.source.qa_only))

    def catalogue(self, grade):
        source_ready = self.source.approved or self.qa_only and self.source.qa_only
        modes = []
        for key, title in MODES.items():
            if key != 'capture_flag':continue
            enough = sum(q['grade'] == grade and key in q['modes'] for q in self.source.questions) >= TARGET
            modes.append({'key': key, 'title': title, 'mapCount': 10, 'ready': self.enabled() and enough})
        ready = self.enabled() and any(m['ready'] for m in modes)
        return {'curriculumWeek':getattr(self.source,'curriculum_week',None),'enabled': self.enabled(), 'ready': ready,
                'reason': '' if ready else 'Game đang chờ nguồn câu hỏi và chính sách lượt chơi được duyệt.',
                'modes': modes, 'rules': {'players': PLAYERS, 'target': TARGET, 'roundSeconds': 60, 'intermissionSeconds': 3},
                'policyStatus': getattr(self.source,'policy_status','qa-only' if self.qa_only else 'approved' if self.policy_approved else 'pending'),
                'sourceStatus': getattr(self.source,'public_status','qa-only' if self.source.qa_only else 'approved' if source_ready else 'pending')}

    @staticmethod
    def _save(db, room, now):
        from .group_question_snapshots import pack
        payload=pack(room)
        stored=db.execute('SELECT status,payload_json FROM group_game_rooms WHERE id=?',(room['id'],)).fetchone()
        if stored and stored['status']==room['status'] and stored['payload_json']==payload:return
        db.execute('UPDATE group_game_rooms SET status=?,payload_json=?,updated_at=? WHERE id=?',
                   (room['status'],payload,now,room['id']))

    @staticmethod
    def _load(db, rid):
        row = db.execute('SELECT payload_json FROM group_game_rooms WHERE id=?', (rid,)).fetchone()
        if not row:
            fail('Phòng không tồn tại.', 404)
        from .group_question_snapshots import hydrate
        return hydrate(db,json.loads(row['payload_json']))

    @staticmethod
    def _member(room, sid):
        player = next((p for p in room['players'] if p['studentId'] == sid), None)
        if player is None:
            fail('Em không thuộc phòng này.', 403)
        return player

    @staticmethod
    def _signature(action, body):
        filtered = {k: v for k, v in body.items() if k in ('mode', 'code', 'round', 'answer', 'composition')}
        canonical = json.dumps([action, filtered], ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        return hashlib.sha256(canonical.encode()).hexdigest()

    def _replay(self, db, sid, key, signature):
        row = db.execute('SELECT * FROM group_game_requests WHERE student_id=? AND request_key=?', (sid, key)).fetchone()
        if row:
            if row['signature'] != signature:
                fail('Mã yêu cầu đã được dùng cho lựa chọn khác.', 409)
            return self._load(db, row['room_id'])

    @staticmethod
    def _remember(db, sid, key, signature, rid):
        db.execute('INSERT INTO group_game_requests VALUES (?,?,?,?)', (sid, key, signature, rid))

    def _notify_disbanded(self, db, room, sid):
        for member in room['players']:
            if member.get('isBot') or member['studentId'] == sid:
                continue
            account = db.execute('SELECT account_id FROM students WHERE id=?', (member['studentId'],)).fetchone()
            if account:
                db.execute("INSERT INTO notifications(account_id,kind,title,body,sender_name,sender_role,created_at) VALUES (?,'staff_message','Chủ phòng đã giải tán phòng',?,'5BMath','system',?)", (account[0], MODES[room['mode']] + ' · Phòng ' + room['code'] + ' đã đóng. Em có thể về sảnh để tìm trận khác.', api.stamp()))

    def _start_round(self, room, start):
        room['status'] = 'playing'
        room['round'] += 1
        room['startedAt'] = start
        room['deadline'] = start + ROUND_MS
        room['nextAt'] = None
        for player in room['players']:
            if room.get('hasCompanions') and player.get('isBot'):
                player['botAt']=start+secrets.randbelow(35000)+5000
                player['botPlannedCorrect']=secrets.randbelow(100)<65
            player['answered'] = False
            player['answerCorrect'] = None

    def _bot_answer(self,room,player,at):
        if player['answered']: return
        player.update(answered=True,answerCorrect=player['botPlannedCorrect'])
        if player['answerCorrect']:
            player['correct']+=1;player['steps']=player['correct'];player['lastStepAt']=at
        player['totalTimeMs']+=at-room['startedAt']

    def _settle_round(self,db,room,at):
        winners=[p for p in room['players'] if p['steps']>=TARGET]
        if winners:
            winner=min(winners,key=lambda p:(p['lastStepAt'],p['seat']))
            self._finish(db,room,at,'target_reached',winner['studentId'])
        elif all(p['answered'] or p['forfeited'] for p in room['players']):
            self._account_time(room,at);room.update(status='intermission',nextAt=at+BREAK_MS)

    @staticmethod
    def _account_time(room, end):
        for p in room['players']:
            if not p['answered']:
                p['totalTimeMs'] += min(ROUND_MS, max(0, end - room['startedAt']))
                p['answered'] = True
                p['answerCorrect'] = False

    def _finish(self, db, room, now, reason, winner=None):
        if room['status'] in ('finished','cancelled'): return
        if room['status'] == 'playing':
            self._account_time(room, now)
        room.update(status='finished', endReason=reason, winnerId=winner, finishedAt=now, nextAt=None)
        ranked = sorted(room['players'], key=lambda p: (p['studentId'] != winner if winner is not None else False,
                         p['forfeited'], -p['correct'], p['totalTimeMs'], p['lastStepAt'], p['seat']))
        room['rankings'] = []
        for rank, p in enumerate(ranked, 1):
            points = max(0,4-rank) if winner is not None and reason == 'target_reached' and not p.get('isBot') else 0
            if room.get('hasCompanions') and points:
                day_start = int((datetime.fromtimestamp(now/1000, timezone(timedelta(hours=7))).replace(hour=0,minute=0,second=0,microsecond=0)).timestamp()*1000)
                used = db.execute("SELECT COALESCE(SUM(r.points),0) FROM group_game_rewards r JOIN group_game_rooms g ON g.id=r.room_id WHERE r.student_id=? AND r.awarded_at>=? AND r.awarded_at<? AND json_extract(g.payload_json,'$.hasCompanions')=1", (p['studentId'],day_start,day_start+86400000)).fetchone()[0]
                points = min(points,max(0,20-used))
            room['rankings'].append({'studentId': p['studentId'], 'rank': rank, 'points': points,
                                    'correct': p['correct'], 'totalTimeMs': p['totalTimeMs']})
        # Persist result and rewards in this same DB transaction. Duplicate
        # polls/retries/restarts find either both or neither, never half an award.
        self._save(db, room, now)
        for result in room['rankings']:
            if not result['points']:
                continue
            inserted = db.execute('INSERT OR IGNORE INTO group_game_rewards VALUES (?,?,?,?,?,?)',
                (room['id'], result['studentId'], room['mode'], result['rank'], result['points'], now)).rowcount
            if inserted:
                db.execute('UPDATE student_companions SET xp=MIN(1000000000,xp+?) WHERE student_id=?',
                           (result['points'], result['studentId']))

    def _tick(self, db, room, now):
        if room['status'] == 'waiting' and room.get('hostId'):
            if now >= room.get('fillAt', room['createdAt']+30000) or room.get('hostDecision'):
                while len(room['players']) < PLAYERS:
                    seat = len(room['players'])
                    room['players'].append({'studentId': min([p['studentId'] for p in room['players']]+[0])-1,'name':['Thỏ Cà Rốt','Cáo Lá Phong','Cú Mê Sách','Mầm Sách','Mèo Lá Nhỏ'][seat], 'isBot':True,'mascot':['rabbit','fox','owl','sprout','cat'][seat], 'xp':0,'seat':seat,'steps':0,'correct':0,'totalTimeMs':0,'lastStepAt':now,'answered':False,'answerCorrect':None,'forfeited':False})
                room['hostDecision']=True
            self._save(db,room,now)
            return
        if room['status'] == 'waiting' and now >= room['createdAt'] + WAITING_MS:
            room.update(status='cancelled', endReason='waiting_expired', winnerId=None)
        # Advance from server boundaries, never from a poll-dependent new clock.
        while True:
            if room['status'] == 'playing' and room.get('hasCompanions'):
                pending=sorted((p for p in room['players'] if p.get('isBot') and not p['answered']),key=lambda p:(p['botAt'],p['seat']))
                if pending and pending[0]['botAt']<=min(now,room['deadline']-1):
                    p=pending[0]; self._bot_answer(room,p,p['botAt']); self._settle_round(db,room,p['botAt']); continue
            if room['status'] == 'playing' and now >= room['deadline']:
                self._account_time(room, room['deadline'])
                room.update(status='intermission', nextAt=room['deadline'] + BREAK_MS)
            elif room['status'] == 'intermission' and now >= room['nextAt']:
                if room['round'] >= len(room['questions']):
                    self._finish(db, room, room['nextAt'], 'source_exhausted')
                    break
                self._start_round(room, room['nextAt'])
            else:
                break
        self._save(db, room, now)

    def _active(self, db, sid, now):
        for row in db.execute("SELECT payload_json FROM group_game_rooms WHERE status IN ('waiting','playing','intermission')").fetchall():
            room = self._load(db,json.loads(row[0])['id'])
            self._tick(db, room, now)
            if room['status'] in ACTIVE and any(p['studentId'] == sid and not p['forfeited'] for p in room['players']):
                return room

    def enter(self, db, session, body, action, grade):
        if not self.enabled():
            fail('Game chưa mở: cần duyệt nguồn câu hỏi và chính sách lượt chơi.', 503)
        now, sid = self.clock(), session['student_id']
        key = request_key(body)
        signature = self._signature(action, body)
        repeated = self._replay(db, sid, key, signature)
        if repeated:
            self._member(repeated, sid)
            self._tick(db, repeated, now)
            return self.view(repeated, sid, now)
        if self._active(db, sid, now):
            fail('Em đang có phòng chơi. Hãy quay lại hoặc rời phòng trước.', 409)
        if action == 'create':
            mode = body.get('mode')
            if mode not in MODES:
                fail('Game không hợp lệ.')
            questions = self.source.select(grade, mode)
            rid, code = secrets.token_hex(16), secrets.token_hex(4).upper()
            room = {'id': rid, 'code': code, 'mode': mode, 'grade': grade, 'createdAt': now,
                    'status': 'waiting', 'mapIndex': secrets.randbelow(10), 'round': 0, 'target': TARGET,
                    'players': [], 'questions': questions, 'deadline': None, 'nextAt': None,
                    'rankings': [], 'winnerId': None, 'endReason': None, 'sourceRevision': self.source.revision,
                    'hostId':sid,'fillAt':now+30000,'hostDecision':False}
            from .group_question_snapshots import prepare,seal,pack
            pinned=prepare(db,room)
            db.execute('INSERT INTO group_game_rooms VALUES (?,?,?,?,?,?,?)',
                       (rid, code, mode, grade, 'waiting', pack(room), now))
            if pinned is not None:seal(db,room,pinned)
        else:
            code = body.get('code')
            if not isinstance(code, str) or not re.fullmatch(r'[A-Za-z0-9]{8}', code):
                fail('Mã phòng không hợp lệ.')
            row = db.execute('SELECT id FROM group_game_rooms WHERE code=?', (code.upper(),)).fetchone()
            if not row:
                fail('Phòng không tồn tại.', 404)
            room = self._load(db, row['id'])
            self._tick(db, room, now)
            if room['status'] != 'waiting' or sum(not p.get('isBot') for p in room['players']) >= PLAYERS:
                fail('Phòng đã bắt đầu hoặc đã đủ người.', 409)
            if grade != room['grade']:
                fail('Người chơi cần cùng khối lớp.', 403)
        if len(room['players'])>=PLAYERS:
            bot=next((p for p in room['players'] if p.get('isBot')),None)
            if bot: room['players'].remove(bot)
        for seat,p in enumerate(room['players']): p['seat']=seat
        pet = db.execute('SELECT m.name,c.xp FROM student_companions c JOIN mascots m ON m.id=c.mascot_id WHERE c.student_id=?', (sid,)).fetchone()
        if not pet:
            fail('Hồ sơ linh vật chưa sẵn sàng.', 409)
        room['players'].append({'studentId': sid, 'name': safe_nickname(session['full_name']),
            'mascot': api.mascot_code(pet['name']), 'xp': pet['xp'], 'seat': len(room['players']),
            'steps': 0, 'correct': 0, 'totalTimeMs': 0, 'lastStepAt': now,
            'answered': False, 'answerCorrect': None, 'forfeited': False})
        if len(room['players']) == PLAYERS:
            room['hostDecision']=True
        if room.get('hostDecision'): self._tick(db,room,now)
        self._save(db, room, now)
        self._remember(db, sid, key, signature, room['id'])
        return self.view(room, sid, now)

    def mutate(self, db, session, rid, body, action):
        now, sid = self.clock(), session['student_id']
        key = request_key(body)
        signature = self._signature(action + ':' + rid, body)
        room = self._load(db, rid)
        repeated = self._replay(db, sid, key, signature)
        # A successful waiting-room leave removed membership. Its durable,
        # student-bound request row remains the proof for idempotent retry.
        if repeated and action == 'leave':
            self._tick(db, room, now)
            return self.view(room, sid, now)
        player = self._member(room, sid)
        self._tick(db, room, now)
        if repeated:
            return self.view(room, sid, now)
        if action in ('start','wait'):
            if room['status']!='waiting' or sid!=room.get('hostId'): fail('Chỉ chủ phòng được chọn bắt đầu hoặc chờ thêm.',403)
            if action=='wait':
                room.update(fillAt=now+30000,hostDecision=False)
            else:
                if not room.get('hostDecision'): fail('Phòng đang chờ thêm bạn.',409)
                composition=','.join(str(p['studentId']) for p in room['players'])
                if body.get('composition')!=composition: fail('Thành phần phòng đã thay đổi. Em hãy xem và xác nhận lại.',400)
                room['hasCompanions']=any(p.get('isBot') for p in room['players'])
                self._start_round(room,now)
            self._save(db,room,now)
            self._remember(db,sid,key,signature,rid)
            return self.view(room,sid,now)
        if action == 'leave':
            if room['status']=='waiting' and sid==room.get('hostId'):
                room.update(status='cancelled',endReason='host_disbanded',hostDecision=False)
                self._notify_disbanded(db, room, sid)
            elif room['status'] == 'waiting':
                room['players'] = [p for p in room['players'] if p['studentId'] != sid]
                for seat, p in enumerate(room['players']):
                    p['seat'] = seat
                if not room['players']:
                    room.update(status='cancelled', endReason='cancelled')
            elif room['status'] in ('playing', 'intermission'):
                player['forfeited'] = True
                if all(p['forfeited'] for p in room['players']):
                    self._finish(db, room, now, 'cancelled')
            self._save(db, room, now)
        else:
            if room['status'] != 'playing' or type(body.get('round')) is not int or body['round'] != room['round']:
                fail('Câu hỏi đã đóng hoặc chưa bắt đầu.', 409)
            if player['forfeited'] or player['answered']:
                fail('Em đã trả lời hoặc đã rời trận này.', 409)
            answer = body.get('answer')
            if not isinstance(answer, str) or not answer.strip() or len(answer) > MAX_ANSWER:
                fail('Nhập đáp án hợp lệ.')
            question = room['questions'][room['round'] - 1]
            correct = answer == question['answer'] if question['responseMode'] == 'choice' else matches(answer, question)
            player['answered'] = True
            player['answerCorrect'] = correct
            player['totalTimeMs'] += max(0, min(ROUND_MS, now - room['startedAt']))
            if correct:
                player['correct'] += 1
                player['steps'] = player['correct']
                player['lastStepAt'] = now
            if player['steps'] == TARGET:
                self._finish(db, room, now, 'target_reached', sid)
            elif all(p['answered'] or p['forfeited'] for p in room['players']):
                self._account_time(room, now)
                room.update(status='intermission', nextAt=now + BREAK_MS)
            self._save(db, room, now)
        self._remember(db, sid, key, signature, rid)
        return self.view(room, sid, now)

    @staticmethod
    def view(room, sid, now):
        public = {k: deepcopy(room.get(k)) for k in ('id', 'code', 'mode', 'grade', 'status', 'createdAt', 'mapIndex', 'round', 'deadline', 'nextAt', 'target', 'winnerId', 'endReason', 'rankings')}
        public['serverTime'] = now
        public.update(hostId=room.get('hostId'),hostDecision=room.get('hostDecision',False),fillAt=room.get('fillAt'),hasCompanions=room.get('hasCompanions',False))
        public['waitingExpiresAt'] = None if room.get('hostId') else room['createdAt'] + WAITING_MS
        public['public'] = room.get('public', True) is True and room.get('playMode', 'human') == 'human'
        public['meStudentId'] = sid
        # Project rank without changing seat order, engine state or rewards.
        # Match the existing final comparator; a finished winner retains its
        # persisted winner-priority position.
        ordered=sorted(room['players'],key=lambda p:(p['forfeited'],-p['correct'],p['totalTimeMs'],p['lastStepAt'],p['seat']))
        live_ranks={p['studentId']:rank for rank,p in enumerate(ordered,1)}
        if room['status'] in ('finished','cancelled') and room['rankings']:
            live_ranks.update({p['studentId']:p['rank'] for p in room['rankings']})
        public['players'] = []
        for p in room['players']:
            value = {k: p[k] for k in ('studentId', 'name', 'mascot', 'xp', 'seat', 'steps', 'correct', 'totalTimeMs', 'answered', 'forfeited')}
            if p['studentId'] == sid:
                value['answerCorrect'] = p['answerCorrect']
            value['isBot'] = p.get('isBot',False)
            value['mine'] = p['studentId'] == sid
            value['liveRank'] = live_ranks[p['studentId']]
            value['mascotXp'] = min(1000000000,p['xp'] + next((r['points'] for r in room['rankings'] if r['studentId'] == p['studentId']), 0))
            public['players'].append(value)
        for row in public['rankings']:
            row['mine'] = row['studentId'] == sid
            row['xpAward'] = row['points']
            member = next(p for p in public['players'] if p['studentId']==row['studentId'])
            row.update({k:member[k] for k in ('name','mascot','mascotXp','xp','forfeited')})
        public['question'] = None
        if room['status'] == 'playing':
            q = room['questions'][room['round']-1]
            public['question'] = {k: deepcopy(q[k]) for k in ('id', 'revision', 'text', 'responseMode', 'options', 'inputGuide', 'sampleDiagram','promptLines','optionDisplay','dataTable','curriculum') if k in q}
        return public


def leaderboard(db, query):
    kind = query.get('kind', ['mascot'])[0]
    if kind not in ('mascot', 'duel', 'boss', *MODES):
        fail('Loại bảng xếp hạng không hợp lệ.')
    try:
        offset = int(query.get('offset', ['0'])[0])
        limit = int(query.get('limit', ['20'])[0])
        if offset < 0 or not 1 <= limit <= 50:
            raise ValueError()
    except (ValueError, TypeError):
        fail('Phân trang không hợp lệ.')
    if kind == 'mascot':
        metric, params = 'SELECT student_id,xp points FROM student_companions', ()
    elif kind == 'duel':
        metric, params = 'SELECT student_id,SUM(delta) points FROM xp_events WHERE duel_player_id IS NOT NULL GROUP BY student_id', ()
    elif kind == 'boss':
        metric, params = 'SELECT student_id,SUM(correct) points,SUM(answer_seconds) seconds FROM boss_members WHERE submitted>0 GROUP BY student_id', ()
    else:
        metric, params = "SELECT r.student_id,SUM(r.points) points FROM group_game_rewards r JOIN group_game_rooms g ON g.id=r.room_id WHERE r.mode=? AND COALESCE(json_extract(g.payload_json,'$.hasCompanions'),0)=0 GROUP BY r.student_id", (kind,)
    rows = db.execute('WITH metric AS (' + metric + ') SELECT s.id,s.full_name,m.name mascot,c.xp,metric.points '
        'FROM metric JOIN students s ON s.id=metric.student_id '
        'JOIN student_companions c ON c.student_id=s.id JOIN mascots m ON m.id=c.mascot_id ' +
        ('ORDER BY metric.points DESC,metric.seconds ASC,s.id ASC' if kind == 'boss' else 'ORDER BY metric.points DESC,s.id ASC'), params).fetchall()
    results = [{'rank': n, 'studentId': row['id'], 'name': safe_nickname(row['full_name']),
                'mascot': api.mascot_code(row['mascot']), 'xp': row['xp'], 'points': row['points']} for n, row in enumerate(rows, 1)]
    from .boss_events import _decorations
    import time
    for item in results:item['bossBadges']=[b for b in _decorations(db,item['studentId'],int(time.time())) if b['active']]
    return {'kind': kind, 'top3': results[:3], 'items': results[3+offset:3+offset+limit],
            'offset': offset, 'limit': limit, 'total': len(results), 'hasMore': 3+offset+limit < len(results),
            'metricNotice': 'Đấu trí chỉ tính các sự kiện điểm có duel_player_id; không suy từ tổng XP linh vật.' if kind == 'duel' else ''}


def dispatch(handler, method, path, body):
    from . import game_claims as claims
    if method=='GET' and path==BASE+'/catalogue' and not getattr(handler.server,'local_test_games',None):
        from .group_snapshot import catalogue
        return catalogue(handler)
    if method=='POST' and path in (BASE+'/rooms',BASE+'/join',BASE+'/quick') and not getattr(handler.server,'local_test_games',None):
        from .game_bank_cache import warm
        warm(handler)
    snapshot=re.fullmatch(re.escape(BASE)+r'/rooms/([a-f0-9]{32})',path)
    if method=='GET' and snapshot and not getattr(handler.server,'local_test_games',None):
        from .group_snapshot import read
        result=read(handler,snapshot[1])
        if result is not None:return result
    # Even state GET advances authoritative timers and may settle a match.
    with api.connect(getattr(handler.server,'game_writes',handler.server.database_path), True) as db:
        session = api.read_session(handler, db)
        if not session:
            fail('Em hãy đăng nhập để tiếp tục.', 401)
        if method == 'POST' and (not api.same_origin(handler) or not hmac.compare_digest(handler.headers.get('X-CSRF-Token', ''), session['csrf_token'])):
            fail('Phiên đăng nhập cần được tải lại.', 403)
        from .system_settings import require_feature
        require_feature(db, 'leaderboard_open' if path == BASE + '/leaderboard' else 'arena_open')
        service = claims._group_service(handler)
        grade = api.grade_for_student(db, session['student_id'], session['birth_year'])
        query = parse_qs(urlsplit(handler.path).query)
        local_runtime=getattr(handler.server,'local_test_games',None)
        if local_runtime is not None and path!=BASE+'/leaderboard':
            if local_runtime.allowed(handler,group_games=True):
                service=local_runtime.group_games
            elif method=='GET' and path==BASE+'/catalogue':
                return {**GroupGames().catalogue(grade),'localTest':True,'sourceStatus':'localhost-required',
                        'reason':'Chế độ thử cục bộ chỉ mở nguồn game qua địa chỉ localhost đã cấu hình.',
                        'policyStatus':'pending-commercial'},200
            else:
                fail('Nguồn game thử cục bộ chỉ mở qua địa chỉ localhost đã cấu hình.',403)
        if method == 'GET' and path == BASE + '/catalogue':
            return service.catalogue(grade), 200
        if method == 'GET' and path == BASE + '/leaderboard':
            return leaderboard(db, query), 200
        if method == 'GET' and path == BASE + '/rooms':
            mode = query.get('mode', ['capture_flag'])[0]
            if mode not in MODES:
                fail('Game không hợp lệ.')
            rooms = []
            for row in db.execute("SELECT payload_json FROM group_game_rooms WHERE mode=? AND grade=? AND status='waiting'", (mode, grade)).fetchall():
                room = service._load(db,json.loads(row[0])['id']); service._tick(db, room, service.clock()); claims.sync_group(db, room)
                if (room['status'] == 'waiting' and room.get('public',True) and room.get('playMode','human')=='human'
                        and room.get('sourcePool',claims.pool(handler,db,mode))==claims.pool(handler,db,mode) and room['sourceRevision'] in getattr(service,'accepted_source_revisions',{service.source.revision})
                        and not any(p['studentId'] == session['student_id'] and not p.get('forfeited',False) for p in room['players'])):
                    rooms.append({k: room[k] for k in ('id', 'code', 'mode', 'status', 'grade')} | {'playerCount': sum(not p.get('isBot') for p in room['players'])})
            return {'rooms': rooms}, 200
        if method == 'POST' and path in (BASE + '/rooms', BASE + '/join',BASE+'/quick'):
            return claims.group_admission(handler,db,session,service,body,'quick' if path.endswith('/quick') else 'create' if path.endswith('/rooms') else 'join',grade),200
        match = re.fullmatch(re.escape(BASE) + r'/rooms/([a-f0-9]{32})(?:/(answer|leave|start|wait))?', path)
        if match:
            rid, action = match.groups()
            if method == 'GET' and not action:
                room = service._load(db, rid); service._member(room, session['student_id'])
                if room['status'] in ACTIVE and room.get('sourcePool',claims.pool(handler,db,room['mode']))!=claims.pool(handler,db,room['mode']):fail('Nguồn câu của phòng không mở ở địa chỉ truy cập này.',403)
                service._tick(db, room, service.clock())
                claims.sync_group(db,room)
                return {'room': service.view(room, session['student_id'], service.clock()),'gameClaim':claims.public(handler,db,claims._row(db,session['student_id']))}, 200
            if method == 'POST' and action:
                room=service._load(db,rid);service._member(room,session['student_id'])
                if room['status'] in ACTIVE and room.get('sourcePool',claims.pool(handler,db,room['mode']))!=claims.pool(handler,db,room['mode']):fail('Nguồn câu của phòng không mở ở địa chỉ truy cập này.',403)
                claims.guard_generation(handler,db,session,body,rid)
                view=service.mutate(db,session,rid,body,action);room=service._load(db,rid);claims.sync_group(db,room)
                return {'room':view,'gameClaim':claims.public(handler,db,claims._row(db,session['student_id']))},200
        fail('Đường dẫn game không tồn tại.', 404)
