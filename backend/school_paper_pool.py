"""Versioned source-only school plans. No wallet, learner or answer cache.

One indexed, bounded snapshot per enabled school survives source additions.
Every allocation revalidates current eligibility and complete paper semantics.
Background preparation adds at most one plan per step and commits with CAS.
"""
import collections, hashlib, json, secrets, sqlite3
from . import platform_api as api, cdnc_assembly as assembly

VERSION = 'school-paper-pool-20270101-v1'
PREFIX = 'school-pool:'
TARGET = 20
MAX_REPAIR = 2
MAX_PAYLOAD = 90 * 1024


def _hash(value):
    return hashlib.sha256(api.packed(value).encode()).hexdigest()


def _key(source, code):
    return PREFIX + source[0], 0, api.packed((VERSION, code))


def _read(db, source, code):
    try:
        row = db.execute('SELECT payload_json FROM public_metadata_snapshots_v1 '
                         'WHERE source_identity=? AND generation=? AND tag=?',
                         _key(source, code)).fetchone()
        return row[0] if row else None
    except sqlite3.OperationalError:
        return None


def _state(raw, code, digest):
    try:
        value = json.loads(raw) if raw else {}
        if value.get('version') == VERSION and value.get('configuration') == digest and value.get('school') == code:
            return value
    except (ValueError, TypeError, AttributeError):
        pass
    return {'version': VERSION, 'school': code, 'configuration': digest, 'papers': []}


def _targets(bp):
    policy = assembly.policy()
    return {feature for feature, facts in policy['schools'].get(bp['school_code'], {}).get('featurePresence', {}).items()
            if facts['independentYears'] >= policy['minimumIndependentYears']
            and facts['observedRate'] >= policy['presenceThreshold']}


def validate(bp, selected, infos, semantic, identities, *, exact=True, presence=True):
    """Check all slots, cores, aliases, levels and required topic features."""
    if set(selected) != {s['pos'] for s in bp['slots']}:
        return None
    values = [selected[s['pos']] for s in bp['slots']]
    if any(type(v) is not int or v not in infos for v in values):
        return None
    small = {v: infos[v] for v in values}
    allowed = assembly.pools(bp, small, fallback=not exact)
    if any(selected[p] not in ids for p, ids in allowed.items()):
        return None
    seen = set()
    cores = set()
    features = collections.Counter()
    for v in values:
        m = infos[v]
        keys = identities.get(v)
        if not keys or m['coreId'] in cores or seen.intersection(keys):
            return None
        cores.add(m['coreId'])
        seen.update(keys)
        features.update(assembly._semantic(semantic, m)['features'])
    targets = _targets(bp)
    if presence and not targets <= features.keys():
        return None
    slots = {s['pos']: s for s in bp['slots']}
    return {'ready': True, 'policyVersion': assembly.policy()['version'],
            'policyDigest': assembly.policy_digest(), 'requestedPresence': sorted(targets),
            'presenceCounts': dict(features), 'unavailablePresence': sorted(targets-features.keys()),
            'fallbackCount': sum(infos[v]['practiceLevel'] != slots[p]['level'] for p, v in selected.items()),
            'topicCounts': dict(collections.Counter(infos[v]['topicKey'] for v in values)),
            'levels': [{'position': p, 'preferred': slots[p]['level'], 'selected': infos[v]['practiceLevel']}
                       for p, v in sorted(selected.items())]}


def _selection(bp, paper):
    try:
        values = paper['versions']
        if len(values) == len(bp['slots']):
            return {s['pos']: v for s, v in zip(bp['slots'], values)}
    except (KeyError, TypeError):
        pass
    return {}


