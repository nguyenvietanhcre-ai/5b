"""Bounded reads for the Arena candidate precheck, inside its writer only.

The existing policy/claim resolvers still run in their original order. This
view answers only their exact read shapes. Unknown reads remain live, and any
write or transaction/revision change discards the view for the rest of its use.
It never reaches final admission/consume and is never retained across requests.
"""
import os
from collections import defaultdict
from . import platform_api as api
from .read_memo import Rows

CHUNK = 98  # DO SQL allows 100 bindings, including cutoff/day and row limit.
PAIR_CHUNK = 200
MAX_OCCUPANTS = 1000
MAX_ROWS = 4096
MAX_BYTES = 2 * 1024 * 1024


def select_candidates(arena,action,body,grade,source_pool):
    """Filter metadata reads before prechecking occupants; final admission stays live."""
    enabled=os.environ.get('MAM_TOAN_ARENA_CANDIDATES_V2')=='1'
    if enabled and action=='create':return []
    if enabled and action=='join':
        code=body.get('code')
        room=arena.rooms.get(code.upper())if isinstance(code,str)else None
        return [room]if room and room['status']=='waiting'else []
    waiting=[room for room in arena.rooms.values()if room['status']=='waiting']
    if not enabled:return waiting
    if action!='quick':return waiting
    required=('id','grade','difficulty','scope','public','players')
    if any(any(key not in room for key in required)for room in waiting):return waiting
    return [room for room in waiting if room['public']and len(room['players'])<2
        and(room['grade'],room['difficulty'],room['scope'],room.get('sourcePool','legacy'))
        ==(grade,0,body.get('scope','weekly'),source_pool)]


def _shape(sql):
    return ''.join(sql.split())


class Record:
    def __init__(self, names, values):
        self.names = names
        self.values = tuple(values)

    def __getitem__(self, key):
        return self.values[key if isinstance(key, (int, slice)) else self.names.index(key)]

    def __iter__(self): return iter(self.values)
    def __len__(self): return len(self.values)
    def keys(self): return self.names


def _rows(names, values):
    return Rows([Record(names, v) for v in values],
                tuple((n, None, None, None, None, None, None) for n in names))


class BudgetExceeded(Exception):
    pass


