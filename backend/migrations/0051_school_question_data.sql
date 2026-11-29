CREATE TABLE school_paper_versions (
 id TEXT PRIMARY KEY, paper_key TEXT NOT NULL, revision INTEGER NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('official','simulation')), school TEXT NOT NULL, exam_year INTEGER,
 payload_json TEXT NOT NULL CHECK(json_valid(payload_json)), payload_sha256 TEXT NOT NULL,
 UNIQUE(paper_key,revision)
);
CREATE TABLE school_question_versions (
 id TEXT PRIMARY KEY, revision INTEGER NOT NULL, label TEXT NOT NULL,
 prompt_json TEXT NOT NULL CHECK(json_valid(prompt_json)), response_mode TEXT NOT NULL CHECK(response_mode IN ('typed','choice','essay')),
 options_json TEXT NOT NULL CHECK(json_valid(options_json)), grading_json TEXT NOT NULL CHECK(json_valid(grading_json)),
 solution_json TEXT NOT NULL CHECK(json_valid(solution_json)), source_json TEXT NOT NULL CHECK(json_valid(source_json))
);
CREATE TABLE school_paper_items (
 paper_version_id TEXT NOT NULL REFERENCES school_paper_versions(id), position INTEGER NOT NULL,
 question_version_id TEXT NOT NULL REFERENCES school_question_versions(id), PRIMARY KEY(paper_version_id,position)
);
CREATE TRIGGER school_paper_immutable BEFORE UPDATE ON school_paper_versions BEGIN SELECT RAISE(ABORT,'Create a new paper revision'); END;
CREATE TRIGGER school_question_immutable BEFORE UPDATE ON school_question_versions BEGIN SELECT RAISE(ABORT,'Create a new question revision'); END;
CREATE TRIGGER school_item_immutable BEFORE UPDATE ON school_paper_items BEGIN SELECT RAISE(ABORT,'Paper membership is immutable'); END;
CREATE TABLE school_exam_attachments (
 id TEXT PRIMARY KEY, attempt_id TEXT NOT NULL REFERENCES school_exam_attempts(id), position INTEGER NOT NULL,
 filename TEXT NOT NULL, mime TEXT NOT NULL, payload BLOB NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL,
 request_key TEXT NOT NULL, created_at TEXT NOT NULL, deleted_at TEXT,
 UNIQUE(attempt_id,request_key)
);
CREATE INDEX school_attachment_question ON school_exam_attachments(attempt_id,position,deleted_at);
CREATE TRIGGER school_attachment_closed_insert BEFORE INSERT ON school_exam_attachments
 WHEN (SELECT submitted_at FROM school_exam_attempts WHERE id=NEW.attempt_id) IS NOT NULL
 BEGIN SELECT RAISE(ABORT,'Exam already submitted'); END;
CREATE TRIGGER school_attachment_closed_update BEFORE UPDATE ON school_exam_attachments
 WHEN (SELECT submitted_at FROM school_exam_attempts WHERE id=OLD.attempt_id) IS NOT NULL
 BEGIN SELECT RAISE(ABORT,'Exam already submitted'); END;
CREATE TRIGGER school_attachment_payload_immutable BEFORE UPDATE OF id,attempt_id,position,filename,mime,payload,sha256,size,request_key,created_at ON school_exam_attachments
 BEGIN SELECT RAISE(ABORT,'Attachment is immutable'); END;
CREATE TABLE school_exam_cursors (attempt_id TEXT PRIMARY KEY REFERENCES school_exam_attempts(id), position INTEGER NOT NULL);
CREATE TABLE school_exam_scratchpads (
 attempt_id TEXT NOT NULL REFERENCES school_exam_attempts(id), position INTEGER NOT NULL,
 revision INTEGER NOT NULL, note_json TEXT NOT NULL CHECK(json_valid(note_json)), request_key TEXT NOT NULL, updated_at TEXT NOT NULL,
 PRIMARY KEY(attempt_id,position)
);
