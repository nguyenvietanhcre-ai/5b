"""Authoritative account-side settlement; caller holds the writer transaction.

Exposed only to the trusted Game Worker RPC bridge, never a browser route.
Existing XP/refund/discipline and group daily-cap rules remain authoritative.
"""
import hashlib
import json
from copy import deepcopy
from . import platform_api as api
from .arena import Arena
from .group_games import GroupGames
from .group_game_bots import BotGroupGames
from .room_engine import RoomEngine
from .room_protocol import RoomError, TERMINAL, fingerprint, packed, finite_time


def settle(db, event, now):
    now = finite_time(now)
    if not isinstance(event, dict) or set(event) != {'eventId', 'signature', 'payload'}:
        raise RoomError('Invalid settlement envelope')
    payload = event['payload']
    if isinstance(payload,dict)and payload.get('game')=='boss':
        from .room_boss_accounts import settle as settle_boss
        return settle_boss(db,event,now)
    if not isinstance(payload, dict) or payload.get('protocol') != 1 or fingerprint(payload) != event['signature']:
        raise RoomError('Invalid settlement signature', 409)
    state = deepcopy(payload.get('snapshot'))
    if not isinstance(state, dict) or payload.get('snapshotHash') != fingerprint(state):
        raise RoomError('Invalid room snapshot', 409)
    room, game = state.get('room'), state.get('game')
    if not isinstance(room, dict) or game != payload.get('game') or room.get('status') not in TERMINAL:
        raise RoomError('Only terminal rooms may settle', 409)
    route = db.execute('SELECT * FROM game_room_routes_v1 WHERE game=? AND room_id=?', (game, room.get('id'))).fetchone()
    if not route or route['owner'] != 'room-v1' or event['eventId'] != route['room_key'] + ':settlement:1':
        raise RoomError('Unknown room owner', 403)
    old = db.execute('SELECT signature,receipt_json FROM game_room_receipts_v1 WHERE event_id=?', (event['eventId'],)).fetchone()
    if old:
        if old[0] != event['signature']:
            raise RoomError('Conflicting settlement replay', 409)
        return json.loads(old[1])
    admissions = list(db.execute('SELECT student_id,generation,state,participant_json FROM game_room_admissions_v1 WHERE room_key=?', (route['room_key'],)))
    expected = {str(r['student_id']): json.loads(r['participant_json']) for r in admissions}
    actual_members = state.get('members', {})
    missing = set(expected) - set(actual_members)
    if not set(actual_members).issubset(expected) or any(r['state'] == 'active' and str(r['student_id']) in missing for r in admissions):
        raise RoomError('Settlement membership mismatch', 403)
    if any(actual_members[sid] != expected[sid] for sid in actual_members):
        raise RoomError('Settlement participant mismatch', 403)
    if room.get('sourcePool', route['source_pool']) != route['source_pool'] or room['grade'] != route['grade']:
        raise RoomError('Settlement source mismatch', 403)
    RoomEngine._normalize(state)
    results = {}
    if game=='duel' and room.get('playMode')=='bot':
        if len(actual_members)!=1:raise RoomError('BOT practice must have one human owner',403)
        results={sid:{'completed':room['status']=='finished','points':0,'ranked':False,'reason':room.get('endReason')} for sid in actual_members}
    elif game == 'duel':
        if missing and room['status'] != 'cancelled':
            raise RoomError('Unconfirmed duel member at finalization', 409)
        from .room_blueprints import register_duel_member
        for sid in actual_members:
            member = expected[sid]
            register_duel_member(db, route['room_key'], room, int(sid), member)
            record = db.execute('SELECT room_id FROM arena_members WHERE student_id=? AND token_hash=?',
                                (int(sid), hashlib.sha256(member['token'].encode()).hexdigest())).fetchone()
            if not record or record[0] != room['id']:
                raise RoomError('Unregistered duel member', 403)
        arena = Arena()
        arena.rooms[room['code']] = room
        # The isolated arena must not mark unrelated legacy rooms as orphans.
        api._settle_arena_results(db, arena, recover_orphans=False)
        for sid in actual_members:
            member = expected[sid]
            raw = db.execute('SELECT result_json FROM arena_members WHERE token_hash=?',
                             (hashlib.sha256(member['token'].encode()).hexdigest(),)).fetchone()[0]
            results[sid] = json.loads(raw) if raw else {'completed': False, 'points': 0, 'quotaRefunded': True}
    elif game in ('capture_flag', 'animal_race'):
        human = {str(p['studentId']) for p in room['players'] if not p.get('isBot')}
        # Waiting-room leavers can be absent from the final player array; they
        # still have registered admissions, but cannot receive a reward.
        if not human.issubset(expected):
            raise RoomError('Unregistered group member', 403)
        finalized = deepcopy(room)
        finalized.pop('settlementPending', None)
        service = BotGroupGames() if room.get('playMode') == 'bot' else GroupGames()
        if room['status'] == 'finished':
            finalized['status'] = 'playing'
            finalized['rankings'] = []
        from .group_question_snapshots import prepare, seal, pack
        pinned = prepare(db, finalized)
        db.execute('INSERT INTO group_game_rooms(id,code,mode,grade,status,payload_json,updated_at) VALUES(?,?,?,?,?,?,?)',
                   (room['id'], room['code'], game, room['grade'], finalized['status'], pack(finalized), now))
        if pinned is not None:
            seal(db, finalized, pinned)
        if room['status'] == 'finished':
            service._finish(db, finalized, room.get('finishedAt', now), room['endReason'], room.get('winnerId'))
        if room.get('disbandedBy') is not None:
            service._notify_disbanded(db, finalized, room['disbandedBy'])
        results = {sid: service.view(deepcopy(finalized), int(sid), now) for sid in expected}
    else:
        raise RoomError('Settlement engine not enabled', 503)
    from . import game_claims as claims
    for record in admissions:
        claim = claims._row(db, record['student_id'])
        if claim and claim['room_id'] == room['id'] and claim['claim_id'] == record['generation']:
            claims._close(db, claim)
        if str(record['student_id']) in missing and record['state'] == 'reserved':
            db.execute("UPDATE game_claim_requests SET status='rejected' WHERE student_id=? AND claim_id=?", (record['student_id'], record['generation']))
    db.execute("UPDATE game_room_admissions_v1 SET state='closed' WHERE room_key=?", (route['room_key'],))
    db.execute("UPDATE game_room_control_outbox_v1 SET acknowledged=1,payload_json='{}' WHERE room_key=? AND acknowledged=0", (route['room_key'],))
    db.execute('UPDATE game_room_routes_v1 SET status=? WHERE room_key=?', (room['status'], route['room_key']))
    receipt = {'eventId': event['eventId'], 'accepted': True, 'results': results}
    if not (game=='duel' and room.get('playMode')=='bot'):
        receipt['historyReady'] = True
        if game=='duel':
            from .room_receipts import pack_command
            receipt['roomViews'] = {sid:pack_command({'room':RoomEngine.view(state,{'studentId':int(sid)},now)})['room'] for sid in actual_members}
    db.execute('INSERT INTO game_room_receipts_v1 VALUES(?,?,?,?,?)',
               (event['eventId'], route['room_key'], event['signature'], packed(receipt), now))
    return receipt
