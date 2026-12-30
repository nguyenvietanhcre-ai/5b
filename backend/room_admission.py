"""Account-side admission saga. Callers hold the main writer transaction.

The public/auth bridge supplies a live learner session and a trusted immutable
snapshot. A room reserve never expires just because a network call timed out.
"""
import json
import secrets
from copy import deepcopy
from . import game_claims as claims
from .room_protocol import RoomError, identity, fingerprint, packed, bounded, actor_key, finite_time


def reserve_new(handler, db, session, tenant, body, snapshot, now):
    now = finite_time(now)
    sid = session['student_id']
    nonce = claims.key(body)
    game = snapshot['game']
    if game not in ('duel', 'capture_flag'):
        raise RoomError('New admission for this game is not enabled', 410 if game == 'animal_race' else 503)
    room = snapshot['room']
    key = identity(tenant, game, room['id'])
    if set(snapshot.get('members', {})) != {str(sid)}:
        raise RoomError('Initial room must belong to the authenticated learner', 403)
    signature = body.get('_roomIntent') or claims.signature(game, 'create', body, room.get('sourcePool', 'legacy'))
    replay = db.execute('SELECT room_key,generation,signature,state FROM game_room_admissions_v1 WHERE student_id=? AND request_key=?', (sid, nonce)).fetchone()
    if replay:
        current = claims._row(db, sid)
        if replay['signature'] != signature or not current or current['claim_id'] != replay['generation'] or replay['state'] == 'closed':
            raise RoomError('Admission identity changed', 409)
        return reservation(db, replay['room_key'], sid)
    existing = claims.current(handler, db, session)
    if existing is not None:
        claims.conflict(handler, db, session, row=existing)
    # Legacy and new rooms share the browser's invite-code surface. Reserve a
    # collision-free code before any remote creation or claim activation.
    for attempt in range(8):
        code=room['code']
        scope=('duel',) if game=='duel' else ('capture_flag','animal_race')
        conflict=db.execute('SELECT 1 FROM game_room_routes_v1 WHERE game IN('+','.join('?' for _ in scope)+') AND join_code=? LIMIT 1',(*scope,code)).fetchone()
        if game=='duel':
            arena=claims.arena_for(handler)
            with arena.lock:
                legacy=code in arena.rooms or any(r.get('code')==code for r in arena.retired.values())
            legacy=legacy or bool(db.execute("SELECT 1 FROM duels WHERE join_code=? AND status='waiting'",(code,)).fetchone())
        else:
            legacy=bool(db.execute('SELECT 1 FROM group_game_rooms WHERE code=?',(code,)).fetchone())
        if not conflict and not legacy:break
        room['code']=secrets.token_hex(3 if game=='duel' else 4).upper()
    else:raise RoomError('Room invite codes temporarily unavailable',503)
    source = room.get('sourcePool', 'legacy')
    # The snapshot is a server artifact and may contain answers. Keep it only
    # in the durable delivery outbox, not the public response/claim metadata.
    bounded(snapshot)
    expires = int(room.get('expiresAt', now / 1000 + 3600) * 1000) if game == 'duel' else int(room['createdAt'] + 300000 + len(room['questions']) * 63000)
    metadata = {'code': room['code'], 'hostStudentId':sid, 'public': room.get('public',False), 'scope':room.get('scope','weekly'), 'grade':room['grade'],
                'roomStatus': room['status'], 'roomRevision': 0,
                'playersCount': 1, 'roomReady': False, 'waitingExpiresAt': int((room['created'] + 300) * 1000) if game == 'duel' else None}
    db.execute('INSERT INTO game_room_routes_v1 VALUES(?,?,?,?,?,?,?,?,?,?,?)',
               (key, game, room['id'], room['code'], source, room['grade'], 'room-v1', room['status'], secrets.token_hex(16), packed(metadata), now))
    payload = {**metadata, 'runtime': 'room-v1',
               'resumeUrl': '/phong-dau/' if game == 'duel' else '/dau-tri/?game=' + game + '&room=' + room['id']}
    participant = snapshot['members'][str(sid)]
    if game == 'duel' and room.get('playMode')!='bot':
        payload['credentials'] = {'code': room['code'], 'token': participant['token']}
    row = claims.bind(handler, db, session, game, room.get('playMode', 'human'), room['id'], source, payload, expires)
    if game=='duel' and room.get('playMode')=='bot':
        payload['resumeUrl']='/tran-dau/?bot='+row['claim_id']
        db.execute('UPDATE game_claims SET payload_json=? WHERE student_id=? AND claim_id=?',(packed(payload),sid,row['claim_id']))
        row=claims._row(db,sid)
    actor = {'studentId': sid, 'generation': row['claim_id']}
    actor_key(actor)
    db.execute('INSERT INTO game_room_admissions_v1 VALUES(?,?,?,?,?,?,?)',
               (key, sid, row['claim_id'], 'reserved', nonce, signature, packed(participant)))
    envelope = {'tenant': tenant, 'game': game, 'roomId': room['id'], 'snapshot': snapshot, 'admissions': [actor]}
    control_id = 'initialize:' + row['claim_id']
    db.execute('INSERT INTO game_room_control_outbox_v1(control_id,room_key,kind,payload_json,acknowledged,due_at) VALUES(?,?,?,?,0,?)',
               (control_id, key, 'initialize_room', packed(envelope), now))
    # Register the same nonce ledger and parental daily admission cap used by
    # legacy rooms. The bridge does not expose the room until activation ACK.
    claims.remember(handler, db, session, nonce, signature, row,
                    {'roomRoute': {'runtime': 'room-v1', 'roomId': room['id'], 'code': room['code']}})
    return reservation(db, key, sid)


