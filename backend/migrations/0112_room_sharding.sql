-- Additive control/receipt tables only. No user data copied or rewritten.
CREATE TABLE IF NOT EXISTS game_room_routes_v1 (
 room_key TEXT PRIMARY KEY, game TEXT NOT NULL, room_id TEXT NOT NULL,
 join_code TEXT NOT NULL, source_pool TEXT NOT NULL, grade INTEGER NOT NULL,
 owner TEXT NOT NULL CHECK(owner IN ('legacy','room-v1')),
 status TEXT NOT NULL, generation TEXT NOT NULL, metadata_json TEXT NOT NULL,
 created_at INTEGER NOT NULL, UNIQUE(game,room_id), UNIQUE(game,join_code)
);
CREATE INDEX IF NOT EXISTS game_room_routes_waiting_v1
 ON game_room_routes_v1(game,grade,source_pool,status,created_at,room_id);
CREATE UNIQUE INDEX IF NOT EXISTS game_room_group_code_v1
 ON game_room_routes_v1(join_code) WHERE game IN ('capture_flag','animal_race');
CREATE TABLE IF NOT EXISTS game_room_admissions_v1 (
 room_key TEXT NOT NULL REFERENCES game_room_routes_v1(room_key),
 student_id INTEGER NOT NULL REFERENCES students(id),
 generation TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('reserved','active','closed')),
 request_key TEXT NOT NULL, signature TEXT NOT NULL, participant_json TEXT NOT NULL,
 PRIMARY KEY(room_key,student_id), UNIQUE(student_id,request_key)
);
CREATE INDEX IF NOT EXISTS game_room_admissions_owner_v1
 ON game_room_admissions_v1(student_id,state,room_key);
CREATE UNIQUE INDEX IF NOT EXISTS game_room_admissions_generation_v1
 ON game_room_admissions_v1(student_id,generation);
CREATE TABLE IF NOT EXISTS game_room_receipts_v1 (
 event_id TEXT PRIMARY KEY, room_key TEXT NOT NULL REFERENCES game_room_routes_v1(room_key),
 signature TEXT NOT NULL, receipt_json TEXT NOT NULL, applied_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS game_room_control_outbox_v1 (
 control_id TEXT PRIMARY KEY, room_key TEXT NOT NULL REFERENCES game_room_routes_v1(room_key),
 kind TEXT NOT NULL, payload_json TEXT NOT NULL, acknowledged INTEGER NOT NULL DEFAULT 0,
 due_at INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, response_json TEXT, CHECK(acknowledged IN (0,1))
);
CREATE INDEX IF NOT EXISTS game_room_control_due_v1
 ON game_room_control_outbox_v1(acknowledged,due_at,control_id);
