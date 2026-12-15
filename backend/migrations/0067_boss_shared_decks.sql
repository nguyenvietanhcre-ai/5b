-- New events use immutable per-grade decks; retain completed/legacy records.
ALTER TABLE boss_events ADD COLUMN deck_mode INTEGER NOT NULL DEFAULT 0;
ALTER TABLE boss_members ADD COLUMN resolved INTEGER NOT NULL DEFAULT 0;
ALTER TABLE boss_members ADD COLUMN timed_out INTEGER NOT NULL DEFAULT 0;
UPDATE boss_members SET resolved=submitted;
CREATE TABLE boss_decks (
 event_id TEXT NOT NULL REFERENCES boss_events(id), grade INTEGER NOT NULL CHECK(grade BETWEEN 1 AND 5),
 bank_revision TEXT NOT NULL, sha256 TEXT NOT NULL, payload_json TEXT NOT NULL,
 PRIMARY KEY(event_id,grade)
);
CREATE TABLE boss_timeouts (
 event_id TEXT NOT NULL, student_id INTEGER NOT NULL, ordinal INTEGER NOT NULL CHECK(ordinal BETWEEN 1 AND 30),
 question_id TEXT NOT NULL, expired_at INTEGER NOT NULL,
 PRIMARY KEY(event_id,student_id,ordinal),
 FOREIGN KEY(event_id,student_id) REFERENCES boss_members(event_id,student_id)
);
CREATE INDEX boss_members_due ON boss_members(current_issued) WHERE current_id IS NOT NULL;
CREATE INDEX boss_members_grade_board ON boss_members(event_id,grade,correct DESC,answer_seconds,student_id);
