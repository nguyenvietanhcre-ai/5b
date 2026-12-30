"""Server-private routing summaries and durable directory delivery metadata."""
from .room_protocol import fingerprint


def summary(state):
    room = state['room']
    if state.get('_compacted'):
        return dict(room)
    keys = ('id', 'code', 'grade', 'sourcePool', 'status', 'public', 'scope',
            'expiresAt', 'created', 'createdAt', 'playMode', 'sourceRevision',
            'hostId', 'hostDecision')
    value = {k: room[k] for k in keys if k in room}
    if state['game']=='boss':
        value['decks']=room['decks']
        return value
    if state['game'] == 'duel':
        value['humanCount'] = 1 if room.get('playMode')=='bot' else len(room['players'])
        value['playerCount'] = value['humanCount']
        if room.get('playMode')=='bot':value['checkpointRevision']=room['bot']['checkpointRevision']
    else:
        value['humanCount'] = sum(not p.get('isBot') for p in room['players'])
        value['playerCount'] = len(room['players'])
    return value


def listing(key, revision, state):
    game, room = state['game'], state['room']
    if game=='duel' and room.get('playMode')=='bot':return None
    if game not in ('duel', 'capture_flag', 'animal_race'):
        return None
    # Private rooms still have an invite index. Waiting indexes must never
    # disclose them, including when list results came from a stale shard.
    value = {'roomKey': key, 'code': room['code'], 'game': game,
             'grade': room['grade'], 'pool': room.get('sourcePool', 'legacy'),
             'status': room['status'], 'humans': summary(state)['humanCount'],
             'capacity': 2 if game == 'duel' else 5,
             'createdAt': int(room['created'] * 1000) if game == 'duel' else room['createdAt'],
             # Hosted group rooms intentionally have no waiting expiry under
             # the existing rules. Terminal publication removes visibility.
             'expiresAt': int(room['expiresAt'] * 1000) if game == 'duel' else 253402300799000,
             'revision': revision}
    if game == 'duel':
        host = room['players'][room['host']]
        value.update(scope=room['scope'], display={'name':host['name'], **{k:v for k,v in host.get('stats',{}).items() if k in ('mascot','xp','level','wins','losses')}})
    return value


def listing_signature(entry):
    return fingerprint({k: v for k, v in entry.items() if k != 'revision'})
