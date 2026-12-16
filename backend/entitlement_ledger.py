"""Transactional entitlement ledger; caller owns transactions and authorization."""

ALLOWED = frozenset(('question_advanced', 'question_thinking', 'exam_general',
                     'exam_school', 'mascot'))

SCHEMA = """
CREATE TABLE entitlement_grants_v1 (
  id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL, kind TEXT NOT NULL,
  source_key TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity > 0),
  starts_at TEXT NOT NULL, ends_at TEXT,
  UNIQUE(student_id, source_key, kind)
);
CREATE TABLE entitlement_spends_v1 (
  id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL, kind TEXT NOT NULL,
  request_key TEXT NOT NULL, grant_id INTEGER NOT NULL REFERENCES entitlement_grants_v1(id),
  quantity INTEGER NOT NULL CHECK(quantity > 0),
  UNIQUE(student_id, kind, request_key, grant_id)
);
CREATE TABLE entitlement_revocations_v4(id INTEGER PRIMARY KEY,grant_id INTEGER NOT NULL,event_key TEXT NOT NULL,quantity INTEGER NOT NULL,created_at TEXT NOT NULL,UNIQUE(grant_id,event_key));
CREATE INDEX entitlement_grants_v1_owner ON entitlement_grants_v1(student_id, kind, starts_at);
CREATE INDEX entitlement_spends_v1_grant ON entitlement_spends_v1(grant_id);
CREATE VIEW entitlements AS
 SELECT g.id,g.student_id,g.kind,g.source_key,g.quantity,g.starts_at,g.ends_at,
        g.quantity-coalesce((SELECT sum(s.quantity) FROM entitlement_spends_v1 s WHERE s.grant_id=g.id),0)
          -coalesce((SELECT sum(r.quantity) FROM entitlement_revocations_v4 r WHERE r.grant_id=g.id),0) AS remaining
 FROM entitlement_grants_v1 g;
"""


def grant(db, student_id, kind, source_key, quantity, starts_at, ends_at=None):
    if kind not in ALLOWED or type(quantity) is not int or quantity <= 0:
        raise ValueError('Invalid grant')
    if not source_key or not starts_at or (ends_at is not None and ends_at <= starts_at):
        raise ValueError('Invalid grant source or period')
    existing = db.execute('SELECT quantity,starts_at,ends_at FROM entitlement_grants_v1 '
                          'WHERE student_id=? AND kind=? AND source_key=?',
                          (student_id, kind, source_key)).fetchone()
    if existing is not None:
        if tuple(existing) != (quantity, starts_at, ends_at):
            raise ValueError('Conflicting grant retry')
        return False
    db.execute('INSERT INTO entitlement_grants_v1 '
               '(student_id,kind,source_key,quantity,starts_at,ends_at) VALUES(?,?,?,?,?,?)',
               (student_id, kind, source_key, quantity, starts_at, ends_at))
    return True


def spend(db, student_id, kind, request_key, quantity, at):
    """Spend under a caller-held SQLite write transaction; retry is idempotent."""
    if not db.in_transaction:
        raise RuntimeError('An active write transaction is required')
    if kind not in ALLOWED or not request_key or type(quantity) is not int or quantity <= 0:
        raise ValueError('Invalid spend')
    rows = db.execute('SELECT grant_id,quantity FROM entitlement_spends_v1 '
                      'WHERE student_id=? AND kind=? AND request_key=? ORDER BY grant_id',
                      (student_id, kind, request_key)).fetchall()
    if rows:
        if sum(row[1] for row in rows) != quantity:
            raise ValueError('Conflicting spend retry')
        return False
    grants = db.execute('SELECT id,remaining FROM entitlements '
                        'WHERE student_id=? AND kind=? AND starts_at<=? '
                        'AND (ends_at IS NULL OR ends_at>?) AND remaining>0 ORDER BY ends_at IS NULL,ends_at,id',
                        (student_id, kind, at, at)).fetchall()
    if sum(row[1] for row in grants) < quantity:
        raise ValueError('Insufficient entitlement')
    remaining = quantity
    for grant_id, available in grants:
        used = min(remaining, available)
        db.execute('INSERT INTO entitlement_spends_v1 '
                   '(student_id,kind,request_key,grant_id,quantity) VALUES(?,?,?,?,?)',
                   (student_id, kind, request_key, grant_id, used))
        remaining -= used
        if not remaining:
            break
    return True
