CREATE TABLE mascot_unlock_policy_v2(id INTEGER PRIMARY KEY CHECK(id=1), starts_at TEXT NOT NULL);
INSERT INTO mascot_unlock_policy_v2 VALUES(1,strftime('%Y-%m-%dT%H:%M:%S+00:00','now'));
CREATE TABLE mascot_unlocks_v2(
 student_id INTEGER NOT NULL REFERENCES students(id),
 mascot_id INTEGER NOT NULL REFERENCES mascots(id),
 unlocked_at TEXT NOT NULL, source TEXT NOT NULL,
 PRIMARY KEY(student_id,mascot_id)
);
INSERT OR IGNORE INTO mascot_unlocks_v2
 SELECT s.id,m.id,strftime('%Y-%m-%dT%H:%M:%S+00:00','now'),'default' FROM students s JOIN mascots m ON m.name='Mầm Sách';
INSERT OR IGNORE INTO mascot_unlocks_v2
 SELECT student_id,mascot_id,strftime('%Y-%m-%dT%H:%M:%S+00:00','now'),'legacy-current' FROM student_companions;
INSERT OR IGNORE INTO mascot_unlocks_v2
 SELECT student_id,previous_mascot_id,strftime('%Y-%m-%dT%H:%M:%S+00:00','now'),'legacy-selection' FROM companion_reselections;
INSERT OR IGNORE INTO mascot_unlocks_v2
 SELECT student_id,mascot_id,strftime('%Y-%m-%dT%H:%M:%S+00:00','now'),'legacy-selection' FROM companion_reselections;
-- Preserve the unused initial reselect for existing students only. New students get no free unlock.
INSERT OR IGNORE INTO entitlement_grants_v1(student_id,kind,source_key,quantity,starts_at)
 SELECT id,'mascot','unlock-v2:legacy-initial',1,strftime('%Y-%m-%dT%H:%M:%S+00:00','now')
 FROM students s WHERE NOT EXISTS(SELECT 1 FROM companion_reselections c WHERE c.student_id=s.id);
ALTER TABLE member_bank_levels_v1 ADD COLUMN practice_level TEXT CHECK(practice_level IN ('+1','+2','+3','+3+'));
CREATE TABLE practice_free_requests_v2(
 student_id INTEGER NOT NULL REFERENCES students(id), request_key TEXT NOT NULL,
 criteria_json TEXT NOT NULL, exam_id INTEGER NOT NULL REFERENCES exams(id),
 PRIMARY KEY(student_id,request_key)
);