def reservation(db, room_key, student_id):
    admission = db.execute('SELECT generation,state FROM game_room_admissions_v1 WHERE room_key=? AND student_id=?', (room_key, student_id)).fetchone()
    if not admission:
        raise RoomError('Unknown admission', 404)
    control = db.execute('SELECT control_id,kind,payload_json,acknowledged FROM game_room_control_outbox_v1 WHERE control_id=?', ('initialize:' + admission['generation'],)).fetchone()
    if not control:
        control = db.execute('SELECT control_id,kind,payload_json,acknowledged FROM game_room_control_outbox_v1 WHERE control_id=?', ('admit:' + admission['generation'],)).fetchone()
    if not control:
        raise RoomError('Admission delivery is missing', 503)
    return {'roomKey': room_key, 'actor': {'studentId': student_id, 'generation': admission['generation']},
            'state': admission['state'], 'controlId': control['control_id'], 'method': control['kind'],
            'envelope': json.loads(control['payload_json']) if not control['acknowledged'] else None}


def activate(db, room_key, actor, control_id, acknowledgement):
    actor_key(actor)
    control = db.execute('SELECT kind,payload_json,acknowledged FROM game_room_control_outbox_v1 WHERE control_id=? AND room_key=?', (control_id, room_key)).fetchone()
    if not control:
        raise RoomError('Admission control changed', 409)
    initial = control[0] == 'initialize_room'
    if (not isinstance(acknowledgement, dict) or acknowledgement.get('identity') != room_key
            or acknowledgement.get('initialized' if initial else 'admitted') is not True):
        raise RoomError('Room initialization not acknowledged', 409)
    admission = db.execute('SELECT generation,state FROM game_room_admissions_v1 WHERE room_key=? AND student_id=?', (room_key, actor['studentId'])).fetchone()
    current = claims._row(db, actor['studentId'])
    if (not admission or admission['generation'] != actor['generation'] or admission['state'] == 'closed'
            or not current or current['claim_id'] != actor['generation']):
        raise RoomError('Admission generation changed', 409)
    expected = ('initialize:' if initial else 'admit:') + actor['generation']
    if control_id != expected:
        raise RoomError('Admission control changed', 409)
    if not control['acknowledged']:
        envelope = json.loads(control['payload_json'])
        if initial and envelope['game'] == 'duel' and envelope['snapshot']['room'].get('playMode')!='bot':
            from .room_blueprints import register_duel_member
            register_duel_member(db, room_key, envelope['snapshot']['room'], actor['studentId'],
                                 envelope['snapshot']['members'][str(actor['studentId'])])
        elif not initial and envelope['game'] == 'duel':
            from .room_blueprints import register_duel_member
            register_duel_member(db, room_key, envelope['roomSummary'], actor['studentId'], envelope['participant'])
    db.execute("UPDATE game_room_admissions_v1 SET state='active' WHERE room_key=? AND student_id=? AND generation=?", (room_key, actor['studentId'], actor['generation']))
    # Erase the temporary question snapshot after durable Room ACK. Replays
    # retain route/receipt identity, not a second permanent room database.
    db.execute("UPDATE game_room_control_outbox_v1 SET acknowledged=1,payload_json='{}' WHERE control_id=?", (control_id,))
    if not initial and current['game']!='boss':
        status = acknowledgement['room']['status']
        route = db.execute('SELECT metadata_json FROM game_room_routes_v1 WHERE room_key=?', (room_key,)).fetchone()
        metadata = json.loads(route[0])
        players = acknowledgement['room'].get('players', [])
        count = 2 if current['game'] == 'duel' else len(players)
        metadata.update(roomStatus=status, playersCount=count, roomReady=status == 'challenged' if current['game'] == 'duel' else status == 'waiting' and count >= 5, roomRevision=acknowledgement['revision'])
        db.execute('UPDATE game_room_routes_v1 SET status=?,metadata_json=? WHERE room_key=?', (status, packed(metadata), room_key))
        for claim in db.execute('SELECT * FROM game_claims WHERE game=? AND room_id=?', (current['game'], current['room_id'])).fetchall():
            payload = json.loads(claim['payload_json'])
            payload.update(metadata)
            db.execute('UPDATE game_claims SET payload_json=? WHERE student_id=? AND claim_id=?', (packed(payload), claim['student_id'], claim['claim_id']))
    return {'active': True, 'roomKey': room_key, 'actor': actor}