class CandidateReads:
    def __init__(self, db, candidates):
        self.db = db
        # This map owns reuse. Avoid retaining a second copy of each batch in
        # TransactionMemo; the underlying connection still carries F16 metering.
        self.read_db = db.raw_connection
        self.valid = True
        self.bytes = 0
        self.row_count = 0
        self.cutoff = api.time.time() - 86400
        self.day = api.now().astimezone(api.VN).date().isoformat()
        from .signup_trials import installed
        trials_installed = installed(db)
        tables = ['game_claims','arena_discipline_events','daily_usage','access_entitlements','child_referral_periods','family_referral_rewards_v4']
        if trials_installed: tables.append('family_signup_trials_v1')
        # Constant-size existence probes avoid N empty index seeks. They read
        # at most one row per relation, no payload/ID, in this same transaction.
        found = db.execute('SELECT '+','.join('EXISTS(SELECT 1 FROM '+name+' LIMIT 1)' for name in tables)).fetchone()
        self.empty = {name for name,present in zip(tables,found) if not present}
        accounts = list(dict.fromkeys(p['accountId'] for r in candidates for p in r['players'].values()))
        self.students = {}
        for row in self.load('SELECT id,account_id FROM students WHERE account_id IN(SELECT value FROM json_each(?))', accounts):
            if row['account_id'] in self.students: raise BudgetExceeded()
            self.students[row['account_id']] = row['id']
        self.sids = set(self.students.values())
        self.account_ids = {sid: aid for aid,sid in self.students.items()}
        self.aids = set(accounts)
        claim_sql = 'SELECT student_id,claim_id,game,play_mode,room_id,expires_at FROM game_claims WHERE student_id IN(SELECT value FROM json_each(?))'
        if api.schema_probe(db,'game_room_admissions_v1','table').fetchone():
            # A generation-index join identifies routed claims without reading
            # large BOT checkpoints or other room payload JSON.
            claim_sql = 'SELECT c.student_id,c.claim_id,c.game,c.play_mode,c.room_id,c.expires_at,a.generation IS NOT NULL AS room_runtime FROM game_claims c LEFT JOIN game_room_admissions_v1 a ON a.student_id=c.student_id AND a.generation=c.claim_id WHERE c.student_id IN(SELECT value FROM json_each(?))'
        self.claims = {r['student_id']: r for r in self.load(claim_sql, self.sids)}
        self.human_pairs = {(r['student_id'],r['room_id']) for r in self.claims.values() if r['game']=='duel' and r['play_mode']=='human'}
        self.duels = {(r['student_id'],r['room_id']):r['status'] for r in self.load("SELECT m.student_id,m.room_id,d.status FROM json_each(?) pair JOIN arena_members m ON m.student_id=json_extract(pair.value,'$[0]') AND m.room_id=json_extract(pair.value,'$[1]') JOIN duels d ON d.id=m.duel_id", self.human_pairs)}
        self.boss_ids = {r['room_id'] for r in self.claims.values() if r['game']=='boss'}
        self.bosses = {r['id']:r for r in self.load('SELECT id,status,closes_at FROM boss_events WHERE id IN(SELECT value FROM json_each(?))', self.boss_ids)}
        # Group reconciliation keeps its original on-demand payload read. Never
        # preload potentially large question/answer JSON into this metadata map.
        self.discipline = self.group(self.load('SELECT student_id,occurred_at,is_strike,cooldown_until,kind FROM arena_discipline_events WHERE student_id IN(SELECT value FROM json_each(?)) AND occurred_at>?', self.sids, (self.cutoff,)), 'student_id')
        self.counts = defaultdict(list)
        for r in self.load('SELECT student_id,category,count(*) used FROM daily_usage WHERE student_id IN(SELECT value FROM json_each(?)) AND day=? GROUP BY student_id,category', self.sids, (self.day,)):
            self.counts[r['student_id']].append((r['category'], r['used']))
        pairs = list(dict.fromkeys((self.students[p['accountId']], r['id']) for r in candidates for p in r['players'].values() if p['accountId'] in self.students))
        self.pairs = set(pairs)
        self.charged = {(r['student_id'], r['request_key']) for r in self.load("SELECT d.student_id,d.request_key FROM json_each(?) pair JOIN daily_usage d ON d.student_id=json_extract(pair.value,'$[0]') AND d.category='human' AND d.request_key=json_extract(pair.value,'$[1]')", pairs)}
        self.accounts = {r['id']: r for r in self.load('SELECT id,vip_plus_expires_at,vip_expires_at FROM accounts WHERE id IN(SELECT value FROM json_each(?))', accounts)}
        self.entitlements = self.group(self.load('SELECT account_id,starts_at,ends_at FROM access_entitlements WHERE account_id IN(SELECT value FROM json_each(?))', accounts), 'account_id')
        self.child_rewards = self.group(self.load('SELECT account_id,tier,starts_at,ends_at FROM child_referral_periods WHERE account_id IN(SELECT value FROM json_each(?))', accounts), 'account_id')
        self.rewards = self.group(self.load('SELECT s.account_id qa_account_id,r.* FROM family_referral_rewards_v4 r JOIN students s ON s.id=r.student_id WHERE s.account_id IN(SELECT value FROM json_each(?)) AND r.revoked_at IS NULL AND r.starts_at IS NOT NULL', accounts), 'qa_account_id')
        self.trials = self.group(self.load("SELECT t.* FROM family_signup_trials_v1 t JOIN students s ON s.id=t.student_id JOIN accounts a ON a.id=s.account_id WHERE t.student_id IN(SELECT value FROM json_each(?)) AND s.status='active' AND a.status='active'", self.sids), 'student_id') if trials_installed else {}
        self.admin_trial_adjustments = {}
        edited=[r['student_id']for rows in self.trials.values()for r in rows if (r['policy_version']or'').endswith(':admin-wallet-v1')]
        if edited:
            self.admin_trial_adjustments={(r[0],r[1]):r[2]for r in self.load('SELECT e.student_id,e.kind,sum(e.delta) FROM admin_wallet_edits_v1 e JOIN family_signup_trials_v1 t ON t.student_id=e.student_id AND t.family_id=e.trial_family_id AND t.starts_at=e.trial_starts_at AND t.ends_at=e.trial_ends_at WHERE e.student_id IN(SELECT value FROM json_each(?)) GROUP BY e.student_id,e.kind',edited)}
        self.settings = self.one("SELECT value_json,revision FROM system_settings WHERE name='platform'")
        self.revision = self.current_revision()

    @staticmethod
    def group(rows, field):
        grouped = defaultdict(list)
        for row in rows: grouped[row[field]].append(row)
        return grouped

    def one(self, sql, args=()):
        cursor = self.db.execute(sql, args)
        values = cursor.fetchall()
        self.account(values)
        return (tuple(c[0] for c in cursor.description), tuple(tuple(r) for r in values))

    def account(self, rows):
        # Conservative retained-data allowance, including map/list/key overhead.
        # Large claim payloads or histories select the unchanged live reader.
        for row in rows:
            self.row_count += 1
            self.bytes += 768 + sum(4 * len(v.encode('utf-8')) if isinstance(v, str) else 4 * len(v) if isinstance(v, bytes) else 32 for v in row)
            if self.bytes > MAX_BYTES or self.row_count > MAX_ROWS: raise BudgetExceeded()

    def load(self, sql, values, tail=()):
        if any('FROM '+name+' ' in sql+' ' or 'JOIN '+name+' ' in sql+' ' for name in self.empty): return
        values = list(values)
        in_ids = 'SELECT value FROM json_each(?)'
        chunk = CHUNK if in_ids in sql else PAIR_CHUNK
        for offset in range(0, len(values), chunk):
            selected = values[offset:offset+chunk]
            query = sql.replace(in_ids, ','.join('?' for _ in selected)) if in_ids in sql else sql
            args = tuple(selected) if in_ids in sql else (api.packed(selected),)
            cursor = self.read_db.execute(query + ' LIMIT ?', (*args, *tail, MAX_ROWS - self.row_count + 1))
            rows = cursor.fetchall()
            self.account(rows)
            names = tuple(c[0] for c in cursor.description)
            for row in rows: yield Record(names, row)

    def current_revision(self):
        value = getattr(self.db, 'transaction_revision', None)
        changes = value if value is not None else getattr(self.db, 'total_changes', None)
        # Rollback/BEGIN can change the snapshot without changing total_changes.
        # The application transaction wrapper advances this epoch at boundaries.
        epoch = getattr(self.db, 'stats', {}).get('invalidations')
        return changes,epoch

    def invalidate(self):
        self.valid = False
        # No rights or payload map survives a reconciliation write.
        for name in ('empty','students','sids','account_ids','aids','pairs','claims','human_pairs','duels','boss_ids','bosses','discipline','counts','charged','accounts','entitlements','child_rewards','rewards','trials','admin_trial_adjustments','settings'):
            if hasattr(self, name): setattr(self, name, None)

    def __getattr__(self, name): return getattr(self.db, name)

    def arena_candidate_claim(self, sid):
        """Only occupants_available consumes this narrow claim header."""
        if self.valid and (not self.db.in_transaction or self.current_revision() != self.revision): self.invalidate()
        if self.valid and sid in self.sids: return self.claims.get(sid)
        from .game_claims import _row
        return _row(self.db, sid)

    def execute(self, sql, parameters=()):
        if self.valid and (not self.db.in_transaction or self.current_revision() != self.revision): self.invalidate()
        if not sql.lstrip().upper().startswith('SELECT '):
            self.invalidate()
        if not self.valid: return self.db.execute(sql, parameters)
        p = tuple(parameters)
        key = _shape(sql)
        aid = p[0] if p else None
        if key == 'SELECTidFROMstudentsWHEREaccount_id=?' and aid in self.aids:
            return _rows(('id',), [(self.students[aid],)] if aid in self.students else [])
        if key == 'SELECTidstudent_id,account_idFROMstudentsWHEREaccount_id=?' and aid in self.aids:
            return _rows(('student_id','account_id'), [(self.students[aid],aid)] if aid in self.students else [])
        if key == 'SELECTd.statusFROMduelsdJOINarena_membersmONm.duel_id=d.idWHEREm.room_id=?ANDm.student_id=?' and (p[1],p[0]) in self.human_pairs:
            pair = (p[1],p[0])
            return _rows(('status',), [(self.duels[pair],)] if pair in self.duels else [])
        if key == 'SELECTstatus,closes_atFROMboss_eventsWHEREid=?' and aid in self.boss_ids:
            row = self.bosses.get(aid)
            return _rows(('status','closes_at'), [(row['status'],row['closes_at'])] if row else [])
        if key == 'SELECTcount(*)abandons,coalesce(sum(is_strike),0)strikes,coalesce(max(cooldown_until),0)availableFROMarena_discipline_eventsWHEREstudent_id=?ANDoccurred_at>?' and aid in self.sids and p[1] >= self.cutoff:
            rows = [r for r in self.discipline.get(aid, ()) if r['occurred_at'] > p[1]]
            return _rows(('abandons','strikes','available'), [(len(rows),sum(r['is_strike'] or 0 for r in rows),max((r['cooldown_until'] for r in rows if r['cooldown_until'] is not None),default=0))])
        if key == "SELECT1FROMarena_discipline_eventsWHEREstudent_id=?ANDkind='disconnect'ANDoccurred_at>?LIMIT1" and aid in self.sids and p[1] >= self.cutoff:
            return _rows(('1',), [(1,)] if any(r['kind']=='disconnect' and r['occurred_at']>p[1] for r in self.discipline.get(aid, ())) else [])
        if key == 'SELECTcategory,count(*)FROMdaily_usageWHEREstudent_id=?ANDday=?GROUPBYcategory' and aid in self.sids and p[1] == self.day:
            return _rows(('category','count(*)'), self.counts.get(aid, ()))
        if key == "SELECT1FROMdaily_usageWHEREstudent_id=?ANDcategory='human'ANDrequest_key=?" and aid in self.sids:
            # Only the exact candidate pairs were loaded. Unknown room keys stay live.
            if (aid,p[1]) in self.pairs:
                return _rows(('1',), [(1,)] if (aid,p[1]) in self.charged else [])
        if key == 'SELECT1FROMaccess_entitlementsWHEREaccount_id=?ANDstarts_at<=?AND(ends_atISNULLORends_at>?)' and aid in self.aids:
            return _rows(('1',), [(1,)] if any(r['starts_at']<=p[1] and (r['ends_at'] is None or r['ends_at']>p[2]) for r in self.entitlements.get(aid, ())) else [])
        if key == 'SELECTvip_plus_expires_at,vip_expires_atFROMaccountsWHEREid=?' and aid in self.aids:
            a = self.accounts.get(aid)
            return _rows(('vip_plus_expires_at','vip_expires_at'), [(a['vip_plus_expires_at'],a['vip_expires_at'])] if a else [])
        if key == 'SELECTtierFROMchild_referral_periodsWHEREaccount_id=?ANDstarts_at<=?ANDends_at>?' and aid in self.aids:
            return _rows(('tier',), [(r['tier'],) for r in self.child_rewards.get(aid, ()) if r['starts_at'] is not None and r['ends_at'] is not None and r['starts_at']<=p[1] and r['ends_at']>p[2]])
        if key == 'SELECTr.*FROMfamily_referral_rewards_v4rJOINstudentssONs.id=r.student_idWHEREs.account_id=?ANDr.revoked_atISNULLANDr.starts_atISNOTNULL' and aid in self.aids:
            rows = self.rewards.get(aid, ())
            return _rows(rows[0].names[1:] if rows else (), [r.values[1:] for r in rows])
        if key == "SELECTt.*FROMfamily_signup_trials_v1tJOINstudentssONs.id=t.student_idJOINaccountsaONa.id=s.account_idWHEREt.student_id=?ANDt.starts_at<=?ANDt.ends_at>?ANDs.status='active'ANDa.status='active'" and aid in self.sids:
            rows = [r for r in self.trials.get(aid, ()) if r['starts_at']<=p[1] and r['ends_at']>p[2]]
            return _rows(rows[0].names if rows else (), [r.values for r in rows])
        if key == 'SELECTa.id,a.vip_expires_at,a.vip_plus_expires_atFROMaccountsaJOINstudentssONs.account_id=a.idWHEREs.id=?' and aid in self.sids:
            account_id = self.account_ids[aid]
            a = self.accounts.get(account_id)
            return _rows(('id','vip_expires_at','vip_plus_expires_at'), [(a['id'],a['vip_expires_at'],a['vip_plus_expires_at'])] if a else [])
        if key == "SELECTvalue_json,revisionFROMsystem_settingsWHEREname='platform'":
            return _rows(*self.settings)
        return self.db.execute(sql, parameters)

    def commit(self): self.invalidate(); return self.db.commit()
    def rollback(self): self.invalidate(); return self.db.rollback()
    def executemany(self, *args): self.invalidate(); return self.db.executemany(*args)
    def executescript(self, *args): self.invalidate(); return self.db.executescript(*args)


