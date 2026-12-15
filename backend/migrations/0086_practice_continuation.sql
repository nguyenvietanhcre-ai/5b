CREATE TABLE practice_topic_progress_v1 (
 student_id INTEGER NOT NULL REFERENCES students(id),
 grade INTEGER NOT NULL CHECK(grade BETWEEN 1 AND 5),
 kind TEXT NOT NULL CHECK(kind IN('question_advanced','question_thinking')),
 group_key TEXT NOT NULL,
 last_level TEXT NOT NULL DEFAULT '',
 last_topic TEXT NOT NULL DEFAULT '',
 last_exam_id INTEGER REFERENCES exams(id),
 revision INTEGER NOT NULL DEFAULT 0 CHECK(revision>=0),
 PRIMARY KEY(student_id,grade,kind,group_key)
);
-- Published school projections must be rebuilt under the nine-school policy.
-- Source questions, learner history, wallets and old papers are unchanged.
UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1;