def reserve_join(handler, db, session, tenant, body, room_summary, participant, now, *, game='duel'):
    """Reserve a seat and any fresh Duel pair charges in one Main TX."""
    now = finite_time(now)
    rid, sid = room_summary['id'], session['student_id']
    key = identity(tenant, game, rid)
    route = db.execute('SELECT * FROM game_room_routes_v1 WHERE room_key=? AND owner=?', (key, 'room-v1')).fetchone()
    if not route or route['game'] != game:
        raise RoomError('Room owner not found', 404)
    source = claims.pool(handler, db, game)
    if route['source_pool'] != source or room_summary['sourcePool'] != source:
        raise RoomError('Room source changed', 403)
    nonce = claims.key(body)
    signature = body.get('_roomIntent') or claims.signature(game, 'join', body, source)
    replay = db.execute('SELECT room_key,generation,signature,state FROM game_room_admissions_v1 WHERE student_id=? AND request_key=?', (sid, nonce)).fetchone()
    if replay:
        current = claims._row(db, sid)
        if replay['signature'] != signature or not current or current['claim_id'] != replay['generation'] or replay['state'] == 'closed':
            raise RoomError('Admission identity changed', 409)
        return reservation(db, replay['room_key'], sid)
    existing = claims.current(handler, db, session)
    if existing is not None:
        claims.conflict(handler, db, session, row=existing)
    if room_summary['status'] != 'waiting' or route['status'] != 'waiting':
        raise RoomError('Room admission closed', 409)
    if participant['grade'] != route['grade']:
        raise RoomError('Grade mismatch', 403)
    registered = list(db.execute("SELECT student_id,state FROM game_room_admissions_v1 WHERE room_key=? AND state!='closed'", (key,)))
    if not registered or len(registered) >= (2 if game == 'duel' else 5) or any(r['state'] != 'active' for r in registered):
        raise RoomError('Room is full or still preparing', 409)
    from . import platform_api as api
    participant = deepcopy(participant)
    if game == 'duel':
        api._require_arena_available(db, sid)
        participant['_autoStartPublic'] = room_summary.get('public') is True
    else:
        if game == 'animal_race':
            raise RoomError('Animal race admissions retired', 410)
        service = claims._group_service(handler)
        runtime = getattr(handler.server, 'local_test_games', None)
        if runtime is not None and not runtime.allowed(handler, group_games=True):
            raise RoomError('Local game source unavailable', 403)
        if not service.enabled() or room_summary.get('sourceRevision') not in getattr(service, 'accepted_source_revisions', {service.source.revision}):
            raise RoomError('Room source no longer approved', 503)
        if room_summary.get('playMode') == 'bot':
            raise RoomError('Bot room cannot be joined', 403)
        participant.update(mascot=participant['stats']['mascot'], xp=participant['stats']['xp'])
    fresh = []
    if participant.get('_autoStartPublic'):
        from .learning_update import consume
        principals = [dict(r) for r in db.execute('SELECT id student_id,account_id FROM students WHERE id=?', (registered[0]['student_id'],))] + [session]
        for principal in principals:
            api._require_arena_available(db, principal['student_id'])
            if not db.execute("SELECT 1 FROM daily_usage WHERE student_id=? AND category='human' AND request_key=?", (principal['student_id'], rid)).fetchone():
                fresh.append(principal['student_id'])
            consume(db, principal, 'human', rid)
    metadata = json.loads(route['metadata_json'])
    payload = {**metadata, 'runtime':'room-v1', 'resumeUrl':'/phong-dau/' if game == 'duel' else '/dau-tri/?game='+game+'&room='+rid}
    if game == 'duel':
        payload['credentials'] = {'code':route['join_code'], 'token':participant['token']}
    expires = int(room_summary['expiresAt'] * 1000) if game == 'duel' else now+86400000
    row = claims.bind(handler, db, session, game, 'human', rid, source, payload, expires)
    actor = {'studentId': sid, 'generation': row['claim_id']}
    db.execute("INSERT INTO game_room_admissions_v1 VALUES(?,?,?,?,?,?,?) ON CONFLICT(room_key,student_id) DO UPDATE SET generation=excluded.generation,state=excluded.state,request_key=excluded.request_key,signature=excluded.signature,participant_json=excluded.participant_json WHERE game_room_admissions_v1.state='closed'", (key, sid, row['claim_id'], 'reserved', nonce, signature, packed(participant)))
    envelope = {'tenant': tenant, 'game': game, 'roomId': rid, 'actor': actor,
                'participant': participant, 'roomSummary': {k:room_summary[k] for k in ('id','code','grade','public','scope') if k in room_summary},
                'compensation': {'freshCharges': fresh}}
    db.execute('INSERT INTO game_room_control_outbox_v1(control_id,room_key,kind,payload_json,acknowledged,due_at) VALUES(?,?,?,?,0,?)', ('admit:' + row['claim_id'], key, 'admit_room', packed(envelope), now))
    response = {'code':route['join_code']}
    if game == 'duel':response['token'] = participant['token']
    claims.remember(handler, db, session, nonce, signature, row, response)
    return reservation(db, key, sid)


