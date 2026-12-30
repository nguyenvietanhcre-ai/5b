"""Bounded account-side delivery/reconciliation for room admissions.

IO is performed by native/Worker adapters between read() and acknowledge().
Both account operations are short transactions; no Main transaction spans IO.
"""
import json
from . import game_claims as claims, platform_api as api
from .room_admission import pending, activate, reject_join_after_proof
from .room_protocol import RoomError, finite_time, command_key, packed, fingerprint


def read(db, now, limit=8):
    return pending(db, now, limit)


def acknowledge(db, item, result):
    current = db.execute('SELECT acknowledged,payload_json,kind FROM game_room_control_outbox_v1 WHERE control_id=? AND room_key=?', (item['control_id'], item['room_key'])).fetchone()
    if not current:
        raise RoomError('Unknown room control', 409)
    if current['acknowledged']:
        return {'acknowledged': True, 'replayed': True}
    if current['payload_json'] != item['payload_json'] or current['kind'] != item['kind']:
        raise RoomError('Room control changed', 409)
    if result.get('rejected'):
        if item['kind'] == 'admit_room':
            reject_join_after_proof(db, item['control_id'], result)
        else:
            reject_command_after_proof(db, item, result)
        return {'acknowledged': True, 'rejected': True}
    envelope = json.loads(item['payload_json'])
    if envelope.get('game')=='boss' and (item['kind']=='pin_boss_deck' or item['kind']=='initialize_room'):
        valid=result.get('identity')==item['room_key'] and (result.get('initialized')is True if item['kind']=='initialize_room' else result.get('pinned')is True and result.get('grade')==envelope['grade'] and result.get('start')==envelope['start'])
        if not valid:raise RoomError('Boss bootstrap not acknowledged',409)
        db.execute("UPDATE game_room_control_outbox_v1 SET acknowledged=1,payload_json='{}' WHERE control_id=?",(item['control_id'],))
        return {'acknowledged':True}
    if item['kind'] in ('initialize_room', 'admit_room'):
        actor = envelope['admissions'][0] if item['kind'] == 'initialize_room' else envelope['actor']
        activate(db, item['room_key'], actor, item['control_id'], result)
    elif item['kind'] == 'compat_command_room':
        actor = envelope['actor']
        route = db.execute('SELECT game,status,metadata_json FROM game_room_routes_v1 WHERE room_key=?',(item['room_key'],)).fetchone()
        status = result['room']['status']
        # Settlement may have completed during the RPC. A late ACK cannot
        # reopen a terminal route or overwrite its ledger receipt.
        if route and route['game']!='boss' and route['status'] not in ('finished','cancelled','expired','defeated'):
            metadata = json.loads(route['metadata_json'])
            players = result['room'].get('players',[])
            count = 2 if route['game']=='duel' else len(players)
            metadata.update(roomStatus=status,roomRevision=result['revision'],playersCount=count,
                            roomReady=status=='challenged' if route['game']=='duel' else status=='waiting' and count>=5)
            db.execute('UPDATE game_room_routes_v1 SET status=?,metadata_json=? WHERE room_key=?',(status,packed(metadata),item['room_key']))
            for claim in db.execute('SELECT * FROM game_claims WHERE game=? AND room_id=?',(route['game'],envelope['roomId'])).fetchall():
                payload=json.loads(claim['payload_json']);payload.update(metadata)
                db.execute('UPDATE game_claims SET payload_json=? WHERE student_id=? AND claim_id=?',(packed(payload),claim['student_id'],claim['claim_id']))
        if envelope['body']['action'] == 'accept':
            db.execute("UPDATE duels SET status='active',started_at=coalesce(started_at,?) WHERE ended_at IS NULL AND id IN(SELECT duel_id FROM arena_members WHERE room_id=?)", (api.stamp(), envelope['roomId']))
        elif envelope['body']['action'] == 'leave':
            claim = claims._row(db, actor['studentId'])
            if claim and claim['claim_id'] == actor['generation']:
                claims._close(db, claim, 'left')
            db.execute("UPDATE game_room_admissions_v1 SET state='closed' WHERE room_key=? AND student_id=? AND generation=?", (item['room_key'], actor['studentId'], actor['generation']))
        removed = (envelope['body']['action']=='leave' and route['game']in ('capture_flag','animal_race') and status=='waiting'
                   and not any(p['studentId']==actor['studentId'] for p in result['room']['players']))
        db.execute("UPDATE game_room_control_outbox_v1 SET acknowledged=1,payload_json='{}',response_json=? WHERE control_id=?", (packed(result) if removed else None,item['control_id']))
    else:
        raise RoomError('Unsupported room control', 503)
    return {'acknowledged': True, 'replayed': False}


