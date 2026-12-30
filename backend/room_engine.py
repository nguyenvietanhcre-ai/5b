"""Existing Duel/group rules executed with one room, no account connection.

The server bridge supplies immutable question/participant snapshots. Terminal
events are proposals for the authoritative account ledger, never local grants.
"""
from copy import deepcopy
import json
from .arena import Arena, ArenaError
from .group_game_bots import BotGroupGames
from .room_protocol import RoomError, TERMINAL, fingerprint, packed


class IsolatedGroup(BotGroupGames):
    def __init__(self, room, now):
        super().__init__(clock=lambda: now)
        self.room = room

    def _load(self, db, rid):
        if rid != self.room['id']:
            raise RoomError('Room route mismatch', 403)
        return self.room

    def _save(self, db, room, now):
        if room is not self.room:
            raise RoomError('Room ownership mismatch', 403)

    def _replay(self, *args):
        return None  # Outer RoomStore owns actor/command idempotency atomically.

    def _remember(self, *args):
        pass

    def _notify_disbanded(self, db, room, sid):
        # Main delivers owner-bound notifications in the settlement transaction.
        room['disbandedBy'] = sid

    def _finish(self, db, room, now, reason, winner=None):
        if room['status'] in TERMINAL:
            return
        if room['status'] == 'playing':
            self._account_time(room, now)
        room.update(status='finished', endReason=reason, winnerId=winner, finishedAt=now, nextAt=None)
        ranked = sorted(room['players'], key=lambda p: (p['studentId'] != winner if winner is not None else False,
                         p['forfeited'], -p['correct'], p['totalTimeMs'], p['lastStepAt'], p['seat']))
        room['rankings'] = [{'studentId': p['studentId'], 'rank': n, 'points': 0,
                            'correct': p['correct'], 'totalTimeMs': p['totalTimeMs']}
                           for n, p in enumerate(ranked, 1)]
        room['settlementPending'] = True


