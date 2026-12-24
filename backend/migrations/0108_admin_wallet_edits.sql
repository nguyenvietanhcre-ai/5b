CREATE TABLE admin_wallet_edits_v1 (
 id INTEGER PRIMARY KEY,
 student_id INTEGER NOT NULL REFERENCES students(id),
 staff_id INTEGER NOT NULL REFERENCES staff_users(id),
 request_key TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('question_advanced','question_thinking','exam_general','exam_school')),
 delta INTEGER NOT NULL CHECK(delta <> 0),
 before_quantity INTEGER NOT NULL CHECK(before_quantity >= 0),
 after_quantity INTEGER NOT NULL CHECK(after_quantity >= 0),
 trial_family_id INTEGER REFERENCES family_accounts(id),
 trial_starts_at TEXT,
 trial_ends_at TEXT,
 created_at TEXT NOT NULL,
 UNIQUE(student_id,request_key,kind)
);
CREATE INDEX admin_wallet_edits_trial ON admin_wallet_edits_v1(student_id,trial_family_id,trial_starts_at,trial_ends_at,kind);