def candidate_view(db, candidates):
    if os.environ.get('MAM_TOAN_ARENA_READ_BATCH_V1') != '1' or not db.in_transaction: return db
    stats=getattr(db,'stats',None)
    if not isinstance(stats,dict) or 'invalidations' not in stats: return db
    occupants = sum(len(r['players']) for r in candidates)
    # A point-selected join still benefits from the existing policy batch.
    # Falling back to thirteen live reads after narrowing fifty rooms to one
    # would increase SQL calls even though physical rows decrease. Keep the
    # legacy small/malformed-fixture path when selection is off or incomplete.
    selected_single = (os.environ.get('MAM_TOAN_ARENA_CANDIDATES_V2')=='1'
                       and occupants==1 and len(candidates)==1
                       and all(k in candidates[0] for k in ('code','difficulty','scope','public')))
    if (occupants <= 1 and not selected_single) or occupants > MAX_OCCUPANTS or len(candidates) > 500: return db
    # Legacy JSON can carry differently typed IDs. Preserve SQLite affinity
    # semantics through the live reader instead of equating Python map keys.
    if any(type(r['id']) is not str or any(type(p['accountId']) is not int or p['accountId']<=0 for p in r['players'].values()) for r in candidates): return db
    try:
        view = CandidateReads(db, candidates)
        return view
    except BudgetExceeded:
        return db
