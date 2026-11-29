-- New entitlements are separate from the existing purchased-credit tables.
-- Existing grants and subscriptions are intentionally untouched by migration.
CREATE TABLE member_bank_levels_v1 (
 version_id INTEGER PRIMARY KEY REFERENCES question_versions(id),
 level INTEGER NOT NULL CHECK(level BETWEEN 1 AND 5),
 approved INTEGER NOT NULL CHECK(approved IN (0,1)),
 reviewed_by TEXT NOT NULL CHECK(length(reviewed_by)>0),
 source TEXT NOT NULL CHECK(length(source)>0)
);
CREATE TABLE membership_legacy_periods_v1 (
 student_id INTEGER NOT NULL REFERENCES students(id), tier TEXT NOT NULL CHECK(tier IN ('VIP','VIP+')),
 starts_at TEXT NOT NULL, ends_at TEXT NOT NULL, PRIMARY KEY(student_id,tier)
);
CREATE TABLE membership_epoch_v1 (
  id INTEGER PRIMARY KEY CHECK(id=1), starts_at TEXT NOT NULL
);
INSERT INTO membership_epoch_v1 VALUES(1,strftime('%Y-%m-%dT%H:%M:%S+00:00','now'));
CREATE TABLE entitlement_grants_v1 (
  id INTEGER PRIMARY KEY,
  student_id INTEGER NOT NULL REFERENCES students(id),
  kind TEXT NOT NULL CHECK(kind IN ('question_advanced','question_thinking','exam_general','exam_school','mascot')),
  source_key TEXT NOT NULL,
  quantity INTEGER NOT NULL CHECK(quantity > 0),
  starts_at TEXT NOT NULL,
  ends_at TEXT,
  UNIQUE(student_id, source_key, kind)
);
CREATE TABLE entitlement_spends_v1 (
  id INTEGER PRIMARY KEY,
  student_id INTEGER NOT NULL REFERENCES students(id),
  kind TEXT NOT NULL CHECK(kind IN ('question_advanced','question_thinking','exam_general','exam_school','mascot')),
  request_key TEXT NOT NULL,
  grant_id INTEGER NOT NULL REFERENCES entitlement_grants_v1(id),
  quantity INTEGER NOT NULL CHECK(quantity > 0),
  UNIQUE(student_id, kind, request_key, grant_id)
);
CREATE INDEX entitlement_grants_v1_owner ON entitlement_grants_v1(student_id, kind, starts_at);
CREATE INDEX entitlement_spends_v1_grant ON entitlement_spends_v1(grant_id);
-- An issued set is persisted alongside its debit so a retry returns the same set.
CREATE TABLE entitlement_issues_v1 (
  id INTEGER PRIMARY KEY,
  student_id INTEGER NOT NULL REFERENCES students(id),
  request_key TEXT NOT NULL,
  request_hash TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('question_advanced','question_thinking','exam_general','exam_school')),
  quantity INTEGER NOT NULL CHECK(quantity > 0),
  payload_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(student_id, request_key)
);
CREATE TRIGGER entitlement_grants_v1_immutable_update BEFORE UPDATE ON entitlement_grants_v1
BEGIN SELECT RAISE(ABORT, 'entitlement grants are immutable'); END;
CREATE TRIGGER entitlement_grants_v1_immutable_delete BEFORE DELETE ON entitlement_grants_v1
BEGIN SELECT RAISE(ABORT, 'entitlement grants are immutable'); END;
CREATE TRIGGER entitlement_spends_v1_immutable_update BEFORE UPDATE ON entitlement_spends_v1
BEGIN SELECT RAISE(ABORT, 'entitlement spends are immutable'); END;
CREATE TRIGGER entitlement_spends_v1_immutable_delete BEFORE DELETE ON entitlement_spends_v1
BEGIN SELECT RAISE(ABORT, 'entitlement spends are immutable'); END;
CREATE TRIGGER entitlement_spends_v1_matching_grant BEFORE INSERT ON entitlement_spends_v1
WHEN NOT EXISTS(SELECT 1 FROM entitlement_grants_v1 g
                WHERE g.id=NEW.grant_id AND g.student_id=NEW.student_id AND g.kind=NEW.kind)
BEGIN SELECT RAISE(ABORT, 'entitlement owner or kind mismatch'); END;
CREATE TRIGGER entitlement_spends_v1_no_overspend BEFORE INSERT ON entitlement_spends_v1
WHEN NEW.quantity + COALESCE((SELECT SUM(s.quantity) FROM entitlement_spends_v1 s
                              WHERE s.grant_id=NEW.grant_id),0) >
     (SELECT quantity FROM entitlement_grants_v1 WHERE id=NEW.grant_id)
BEGIN SELECT RAISE(ABORT, 'insufficient entitlement'); END;