def postpone(db, control_id, now):
    now = finite_time(now)
    row = db.execute('SELECT attempts FROM game_room_control_outbox_v1 WHERE control_id=? AND acknowledged=0', (control_id,)).fetchone()
    if row:
        delay = min(300000, 1000 * 2 ** min(row[0], 9))
        db.execute('UPDATE game_room_control_outbox_v1 SET attempts=attempts+1,due_at=? WHERE control_id=?', (now + delay, control_id))


def prepare_command(db, principal, tenant, body, command_id, now):
    """Only accept/leave need a Main control saga; answer/state stay in Room."""
    command_key(command_id)
    now = finite_time(now)
    action = body.get('action')
    if action not in ('accept', 'leave', 'start', 'wait'):
        raise RoomError('Unsupported durable room action')
    actor = principal['actor']
    control_id = 'command:' + actor['generation'] + ':' + command_id
    old = db.execute('SELECT * FROM game_room_control_outbox_v1 WHERE control_id=?', (control_id,)).fetchone()
    if old:
        return dict(old)
    route = db.execute('SELECT * FROM game_room_routes_v1 WHERE room_key=?', (principal['roomKey'],)).fetchone()
    if not route or route['status'] in ('finished','cancelled','expired','defeated'):
        raise RoomError('Room command is already finalized', 409)
    metadata = json.loads(route['metadata_json'])
    fresh = []
    if action == 'accept':
        if route['game'] != 'duel' or route['status'] != 'challenged' or metadata['hostStudentId'] != actor['studentId']:
            raise RoomError('Only the challenged room host may accept', 403)
        from .learning_update import consume
        members = list(db.execute("SELECT a.student_id,s.account_id FROM game_room_admissions_v1 a JOIN students s ON s.id=a.student_id WHERE a.room_key=? AND a.state='active'", (principal['roomKey'],)))
        if len(members) != 2:
            raise RoomError('Both room admissions must be active', 409)
        for member in members:
            api._require_arena_available(db, member['student_id'])
            claim = claims._row(db, member['student_id'])
            if not claim or claim['game'] != 'duel' or claim['room_id'] != route['room_id']:
                raise RoomError('Room member claim changed', 409)
            if not db.execute("SELECT 1 FROM daily_usage WHERE student_id=? AND category='human' AND request_key=?", (member['student_id'], route['room_id'])).fetchone():
                fresh.append(member['student_id'])
            consume(db, member, 'human', route['room_id'])
    envelope = {'tenant': tenant, 'game': route['game'], 'roomId': route['room_id'], 'actor': actor,
                'commandId': command_id, 'expectedRevision': None, 'body': {k:body[k] for k in ('action','composition') if k in body},
                'compensation': {'freshCharges': fresh}}
    raw = packed(envelope)
    db.execute('INSERT INTO game_room_control_outbox_v1(control_id,room_key,kind,payload_json,acknowledged,due_at) VALUES(?,?,?,?,0,?)',
               (control_id, principal['roomKey'], 'compat_command_room', raw, now))
    return dict(db.execute('SELECT * FROM game_room_control_outbox_v1 WHERE control_id=?', (control_id,)).fetchone())


def reject_command_after_proof(db, item, proof):
    if (item['kind'] != 'compat_command_room' or proof.get('committed') is not False
            or proof.get('requestHash') != fingerprint(json.loads(item['payload_json']))
            or proof.get('status') not in (400,403,404,409,410,422)):
        raise RoomError('Definitive command rejection required', 409)
    envelope = json.loads(item['payload_json'])
    for sid in envelope.get('compensation',{}).get('freshCharges',[]):
        db.execute("DELETE FROM daily_usage WHERE student_id=? AND category='human' AND request_key=?", (sid,envelope['roomId']))
    db.execute("UPDATE game_room_control_outbox_v1 SET acknowledged=1,payload_json='{}' WHERE control_id=?", (item['control_id'],))
