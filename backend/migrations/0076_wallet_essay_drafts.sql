CREATE TABLE practice_essay_drafts (
 attempt_id INTEGER NOT NULL REFERENCES exam_attempts(id),
 position INTEGER NOT NULL CHECK(position>0),
 explanation TEXT NOT NULL CHECK(length(explanation)<=20000),
 saved_at TEXT NOT NULL,
 PRIMARY KEY(attempt_id,position)
);
CREATE TRIGGER practice_essay_drafts_insert_guard BEFORE INSERT ON practice_essay_drafts
WHEN (SELECT status FROM exam_attempts WHERE id=NEW.attempt_id)='submitted'
BEGIN SELECT RAISE(ABORT,'Submitted explanation is immutable'); END;

CREATE TABLE practice_essay_attachments (
 id TEXT PRIMARY KEY,attempt_id INTEGER NOT NULL REFERENCES exam_attempts(id),
 position INTEGER NOT NULL CHECK(position>0),request_key TEXT NOT NULL,
 filename TEXT NOT NULL,mime TEXT NOT NULL,payload BLOB NOT NULL,size INTEGER NOT NULL,
 sha256 TEXT NOT NULL,created_at TEXT NOT NULL,deleted_at TEXT,
 UNIQUE(attempt_id,request_key)
);
CREATE TRIGGER practice_essay_attachment_insert_guard BEFORE INSERT ON practice_essay_attachments
WHEN (SELECT status FROM exam_attempts WHERE id=NEW.attempt_id)='submitted'
BEGIN SELECT RAISE(ABORT,'Submitted file is immutable'); END;
CREATE TRIGGER practice_essay_attachment_update_guard BEFORE UPDATE ON practice_essay_attachments
WHEN (SELECT status FROM exam_attempts WHERE id=OLD.attempt_id)='submitted'
BEGIN SELECT RAISE(ABORT,'Submitted file is immutable'); END;
CREATE TRIGGER practice_essay_attachment_delete_guard BEFORE DELETE ON practice_essay_attachments
WHEN (SELECT status FROM exam_attempts WHERE id=OLD.attempt_id)='submitted'
BEGIN SELECT RAISE(ABORT,'Submitted file is immutable'); END;
CREATE TRIGGER practice_essay_drafts_update_guard BEFORE UPDATE ON practice_essay_drafts
WHEN (SELECT status FROM exam_attempts WHERE id=OLD.attempt_id)='submitted'
BEGIN SELECT RAISE(ABORT,'Submitted explanation is immutable'); END;
CREATE TRIGGER practice_essay_drafts_delete_guard BEFORE DELETE ON practice_essay_drafts
WHEN (SELECT status FROM exam_attempts WHERE id=OLD.attempt_id)='submitted'
BEGIN SELECT RAISE(ABORT,'Submitted explanation is immutable'); END;