def pending(db, now, limit=8):
    now = finite_time(now)
    if type(limit) is not int or not 1 <= limit <= 16:
        raise RoomError('Invalid admission retry budget')
    return [dict(r) for r in db.execute('SELECT control_id,room_key,kind,payload_json FROM game_room_control_outbox_v1 WHERE acknowledged=0 AND due_at<=? ORDER BY due_at,control_id LIMIT ?', (now, limit))]


def reject_join_after_proof(db, control_id, proof):
    """Compensate only a definitive pre-commit Room rejection, never timeout."""
    row = db.execute('SELECT * FROM game_room_control_outbox_v1 WHERE control_id=?', (control_id,)).fetchone()
    if not row or row['kind'] != 'admit_room':
        raise RoomError('Join control not found', 409)
    if row['acknowledged']:
        return {'closed': True, 'replayed': True}
    envelope = json.loads(row['payload_json'])
    if (not isinstance(proof, dict) or proof.get('committed') is not False
            or proof.get('requestHash') != fingerprint(envelope)
            or proof.get('status') not in (400, 403, 404, 409, 410, 422)):
        raise RoomError('Definitive room rejection required', 409)
    actor = envelope['actor']
    admission = db.execute('SELECT generation,state FROM game_room_admissions_v1 WHERE room_key=? AND student_id=?', (row['room_key'], actor['studentId'])).fetchone()
    if not admission or admission['generation'] != actor['generation'] or admission['state'] != 'reserved':
        raise RoomError('Join generation changed', 409)
    claim = claims._row(db, actor['studentId'])
    if claim and claim['claim_id'] == actor['generation']:
        claims._close(db, claim, 'rejected')
    db.execute("UPDATE game_room_admissions_v1 SET state='closed' WHERE room_key=? AND student_id=? AND generation=?", (row['room_key'], actor['studentId'], actor['generation']))
    if envelope.get('game')=='boss' and envelope.get('previousAdmission'):
        old=envelope['previousAdmission']
        if old['room_key']!=row['room_key']or old['student_id']!=actor['studentId']or old['state']!='closed':
            raise RoomError('Invalid prior Boss admission',409)
        # A rejected rejoin cannot erase the accepted generation/profile of
        # earlier Boss answers that still need their final Main settlement.
        db.execute("UPDATE game_room_admissions_v1 SET generation=?,state='closed',request_key=?,signature=?,participant_json=? WHERE room_key=? AND student_id=?",(old['generation'],old['request_key'],old['signature'],old['participant_json'],row['room_key'],actor['studentId']))
    for sid in envelope.get('compensation', {}).get('freshCharges', []):
        db.execute("DELETE FROM daily_usage WHERE student_id=? AND category='human' AND request_key=?", (sid, envelope['roomId']))
    db.execute("UPDATE game_room_control_outbox_v1 SET acknowledged=1,payload_json='{}' WHERE control_id=?", (control_id,))
    return {'closed': True, 'replayed': False}
