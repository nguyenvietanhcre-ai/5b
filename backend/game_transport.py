"""Public environment capability only; no identity, gameplay or SQL access."""
LIVE_PATH='/api/v1/games/live'
CAPABILITIES_PATH='/api/v1/games/capabilities'
GAMES=('duel','capture_flag','animal_race','boss')

def capabilities(*,websocket):
    supported=websocket is True
    return {'version':1,'websocket':supported,'path':LIVE_PATH if supported else None,
            'games':list(GAMES) if supported else [],'fallback':'poll','ttlSeconds':300}
