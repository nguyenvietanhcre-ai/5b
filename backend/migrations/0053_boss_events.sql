-- Additive local boss-event support. Preserve historical game claims and limits.
CREATE TABLE game_claims_boss_new (
 student_id INTEGER PRIMARY KEY REFERENCES students(id),
 account_id INTEGER NOT NULL UNIQUE REFERENCES accounts(id),
 claim_id TEXT NOT NULL UNIQUE,
 game TEXT NOT NULL CHECK(game IN ('duel','capture_flag','animal_race','boss')),
 play_mode TEXT NOT NULL CHECK(play_mode IN ('human','bot')),
 room_id TEXT NOT NULL, source_pool TEXT NOT NULL, payload_json TEXT NOT NULL,
 created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, expires_at INTEGER NOT NULL
);
INSERT INTO game_claims_boss_new SELECT * FROM game_claims;
DROP TABLE game_claims;
ALTER TABLE game_claims_boss_new RENAME TO game_claims;
CREATE INDEX game_claim_room ON game_claims(game,room_id);

CREATE TABLE child_game_limits_boss_new (
 student_id INTEGER NOT NULL REFERENCES family_children(student_id),
 game TEXT NOT NULL CHECK(game IN ('duel','capture_flag','animal_race','boss')),
 daily_limit INTEGER CHECK(daily_limit IS NULL OR (typeof(daily_limit)='integer' AND daily_limit BETWEEN 0 AND 1000)),
 PRIMARY KEY(student_id,game)
);
INSERT INTO child_game_limits_boss_new SELECT * FROM child_game_limits;
-- Preserve existing parental limit for the slot being replaced, including 0.
INSERT INTO child_game_limits_boss_new(student_id,game,daily_limit)
 SELECT student_id,'boss',daily_limit FROM child_game_limits WHERE game='capture_flag';
DROP TABLE child_game_limits;
ALTER TABLE child_game_limits_boss_new RENAME TO child_game_limits;

CREATE TABLE boss_banks (
 revision TEXT PRIMARY KEY, sha256 TEXT NOT NULL UNIQUE, payload_json TEXT NOT NULL,
 reviewed_by INTEGER NOT NULL REFERENCES staff_users(id), reviewed_at TEXT NOT NULL,
 active INTEGER NOT NULL DEFAULT 0 CHECK(active IN (0,1))
);
CREATE UNIQUE INDEX boss_one_active_bank ON boss_banks(active) WHERE active=1;
CREATE TABLE boss_events (
 id TEXT PRIMARY KEY, boss TEXT NOT NULL, day TEXT NOT NULL, slot TEXT NOT NULL,
 opens_at INTEGER NOT NULL, closes_at INTEGER NOT NULL, max_hp INTEGER NOT NULL,
 hp INTEGER NOT NULL, status TEXT NOT NULL, final_student INTEGER REFERENCES students(id),
 settled INTEGER NOT NULL DEFAULT 0, bank_revision TEXT NOT NULL REFERENCES boss_banks(revision),
 UNIQUE(day,slot), CHECK(hp>=0 AND hp<=max_hp)
);
CREATE TABLE boss_members (
 event_id TEXT NOT NULL REFERENCES boss_events(id), student_id INTEGER NOT NULL REFERENCES students(id),
 grade INTEGER NOT NULL CHECK(grade BETWEEN 1 AND 5), submitted INTEGER NOT NULL DEFAULT 0,
 correct INTEGER NOT NULL DEFAULT 0, current_id TEXT, current_payload TEXT, current_issued INTEGER,
 issued INTEGER NOT NULL DEFAULT 0, last_seen INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(event_id,student_id)
);
CREATE TABLE boss_issued (
 event_id TEXT NOT NULL, student_id INTEGER NOT NULL, question_id TEXT NOT NULL,
 PRIMARY KEY(event_id,student_id,question_id),
 FOREIGN KEY(event_id,student_id) REFERENCES boss_members(event_id,student_id)
);
CREATE TABLE boss_answers (
 event_id TEXT NOT NULL, student_id INTEGER NOT NULL, request_id TEXT NOT NULL,
 question_id TEXT NOT NULL, answer_hash TEXT NOT NULL, correct INTEGER NOT NULL, damage INTEGER NOT NULL,
 PRIMARY KEY(event_id,student_id,request_id), UNIQUE(event_id,student_id,question_id),
 FOREIGN KEY(event_id,student_id) REFERENCES boss_members(event_id,student_id)
);
CREATE TABLE boss_rewards (
 event_id TEXT NOT NULL, student_id INTEGER NOT NULL, kind TEXT NOT NULL, xp INTEGER NOT NULL,
 PRIMARY KEY(event_id,student_id,kind),
 FOREIGN KEY(event_id,student_id) REFERENCES boss_members(event_id,student_id)
);
CREATE INDEX boss_events_pending ON boss_events(status,closes_at,settled);
