-- Opt-in localhost pilot. Immutable authored versions; only issued items grow.
CREATE TABLE context_math_cores (
    core_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
    payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
    content_hash TEXT NOT NULL, PRIMARY KEY(core_id,revision)
);
CREATE TABLE context_skins (
    skin_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
    core_id TEXT NOT NULL, core_revision INTEGER NOT NULL,
    payload_json TEXT NOT NULL CHECK(json_valid(payload_json)), content_hash TEXT NOT NULL,
    PRIMARY KEY(skin_id,revision),
    FOREIGN KEY(core_id,core_revision) REFERENCES context_math_cores(core_id,revision)
);
CREATE TABLE context_questions (
    ordinal INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE, student_id INTEGER NOT NULL REFERENCES students(id),
    core_id TEXT NOT NULL, core_revision INTEGER NOT NULL,
    skin_id TEXT NOT NULL, skin_revision INTEGER NOT NULL,
    a INTEGER NOT NULL, b INTEGER NOT NULL,
    created_at TEXT NOT NULL, submitted_at TEXT,
    submitted_answer TEXT, correct INTEGER CHECK(correct IN (0,1)),
    FOREIGN KEY(core_id,core_revision) REFERENCES context_math_cores(core_id,revision),
    FOREIGN KEY(skin_id,skin_revision) REFERENCES context_skins(skin_id,revision),
    CHECK(a BETWEEN 21 AND 98 AND b>=10 AND b<a AND a%10<b%10),
    CHECK((submitted_at IS NULL AND submitted_answer IS NULL AND correct IS NULL) OR
          (submitted_at IS NOT NULL AND submitted_answer IS NOT NULL AND correct IS NOT NULL))
);
CREATE INDEX context_question_recent ON context_questions(student_id,core_id,ordinal DESC);
CREATE UNIQUE INDEX context_question_pending ON context_questions(student_id,core_id) WHERE submitted_at IS NULL;
CREATE TABLE context_requests (
    student_id INTEGER NOT NULL REFERENCES students(id), request_key TEXT NOT NULL,
    question_id TEXT NOT NULL REFERENCES context_questions(id),
    PRIMARY KEY(student_id,request_key)
);
CREATE INDEX context_request_question ON context_requests(question_id);
CREATE TRIGGER context_core_immutable BEFORE UPDATE ON context_math_cores
BEGIN SELECT RAISE(ABORT,'Context core revisions are immutable'); END;
CREATE TRIGGER context_skin_immutable BEFORE UPDATE ON context_skins
BEGIN SELECT RAISE(ABORT,'Context skin revisions are immutable'); END;
CREATE TRIGGER context_question_pin_immutable BEFORE UPDATE OF student_id,core_id,core_revision,skin_id,skin_revision,a,b,created_at ON context_questions
BEGIN SELECT RAISE(ABORT,'Issued context parameters are immutable'); END;
CREATE TRIGGER context_answer_immutable BEFORE UPDATE ON context_questions WHEN OLD.submitted_at IS NOT NULL
BEGIN SELECT RAISE(ABORT,'Submitted context answers are immutable'); END;
