-- New rooms separate immutable pinned content from mutable clock/player state.
-- Existing room JSON is retained byte-for-byte; the reader supports both formats.
CREATE TABLE group_question_snapshots_v1 (
 room_id TEXT PRIMARY KEY REFERENCES group_game_rooms(id) ON DELETE CASCADE,
 sha256 TEXT NOT NULL CHECK(length(sha256)=64), payload_json TEXT NOT NULL
);
CREATE TRIGGER group_question_snapshots_immutable BEFORE UPDATE ON group_question_snapshots_v1
BEGIN SELECT RAISE(ABORT,'Pinned group questions are immutable'); END;
