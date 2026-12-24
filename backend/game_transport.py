"""Public environment capability only; no identity, gameplay or SQL access."""
LIVE_PATH='/api/v1/games/live'
CAPABILITIES_PATH='/api/v1/games/capabilities'
GAMES=('duel','capture_flag','animal_race','boss')

def capabilities(*,websocket):
    supported=websocket is True
    return {'version':1,'websocket':supported,'path':LIVE_PATH if supported else None,
            'games':list(GAMES) if supported else [],'fallback':'poll','ttlSeconds':300}

def boss_event_pattern(*,hourly=False):
    slots=r'sang|toi|test\d{4}'
    if hourly is True:slots+=r'|test-h(?:[01][0-9]|2[0-3])'
    return r'\d{4}-\d{2}-\d{2}-(?:'+slots+')'