class RoomEngine:
    @staticmethod
    def decorate(state, actor, public, account_result):
        if account_result is None:
            return public
        if state['game'] == 'duel':
            if public['status'] == 'finished':
                public['result'] = {**public.get('result',{}),**deepcopy(account_result)}
                public['result'].pop('settlementPending',None)
        elif state['game'] in ('capture_flag', 'animal_race'):
            public = deepcopy(account_result)
        public['settlementPending'] = False
        return public

    @staticmethod
    def _normalize(state):
        if state['game'] == 'duel' and state['room'].get('playMode')!='bot':
            for player in state['room']['players'].values():
                player['answers'] = {int(k): v for k, v in player['answers'].items()}

    @staticmethod
    def _duel(state):
        arena = Arena()
        room = state['room']
        arena.rooms[room['code']] = room
        return arena, room

    @staticmethod
    def touch(state, actor, now):
        if state['game'] != 'duel' or state['room'].get('playMode')=='bot' or state['room']['status'] in TERMINAL:
            return False
        member = state['members'].get(str(actor['studentId']))
        if member is None:
            raise RoomError('Room membership required', 403)
        player = state['room']['players'][member['token']]
        # Persist at most once per 45 seconds, independently of socket ping
        # frequency. Presence does not invalidate an answer's gameplay revision.
        if now / 1000 - player['seen'] < 45:
            return False
        player['seen'] = now / 1000
        return True

    def admit(self, state, actor, participant, now):
        room = state['room']
        sid = str(actor['studentId'])
        if sid in state['members'] or room['status'] != 'waiting':
            raise RoomError('Room admission closed', 409)
        if participant.get('grade') != room['grade']:
            raise RoomError('Grade mismatch', 403)
        if state['game'] == 'duel':
            arena, _ = self._duel(state)
            data = {'action': 'join', 'code': room['code'], 'sourcePool': room['sourcePool'],
                    'name': participant['name'], 'grade': participant['grade'],
                    'accountId': participant['accountId'], 'stats': participant['stats']}
            data['_autoStartPublic'] = participant.get('_autoStartPublic') is True
            entered = arena.handle(data, now=now / 1000)
            room['players'][participant['token']] = room['players'].pop(entered['token'])
        elif state['game'] in ('capture_flag', 'animal_race'):
            service = IsolatedGroup(room, now)
            service._tick(None, room, now)
            if room.get('playMode') == 'bot' or room['status'] != 'waiting':
                raise RoomError('Room admission closed', 409)
            if sum(not p.get('isBot') for p in room['players']) >= 5:
                raise RoomError('Room is full', 409)
            if len(room['players']) >= 5:
                room['players'].remove(next(p for p in room['players'] if p.get('isBot')))
            room['players'].append({'studentId': actor['studentId'], 'name': participant['name'],
                'mascot': participant['mascot'], 'xp': participant['xp'], 'seat': len(room['players']),
                'steps': 0, 'correct': 0, 'totalTimeMs': 0, 'lastStepAt': now,
                'answered': False, 'answerCorrect': None, 'forfeited': False})
            for seat, member in enumerate(room['players']):
                member['seat'] = seat
            if len(room['players']) == 5:
                room['hostDecision'] = True
            if room.get('hostDecision'):
                service._tick(None, room, now)
        else:
            raise RoomError('Room admission engine not enabled', 503)
        state['members'][sid] = deepcopy(participant)
        return state, self.view(state, actor, now)

    @staticmethod
    def event(state):
        if state['room']['status'] not in TERMINAL:
            return None
        # Duel answers use integer indexes in the Python engine, whereas JSON
        # object keys are strings. Canonicalize before either hash, including
        # rounds 10..19 whose lexical/numeric key orders differ on the wire.
        snapshot=json.loads(packed(state))
        return {'protocol': 1, 'game': state['game'], 'snapshot': snapshot,
                'snapshotHash': fingerprint(snapshot)}

    @staticmethod
    def view(state, actor, now):
        if state.get('_compacted'):
            raise RoomError('Final history is held by account authority', 410)
        RoomEngine._normalize(state)
        if state['room'].get('playMode')=='bot' and state['game']=='duel':
            from .room_bot import view
            return view(state,actor,now)
        room = state['room']
        sid = str(actor['studentId'])
        if sid not in state['members']:
            raise RoomError('Room membership required', 403)
        if state['game'] == 'duel':
            result = Arena._view(room, state['members'][sid]['token'], now / 1000)
        elif state['game'] in ('capture_flag', 'animal_race'):
            if not any(p['studentId'] == actor['studentId'] for p in room['players']):
                raise RoomError('Room membership required', 403)
            result = BotGroupGames.view(room, actor['studentId'], now)
        else:
            raise RoomError('Room engine not enabled', 503)
        if room['status'] in TERMINAL:
            result['settlementPending'] = True
            if state['game']=='duel' and isinstance(result.get('result'),dict):
                result['result']['points']=0
                result['result']['settlementPending']=True
        return result

    def command(self, state, actor, body, now):
        self._normalize(state)
        if state['room'].get('playMode')=='bot' and state['game']=='duel':
            from .room_bot import command
            state,public=command(state,actor,body,now)
            return state,public,self.event(state)
        action = body.get('action')
        if action not in ('state', 'answer', 'next', 'leave', 'accept', 'emote', 'start', 'wait'):
            raise RoomError('Invalid room action')
        # Do not mutate a finalized snapshot. Its stable event signature remains
        # available until the account bridge acknowledges the settlement.
        if state['room']['status'] in TERMINAL:
            return state, self.view(state, actor, now), self.event(state)
        if state['game'] == 'duel':
            arena, room = self._duel(state)
            member = state['members'].get(str(actor['studentId']))
            if member is None:
                raise RoomError('Room membership required', 403)
            payload = {k: body[k] for k in ('action', 'index', 'answer', 'emote') if k in body}
            payload.update(code=room['code'], token=member['token'], sourcePool=room['sourcePool'])
            try:
                arena.handle(payload, now=now / 1000)
            except ArenaError as error:
                raise RoomError(str(error), error.status) from error
        elif state['game'] in ('capture_flag', 'animal_race'):
            service = IsolatedGroup(state['room'], now)
            if action == 'state':
                service._member(state['room'], actor['studentId'])
                service._tick(None, state['room'], now)
            elif action in ('answer', 'leave', 'start', 'wait'):
                try:
                    service.mutate(None, {'student_id': actor['studentId']}, state['room']['id'],
                                   {**body, 'requestKey': 'room-runtime-command'}, action)
                except ValueError as error:
                    raise RoomError(str(error), getattr(error, 'status', 400)) from error
            else:
                raise RoomError('Invalid group action')
        else:
            raise RoomError('Room engine not enabled', 503)
        if state['game'] in ('capture_flag', 'animal_race') and action == 'leave':
            # Existing group rules remove a waiting guest immediately. Return
            # its leave receipt, then deny subsequent reads/new round access.
            if not any(p['studentId'] == actor['studentId'] for p in state['room']['players']):
                state['members'].pop(str(actor['studentId']), None)
                return state, BotGroupGames.view(state['room'], actor['studentId'], now), self.event(state)
        return state, self.view(state, actor, now), self.event(state)

    def advance(self, state, now):
        self._normalize(state)
        if state['room']['status'] in TERMINAL:
            return state, self.event(state)
        if state['room'].get('playMode')=='bot' and state['game']=='duel':
            from .room_bot import advance
            state=advance(state,now)
            return state,self.event(state)
        if state['game'] == 'duel':
            arena, _ = self._duel(state)
            arena._cleanup(now / 1000)
        elif state['game'] in ('capture_flag', 'animal_race'):
            IsolatedGroup(state['room'], now)._tick(None, state['room'], now)
        else:
            raise RoomError('Room engine not enabled', 503)
        return state, self.event(state)

    @staticmethod
    def due(state):
        room, game = state['room'], state['game']
        if room['status'] in TERMINAL:
            return None
        if game=='boss':
            values=[room['event']['closes_at']*1000,room.get('nextDue')]
            return min(v for v in values if v is not None)
        if game=='duel' and room.get('playMode')=='bot':return int(room['expiresAt']*1000)
        if game == 'duel':
            values = [room['expiresAt']]
            if room['status'] == 'waiting':
                values.append(room['created'] + 300)
            elif room['status'] == 'challenged':
                values.append(room['challengeUntil'])
            elif room['status'] == 'preparing':
                values.append(room['readyAt'])
            elif room['status'] == 'playing':
                values.append(room.get('nextAt') if room['resolved'] else room.get('defenseUntil') or room['deadline'])
            if room['status'] in ('preparing', 'playing') and not arena_decided(room):
                values.extend(p['seen'] + room['disconnectAfter'] + .001 for p in room['players'].values())
            return min(int(v * 1000) for v in values if v is not None)
        if game in ('capture_flag', 'animal_race'):
            values = []
            if room['status'] == 'waiting':
                if room.get('hostId') and room.get('hostDecision'):
                    return None
                values.append(room.get('fillAt', room['createdAt'] + 30000) if room.get('hostId') else room['createdAt'] + 300000)
            if room['status'] == 'playing':
                values.append(room['deadline'])
                values.extend(p['botAt'] for p in room['players'] if p.get('isBot') and not p['answered'])
            if room['status'] == 'intermission':
                values.append(room['nextAt'])
            return min(values) if values else None
        return None


def arena_decided(room):
    return room.get('resolved') and (room['index'] == 19 or any(p['hp'] == 0 for p in room['players'].values()))