def _repair(bp, chosen, infos, semantic, identities, *, usage, rng):
    missing = [p for p, v in chosen.items() if v not in infos]
    if not 1 <= len(missing) <= MAX_REPAIR:
        return None
    fixed = {p: v for p, v in chosen.items() if p not in missing}
    blocked = set().union(*(identities.get(v, ()) for v in fixed.values()))
    cores = {infos[v]['coreId'] for v in fixed.values()}
    candidates = {v: m for v, m in infos.items()
                  if m['coreId'] not in cores and not blocked.intersection(identities.get(v, ()))}
    # Compact by *remaining slot capabilities*, keeping whole original cores.
    partial = {**bp, 'slots': [s for s in bp['slots'] if s['pos'] in missing]}
    candidates = assembly.compact_candidates(partial, candidates, semantic, rng)
    pools = assembly.pools(partial, candidates, fallback=False)
    if any(not values for values in pools.values()):
        return None
    profile = {**assembly.policy()['schools'].get(bp['school_code'], {}), '_history': usage or {}}
    attempts = 0
    def visit(i, current, used):
        nonlocal attempts
        if i == len(missing):
            attempts += 1
            return current if validate(bp, current, infos, semantic, identities) else None
        if attempts >= 256:
            return None
        pos = missing[i]
        slot = next(s for s in partial['slots'] if s['pos'] == pos)
        present = {f for v in current.values() for f in assembly._semantic(semantic, infos[v])['features']}
        needed = _targets(bp)-present
        ordered = sorted(pools[pos], key=lambda v: (-len(needed & set(assembly._semantic(semantic, infos[v])['features'])), assembly._cost(slot, infos[v], assembly._semantic(semantic, infos[v]), profile, rng)))
        for v in ordered:
            keys = identities.get(v, ())
            if not keys or used.intersection(keys):
                continue
            result = visit(i+1, {**current, pos: v}, used | set(keys))
            if result is not None:
                return result
        return None
    return visit(0, fixed, blocked)


def pick(db, bp, infos, semantic, *, usage=None, rng=None):
    from .cdnc_school import configuration
    from .export_selection_index import get, revision
    index = get(db, 5)
    if index is None:
        return None
    rng = rng or secrets.SystemRandom()
    source = revision(db)
    state = _state(_read(db, source, bp['school_code']), bp['school_code'], configuration()[2])
    identities = index['identities']
    profile = {**assembly.policy()['schools'].get(bp['school_code'], {}), '_history': usage or {}}
    candidates = []
    for paper in state['papers'][:TARGET]:
        chosen = _selection(bp, paper)
        # Source retirement/change invalidates a plan before considering history repair.
        if not validate(bp, chosen, index['infos'], semantic, identities):
            continue
        missing = sum(v not in infos for v in chosen.values())
        if missing > MAX_REPAIR:
            continue
        cost = sum(assembly._cost(s, infos[chosen[s['pos']]], assembly._semantic(semantic, infos[chosen[s['pos']]]), profile, rng)
                   for s in bp['slots'] if chosen[s['pos']] in infos)
        candidates.append((missing, cost, rng.random(), paper, chosen))
    for missing, _, _, paper, chosen in sorted(candidates, key=lambda x: x[:3]):
        repaired = _repair(bp, chosen, infos, semantic, identities, usage=usage, rng=rng) if missing else chosen
        if repaired is None:
            continue
        audit = validate(bp, repaired, infos, semantic, identities)
        if audit is not None:
            audit.update(mode='prebuilt-repaired' if missing else 'prebuilt', poolVersion=VERSION,
                         poolPaperId=paper['id'], repairedPositions=[p for p in repaired if repaired[p] != chosen[p]],
                         poolSourceRevision=state.get('source'))
            return repaired, audit
    # Non-exact plans deliberately use the original global allocator, which
    # minimizes symmetric +3/+3+ substitutions for this learner's fresh bank.
    return None


