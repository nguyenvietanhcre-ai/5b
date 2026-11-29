-- Time-limited cosmetic awards; preserve all boss results and experience.
CREATE TABLE boss_decorations (
 event_id TEXT NOT NULL,
 student_id INTEGER NOT NULL,
 boss TEXT NOT NULL,
 awarded_at INTEGER NOT NULL,
 expires_at INTEGER NOT NULL CHECK(expires_at > awarded_at),
 PRIMARY KEY(event_id,student_id),
 FOREIGN KEY(event_id,student_id) REFERENCES boss_members(event_id,student_id)
);
CREATE INDEX boss_decorations_student_expiry ON boss_decorations(student_id,expires_at);
CREATE TABLE boss_decoration_selection (
 student_id INTEGER PRIMARY KEY REFERENCES students(id),
 boss TEXT NOT NULL,
 selected_at INTEGER NOT NULL
);
