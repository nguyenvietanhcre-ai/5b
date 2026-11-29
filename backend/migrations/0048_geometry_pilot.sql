CREATE TABLE geometry_questions (
 ordinal INTEGER PRIMARY KEY AUTOINCREMENT,
 id TEXT NOT NULL UNIQUE, student_id INTEGER NOT NULL REFERENCES students(id),
 core TEXT NOT NULL CHECK(core IN ('perimeter','area','length','elapsed')),
 revision INTEGER NOT NULL CHECK(revision=1), skin INTEGER NOT NULL,
 parameters TEXT NOT NULL CHECK(json_valid(parameters)), snapshot TEXT NOT NULL CHECK(json_valid(snapshot)),
 created_at TEXT NOT NULL, submitted_at TEXT, submitted_answer TEXT, correct INTEGER CHECK(correct IN (0,1)),
 CHECK((submitted_at IS NULL AND submitted_answer IS NULL AND correct IS NULL) OR
       (submitted_at IS NOT NULL AND submitted_answer IS NOT NULL AND correct IS NOT NULL))
);
CREATE INDEX geometry_recent ON geometry_questions(student_id,core,ordinal DESC);
CREATE UNIQUE INDEX geometry_pending ON geometry_questions(student_id,core) WHERE submitted_at IS NULL;
CREATE TABLE geometry_requests (student_id INTEGER NOT NULL REFERENCES students(id), request_key TEXT NOT NULL,
 question_id TEXT NOT NULL REFERENCES geometry_questions(id), PRIMARY KEY(student_id,request_key));
CREATE TRIGGER geometry_pinned BEFORE UPDATE OF student_id,core,revision,skin,parameters,snapshot,created_at ON geometry_questions
 BEGIN SELECT RAISE(ABORT,'Issued geometry question is immutable'); END;
CREATE TRIGGER geometry_answer_fixed BEFORE UPDATE ON geometry_questions WHEN OLD.submitted_at IS NOT NULL
 BEGIN SELECT RAISE(ABORT,'Submitted answer is immutable'); END;