def prepare(db):
    """Read-only preparation for one new plan; never write inside this phase."""
    from .cdnc_school import configuration
    from .practice_schools import SCHOOLS
    from .export_selection_index import get, revision
    from .signup_trial_pool import reserved_identities
    source = revision(db)
    blueprints, _, digest = configuration()
    codes = [s[0] for s in SCHOOLS]
    header = _state(_read(db, source, '_ready'), '_ready', digest)
    if header.get('source') == list(source) and header.get('complete'):
        return None
    index = get(db, 5)
    if index is None:
        return None
    blocked = reserved_identities(db)
    infos = {v: m for v, m in index['infos'].items() if not blocked.intersection(index['identities'].get(v, ()))}
    semantic = index['semantic']
    counts = {}
    for code in codes:
        bp = next(b for b in blueprints['blueprints'] if b['school_code'] == code)
        raw = _read(db, source, code)
        state = _state(raw, code, digest)
        previous_source = state.get('source')
        papers = []
        for p in state['papers']:
            audit = validate(bp, _selection(bp, p), infos, semantic, index['identities'], exact=False, presence=False)
            if audit and not (previous_source != list(source) and audit['fallbackCount']):
                papers.append(p)
        counts[code] = len(papers)
        if len(papers) >= TARGET and previous_source == list(source):
            continue
        if state.get('limited') and previous_source == list(source):
            continue
        state = {**state, 'source': list(source), 'papers': papers[:TARGET], 'limited': False}
        if len(papers) < TARGET:
            usage = collections.Counter()
            used = set()
            fingerprints = {p['id'] for p in papers}
            for p in papers:
                for v in p['versions']:
                    m = infos[v];used.add(m['coreId'])
                    usage[m['questionType']+'|'+m['practiceLevel']+'|'+m['topicKey']] += 1
            fresh = {v: m for v, m in infos.items() if m['coreId'] not in used}
            eligible = fresh if assembly._matching(assembly.pools(bp, fresh, fallback=False), fresh) is not None else infos
            memo = getattr(db, 'allocation_preparations', None)
            memo_key = ('school-pool-build', tuple(source), digest, code, _hash(raw))
            if memo is not None and memo_key in memo:
                return memo[memo_key]
            for _ in range(4):
                selected, audit = assembly.allocate(bp, eligible, semantic, usage=usage)
                if selected is None:
                    break
                checked = validate(bp, selected, infos, semantic, index['identities'], exact=False, presence=False)
                if eligible is not infos and not validate(bp, selected, infos, semantic, index['identities']):
                    eligible = infos
                    continue
                values = [selected[s['pos']] for s in bp['slots']]
                fingerprint = _hash([digest, values])
                if checked and fingerprint not in fingerprints:
                    state['papers'].append({'id': fingerprint, 'versions': values})
                    break
            else:
                selected = None
            if len(state['papers']) == len(papers):
                state['limited'] = True
            result = {'code': code, 'source': source, 'before': raw, 'state': state}
            if memo is not None:
                memo[memo_key] = result
            return result
        return {'code': code, 'source': source, 'before': raw, 'state': state}
    state = {'version': VERSION, 'school': '_ready', 'configuration': digest,
             'source': list(source), 'papers': [], 'complete': True, 'counts': counts}
    return {'code': '_ready', 'source': source, 'before': _read(db, source, '_ready'), 'state': state}


def commit(db, plan):
    from .cdnc_school import configuration
    from .export_selection_index import revision
    if revision(db) != tuple(plan['source']) or configuration()[2] != plan['state']['configuration']:
        return False
    if _read(db, plan['source'], plan['code']) != plan['before']:
        return False
    payload = api.packed(plan['state'])
    if len(payload.encode()) > MAX_PAYLOAD:
        raise ValueError('School pool exceeds bounded snapshot size')
    db.execute('INSERT OR REPLACE INTO public_metadata_snapshots_v1 VALUES(?,?,?,?,?)',
               (*_key(plan['source'], plan['code']), payload, api.stamp()))
    return True


def warm(path, *, limit=1, frozen=lambda: False):
    if type(limit) is not int or not 1 <= limit <= 181:
        raise ValueError('Bounded school pool preparation required')
    made = 0
    for _ in range(limit):
        if frozen():
            break
        with api.connect(path) as db:
            db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
            plan = prepare(db)
        if plan is None:
            break
        with api.connect(path, True) as db:
            if frozen() or not commit(db, plan):
                break
            made += 1
    return made


def status(db):
    from .cdnc_school import configuration
    from .export_selection_index import revision
    from .practice_schools import SCHOOLS
    source = revision(db);digest = configuration()[2]
    schools = []
    for code, _, _, _ in SCHOOLS:
        state = _state(_read(db, source, code), code, digest)
        schools.append({'school': code, 'count': len(state['papers']), 'target': TARGET,
                        'sourceCurrent': state.get('source') == list(source), 'limited': state.get('limited', False)})
    return {'version': VERSION, 'configuration': digest, 'source': list(source), 'schools': schools,
            'complete': all(s['sourceCurrent'] and (s['count'] == TARGET or s['limited']) for s in schools)}
