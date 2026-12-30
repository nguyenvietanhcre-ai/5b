"""Existing client-demo BOT checkpoint protocol, persisted in its room only.

The practice remains explicitly unranked and grants no XP. This adapter moves
storage; it does not turn browser simulation into trusted multiplayer combat.
"""
from copy import deepcopy
from .bot_checkpoint import checkpoint_payload
from .api_errors import APIError
from .room_protocol import RoomError,TERMINAL


def payload(room):
    value=deepcopy(room['bot'])
    value['initial']['questions']=room['questions']
    # Rebuild review projections from the immutable bank, never browser-sent
    # correctness, question text, explanations or reward fields.
    if 'review' in value['state']:
        from .answers import question_correct
        value['state']['review']=[{**deepcopy(room['questions'][n]),'myAnswer':item['myAnswer'],
                                   'correct':question_correct(room['questions'][n],item['myAnswer'])}
                                  for n,item in enumerate(value['state']['review'])]
    return value


def view(state,actor,now):
    room=state['room']
    if str(actor['studentId']) not in state['members']:raise RoomError('Room membership required',403)
    data=payload(room)
    battle={**data['initial'],**data['state'],'id':actor['generation'],'gameClaimId':actor['generation'],
            'mode':'bot','botLevel':1,'questions':list(room['questions'])}
    result={'status':room['status'],'playMode':'bot','botBattle':battle,
            'checkpointRevision':data['checkpointRevision'],'expiresAt':int(room['expiresAt']*1000),
            'ranked':False,'xpAward':0,'gradingMode':'client-demo'}
    if room.get('questionSource') is not None:result['questionSource']=room['questionSource']
    if room['status'] in TERMINAL:result['settlementPending']=True
    return result


def command(state,actor,body,now):
    room=state['room'];action=body.get('action')
    if action not in ('touch','release','leave'):raise RoomError('Invalid BOT room action')
    advance(state,now)
    if room['status'] not in TERMINAL:
        if action=='release' and body.get('reason') not in ('finish','leave'):
            raise RoomError('Lý do kết thúc BOT không hợp lệ.')
        if action=='touch' or body.get('state') is not None:
            try:updated,expires=checkpoint_payload(payload(room),body,now)
            except APIError as error:raise RoomError(str(error),error.status) from error
            updated['initial'].pop('questions',None)
            if 'review' in updated['state']:
                updated['state']['review']=[{'myAnswer':item['myAnswer']}for item in updated['state']['review']]
            room['bot']=updated
            room['expiresAt']=expires/1000
        if action in ('release','leave'):
            room.update(status='finished',endReason=body.get('reason','leave'),finishedAt=now)
    return state,view(state,actor,now)


def advance(state,now):
    room=state['room']
    if room['status'] not in TERMINAL and now>=int(room['expiresAt']*1000):
        room.update(status='expired',endReason='idle_expired',finishedAt=now)
    return state


def pack_receipt(response):
    value={**response,'room':dict(response['room']),'_roomBotReceipt':1}
    battle=dict(value['room']['botBattle'])
    battle.pop('questions',None)
    if 'review' in battle:battle['review']=[{'myAnswer':item.get('myAnswer')}for item in battle['review']]
    value['room']['botBattle']=battle
    return value


def unpack_receipt(value,state):
    from .answers import question_correct
    value.pop('_roomBotReceipt',None)
    battle=value['room']['botBattle']
    bank=state['room']['questions']
    battle['questions']=list(bank)
    if 'review' in battle:
        battle['review']=[{**deepcopy(bank[n]),'myAnswer':item['myAnswer'],'correct':question_correct(bank[n],item['myAnswer'])}for n,item in enumerate(battle['review'])]
    return value
