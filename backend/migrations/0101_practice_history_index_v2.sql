-- F02: additive, disposable history projections. No business table reshaping.
CREATE TABLE practice_history_sources_v2 (
 student_id INTEGER NOT NULL, provider TEXT NOT NULL CHECK(provider IN('main','school')),
 attempt_key TEXT NOT NULL, root_key TEXT NOT NULL, display_exam_id TEXT NOT NULL,
 sequence INTEGER NOT NULL, PRIMARY KEY(provider,attempt_key)
);
CREATE INDEX practice_history_root_v2 ON practice_history_sources_v2(student_id,provider,root_key,sequence DESC);
CREATE INDEX practice_history_exam_v2 ON practice_history_sources_v2(provider,display_exam_id,student_id);
CREATE TABLE practice_history_dirty_v2 (
 student_id INTEGER NOT NULL,provider TEXT NOT NULL,root_key TEXT NOT NULL,
 revision INTEGER NOT NULL DEFAULT 1,ticket INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(student_id,provider,root_key)
);
CREATE INDEX practice_history_ticket_v2 ON practice_history_dirty_v2(ticket,student_id,provider,root_key);
CREATE TABLE practice_history_index_v2 (
 student_id INTEGER NOT NULL,provider TEXT NOT NULL,root_key TEXT NOT NULL,
 attempt_key TEXT NOT NULL,display_exam_id TEXT NOT NULL,title TEXT NOT NULL,
 completed INTEGER NOT NULL CHECK(completed IN(0,1)),submitted_at TEXT,started_at TEXT NOT NULL,
 score REAL,priority INTEGER NOT NULL CHECK(priority IN(0,1)),sort_time TEXT NOT NULL,tie TEXT NOT NULL,
 source_revision TEXT NOT NULL,jobs_revision TEXT NOT NULL,projection_version INTEGER NOT NULL DEFAULT 2,policy_due_at TEXT,
 PRIMARY KEY(student_id,provider,root_key)
);
CREATE INDEX practice_history_page_v2 ON practice_history_index_v2(student_id,completed,priority,sort_time DESC,provider DESC,tie DESC);
CREATE INDEX practice_history_policy_v2 ON practice_history_index_v2(policy_due_at,student_id)WHERE policy_due_at IS NOT NULL;
CREATE INDEX practice_history_owner_policy_v2 ON practice_history_index_v2(student_id,policy_due_at)WHERE policy_due_at IS NOT NULL;
CREATE TABLE practice_history_work_v2 (
 id INTEGER PRIMARY KEY CHECK(id=1),main_cursor INTEGER NOT NULL DEFAULT 0,
 school_cursor INTEGER NOT NULL DEFAULT 0,phase INTEGER NOT NULL DEFAULT 0 CHECK(phase IN(0,1,2)),
 ready INTEGER NOT NULL DEFAULT 0 CHECK(ready IN(0,1)),enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN(0,1)),
 next_due_ms INTEGER,capture_revision INTEGER NOT NULL DEFAULT 0
);
INSERT INTO practice_history_work_v2(id,next_due_ms)VALUES(1,0);

CREATE TRIGGER history_source_insert_v2 AFTER INSERT ON practice_history_sources_v2 BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT NEW.student_id,NEW.provider,NEW.root_key WHERE 1)q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_source_update_v2 AFTER UPDATE ON practice_history_sources_v2 BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT OLD.student_id,OLD.provider,OLD.root_key WHERE 1)q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT NEW.student_id,NEW.provider,NEW.root_key WHERE 1)q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_source_delete_v2 AFTER DELETE ON practice_history_sources_v2 BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT OLD.student_id,OLD.provider,OLD.root_key WHERE 1)q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_due_insert_v2 AFTER INSERT ON practice_history_dirty_v2 BEGIN
 UPDATE practice_history_work_v2 SET next_due_ms=0 WHERE id=1 AND(next_due_ms IS NULL OR next_due_ms>0);
END;

CREATE TRIGGER history_due_update_v2 AFTER UPDATE ON practice_history_dirty_v2 BEGIN
 UPDATE practice_history_work_v2 SET next_due_ms=0 WHERE id=1 AND(next_due_ms IS NULL OR next_due_ms>0);
END;

CREATE TRIGGER history_main_insert_v2 AFTER INSERT ON exam_attempts BEGIN
 INSERT INTO practice_history_sources_v2 SELECT a.student_id,'main',CAST(a.id AS TEXT),CAST(COALESCE(r.root_exam_id,a.exam_id)AS TEXT),CAST(a.exam_id AS TEXT),a.id FROM exam_attempts a LEFT JOIN study_retakes r ON r.exam_id=a.exam_id AND r.student_id=a.student_id WHERE a.id=NEW.id ON CONFLICT(provider,attempt_key)DO UPDATE SET student_id=excluded.student_id,root_key=excluded.root_key,display_exam_id=excluded.display_exam_id,sequence=excluded.sequence;
END;

CREATE TRIGGER history_main_update_v2 AFTER UPDATE ON exam_attempts BEGIN
 DELETE FROM practice_history_sources_v2 WHERE provider='main'AND attempt_key=CAST(OLD.id AS TEXT);
 INSERT INTO practice_history_sources_v2 SELECT a.student_id,'main',CAST(a.id AS TEXT),CAST(COALESCE(r.root_exam_id,a.exam_id)AS TEXT),CAST(a.exam_id AS TEXT),a.id FROM exam_attempts a LEFT JOIN study_retakes r ON r.exam_id=a.exam_id AND r.student_id=a.student_id WHERE a.id=NEW.id ON CONFLICT(provider,attempt_key)DO UPDATE SET student_id=excluded.student_id,root_key=excluded.root_key,display_exam_id=excluded.display_exam_id,sequence=excluded.sequence;
END;

CREATE TRIGGER history_main_delete_v2 AFTER DELETE ON exam_attempts BEGIN
 DELETE FROM practice_history_sources_v2 WHERE provider='main'AND attempt_key=CAST(OLD.id AS TEXT);

END;

CREATE TRIGGER history_main_root_insert_v2 AFTER INSERT ON study_retakes BEGIN
 UPDATE practice_history_sources_v2 SET root_key=COALESCE((SELECT CAST(r.root_exam_id AS TEXT)FROM study_retakes r WHERE r.exam_id=CAST(display_exam_id AS INTEGER)AND r.student_id=practice_history_sources_v2.student_id),display_exam_id) WHERE provider='main'AND((display_exam_id=CAST(NEW.exam_id AS TEXT) AND student_id=NEW.student_id));
END;

CREATE TRIGGER history_main_root_update_v2 AFTER UPDATE ON study_retakes BEGIN
 UPDATE practice_history_sources_v2 SET root_key=COALESCE((SELECT CAST(r.root_exam_id AS TEXT)FROM study_retakes r WHERE r.exam_id=CAST(display_exam_id AS INTEGER)AND r.student_id=practice_history_sources_v2.student_id),display_exam_id) WHERE provider='main'AND((display_exam_id=CAST(OLD.exam_id AS TEXT) AND student_id=OLD.student_id) OR (display_exam_id=CAST(NEW.exam_id AS TEXT) AND student_id=NEW.student_id));
END;

CREATE TRIGGER history_main_root_delete_v2 AFTER DELETE ON study_retakes BEGIN
 UPDATE practice_history_sources_v2 SET root_key=COALESCE((SELECT CAST(r.root_exam_id AS TEXT)FROM study_retakes r WHERE r.exam_id=CAST(display_exam_id AS INTEGER)AND r.student_id=practice_history_sources_v2.student_id),display_exam_id) WHERE provider='main'AND((display_exam_id=CAST(OLD.exam_id AS TEXT) AND student_id=OLD.student_id));
END;

CREATE TRIGGER history_school_insert_v2 AFTER INSERT ON school_exam_attempts BEGIN
 INSERT INTO practice_history_sources_v2 SELECT a.student_id,'school',CAST(a.id AS TEXT),COALESCE(r.root_id,a.id),a.id,a.rowid FROM school_exam_attempts a LEFT JOIN school_exam_retakes_v1 r ON r.attempt_id=a.id AND r.student_id=a.student_id WHERE a.id=NEW.id ON CONFLICT(provider,attempt_key)DO UPDATE SET student_id=excluded.student_id,root_key=excluded.root_key,display_exam_id=excluded.display_exam_id,sequence=excluded.sequence;
END;

CREATE TRIGGER history_school_update_v2 AFTER UPDATE ON school_exam_attempts BEGIN
 DELETE FROM practice_history_sources_v2 WHERE provider='school'AND attempt_key=CAST(OLD.id AS TEXT);
 INSERT INTO practice_history_sources_v2 SELECT a.student_id,'school',CAST(a.id AS TEXT),COALESCE(r.root_id,a.id),a.id,a.rowid FROM school_exam_attempts a LEFT JOIN school_exam_retakes_v1 r ON r.attempt_id=a.id AND r.student_id=a.student_id WHERE a.id=NEW.id ON CONFLICT(provider,attempt_key)DO UPDATE SET student_id=excluded.student_id,root_key=excluded.root_key,display_exam_id=excluded.display_exam_id,sequence=excluded.sequence;
END;

CREATE TRIGGER history_school_delete_v2 AFTER DELETE ON school_exam_attempts BEGIN
 DELETE FROM practice_history_sources_v2 WHERE provider='school'AND attempt_key=CAST(OLD.id AS TEXT);

END;

CREATE TRIGGER history_school_root_insert_v2 AFTER INSERT ON school_exam_retakes_v1 BEGIN
 UPDATE practice_history_sources_v2 SET root_key=COALESCE((SELECT r.root_id FROM school_exam_retakes_v1 r WHERE r.attempt_id=attempt_key AND r.student_id=practice_history_sources_v2.student_id),attempt_key) WHERE provider='school'AND((attempt_key=NEW.attempt_id AND student_id=NEW.student_id));
END;

CREATE TRIGGER history_school_root_update_v2 AFTER UPDATE ON school_exam_retakes_v1 BEGIN
 UPDATE practice_history_sources_v2 SET root_key=COALESCE((SELECT r.root_id FROM school_exam_retakes_v1 r WHERE r.attempt_id=attempt_key AND r.student_id=practice_history_sources_v2.student_id),attempt_key) WHERE provider='school'AND((attempt_key=OLD.attempt_id AND student_id=OLD.student_id) OR (attempt_key=NEW.attempt_id AND student_id=NEW.student_id));
END;

CREATE TRIGGER history_school_root_delete_v2 AFTER DELETE ON school_exam_retakes_v1 BEGIN
 UPDATE practice_history_sources_v2 SET root_key=COALESCE((SELECT r.root_id FROM school_exam_retakes_v1 r WHERE r.attempt_id=attempt_key AND r.student_id=practice_history_sources_v2.student_id),attempt_key) WHERE provider='school'AND((attempt_key=OLD.attempt_id AND student_id=OLD.student_id));
END;

CREATE TRIGGER history_change_practice_ai_jobs_insert_v2 AFTER INSERT ON practice_ai_jobs BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider=NEW.provider AND attempt_key=NEW.attempt_id AND student_id=NEW.student_id))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_practice_ai_jobs_update_v2 AFTER UPDATE ON practice_ai_jobs BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider=OLD.provider AND attempt_key=OLD.attempt_id AND student_id=OLD.student_id) OR (provider=NEW.provider AND attempt_key=NEW.attempt_id AND student_id=NEW.student_id))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_practice_ai_jobs_delete_v2 AFTER DELETE ON practice_ai_jobs BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider=OLD.provider AND attempt_key=OLD.attempt_id AND student_id=OLD.student_id))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_exams_insert_v2 AFTER INSERT ON exams BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND display_exam_id=CAST(NEW.id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_exams_update_v2 AFTER UPDATE ON exams WHEN OLD.title IS NOT NEW.title BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND display_exam_id=CAST(OLD.id AS TEXT)) OR (provider='main'AND display_exam_id=CAST(NEW.id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_exams_delete_v2 AFTER DELETE ON exams BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND display_exam_id=CAST(OLD.id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_exam_answers_insert_v2 AFTER INSERT ON exam_answers BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND attempt_key=CAST(NEW.attempt_id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_exam_answers_update_v2 AFTER UPDATE ON exam_answers BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND attempt_key=CAST(OLD.attempt_id AS TEXT)) OR (provider='main'AND attempt_key=CAST(NEW.attempt_id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_exam_answers_delete_v2 AFTER DELETE ON exam_answers BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND attempt_key=CAST(OLD.attempt_id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_exam_draft_answers_insert_v2 AFTER INSERT ON exam_draft_answers BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND attempt_key=CAST(NEW.attempt_id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_exam_draft_answers_update_v2 AFTER UPDATE ON exam_draft_answers BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND attempt_key=CAST(OLD.attempt_id AS TEXT)) OR (provider='main'AND attempt_key=CAST(NEW.attempt_id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_exam_draft_answers_delete_v2 AFTER DELETE ON exam_draft_answers BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND attempt_key=CAST(OLD.attempt_id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_exam_items_insert_v2 AFTER INSERT ON exam_items BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND display_exam_id=CAST(NEW.exam_id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_exam_items_update_v2 AFTER UPDATE ON exam_items BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND display_exam_id=CAST(OLD.exam_id AS TEXT)) OR (provider='main'AND display_exam_id=CAST(NEW.exam_id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_exam_items_delete_v2 AFTER DELETE ON exam_items BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND display_exam_id=CAST(OLD.exam_id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_practice_essay_drafts_insert_v2 AFTER INSERT ON practice_essay_drafts BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND attempt_key=CAST(NEW.attempt_id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_practice_essay_drafts_update_v2 AFTER UPDATE ON practice_essay_drafts BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND attempt_key=CAST(OLD.attempt_id AS TEXT)) OR (provider='main'AND attempt_key=CAST(NEW.attempt_id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_practice_essay_drafts_delete_v2 AFTER DELETE ON practice_essay_drafts BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND attempt_key=CAST(OLD.attempt_id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_practice_essay_attachments_insert_v2 AFTER INSERT ON practice_essay_attachments BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND attempt_key=CAST(NEW.attempt_id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_practice_essay_attachments_update_v2 AFTER UPDATE ON practice_essay_attachments BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND attempt_key=CAST(OLD.attempt_id AS TEXT)) OR (provider='main'AND attempt_key=CAST(NEW.attempt_id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_practice_essay_attachments_delete_v2 AFTER DELETE ON practice_essay_attachments BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND attempt_key=CAST(OLD.attempt_id AS TEXT)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_school_exam_attachments_insert_v2 AFTER INSERT ON school_exam_attachments BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND attempt_key=NEW.attempt_id))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_school_exam_attachments_update_v2 AFTER UPDATE ON school_exam_attachments BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND attempt_key=OLD.attempt_id) OR (provider='school'AND attempt_key=NEW.attempt_id))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_school_exam_attachments_delete_v2 AFTER DELETE ON school_exam_attachments BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND attempt_key=OLD.attempt_id))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_school_paper_versions_insert_v2 AFTER INSERT ON school_paper_versions BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND attempt_key IN(SELECT id FROM school_exam_attempts WHERE paper_id=NEW.paper_key)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_school_paper_versions_update_v2 AFTER UPDATE ON school_paper_versions BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND attempt_key IN(SELECT id FROM school_exam_attempts WHERE paper_id=OLD.paper_key)) OR (provider='school'AND attempt_key IN(SELECT id FROM school_exam_attempts WHERE paper_id=NEW.paper_key)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_school_paper_versions_delete_v2 AFTER DELETE ON school_paper_versions BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND attempt_key IN(SELECT id FROM school_exam_attempts WHERE paper_id=OLD.paper_key)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_question_versions_insert_v2 AFTER INSERT ON question_versions BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND display_exam_id IN(SELECT CAST(exam_id AS TEXT)FROM exam_items WHERE question_version_id=NEW.id)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_question_versions_update_v2 AFTER UPDATE ON question_versions BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND display_exam_id IN(SELECT CAST(exam_id AS TEXT)FROM exam_items WHERE question_version_id=OLD.id)) OR (provider='main'AND display_exam_id IN(SELECT CAST(exam_id AS TEXT)FROM exam_items WHERE question_version_id=NEW.id)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_question_versions_delete_v2 AFTER DELETE ON question_versions BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND display_exam_id IN(SELECT CAST(exam_id AS TEXT)FROM exam_items WHERE question_version_id=OLD.id)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_local_lesson_pins_insert_v2 AFTER INSERT ON local_lesson_pins BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND display_exam_id IN(SELECT CAST(exam_id AS TEXT)FROM exam_items WHERE question_version_id=NEW.version_id)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_local_lesson_pins_update_v2 AFTER UPDATE ON local_lesson_pins BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND display_exam_id IN(SELECT CAST(exam_id AS TEXT)FROM exam_items WHERE question_version_id=OLD.version_id)) OR (provider='main'AND display_exam_id IN(SELECT CAST(exam_id AS TEXT)FROM exam_items WHERE question_version_id=NEW.version_id)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_local_lesson_pins_delete_v2 AFTER DELETE ON local_lesson_pins BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND display_exam_id IN(SELECT CAST(exam_id AS TEXT)FROM exam_items WHERE question_version_id=OLD.version_id)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_local_lesson_versions_insert_v2 AFTER INSERT ON local_lesson_versions BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND display_exam_id IN(SELECT CAST(i.exam_id AS TEXT)FROM exam_items i JOIN local_lesson_pins p ON p.version_id=i.question_version_id WHERE p.content_key=NEW.content_key AND p.lesson_revision=NEW.revision)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_local_lesson_versions_update_v2 AFTER UPDATE ON local_lesson_versions BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND display_exam_id IN(SELECT CAST(i.exam_id AS TEXT)FROM exam_items i JOIN local_lesson_pins p ON p.version_id=i.question_version_id WHERE p.content_key=OLD.content_key AND p.lesson_revision=OLD.revision)) OR (provider='main'AND display_exam_id IN(SELECT CAST(i.exam_id AS TEXT)FROM exam_items i JOIN local_lesson_pins p ON p.version_id=i.question_version_id WHERE p.content_key=NEW.content_key AND p.lesson_revision=NEW.revision)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_local_lesson_versions_delete_v2 AFTER DELETE ON local_lesson_versions BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='main'AND display_exam_id IN(SELECT CAST(i.exam_id AS TEXT)FROM exam_items i JOIN local_lesson_pins p ON p.version_id=i.question_version_id WHERE p.content_key=OLD.content_key AND p.lesson_revision=OLD.revision)))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_students_insert_v2 AFTER INSERT ON students BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id=NEW.id AND attempt_key IN(SELECT id FROM school_exam_attempts WHERE student_id=NEW.id AND json_extract(snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_students_update_v2 AFTER UPDATE ON students WHEN OLD.account_id IS NOT NEW.account_id OR OLD.status IS NOT NEW.status BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id=OLD.id AND attempt_key IN(SELECT id FROM school_exam_attempts WHERE student_id=OLD.id AND json_extract(snapshot,'$.kind')='official')) OR (provider='school'AND student_id=NEW.id AND attempt_key IN(SELECT id FROM school_exam_attempts WHERE student_id=NEW.id AND json_extract(snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_students_delete_v2 AFTER DELETE ON students BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id=OLD.id AND attempt_key IN(SELECT id FROM school_exam_attempts WHERE student_id=OLD.id AND json_extract(snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_accounts_insert_v2 AFTER INSERT ON accounts BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id IN(SELECT id FROM students WHERE account_id=NEW.id)AND attempt_key IN(SELECT a.id FROM school_exam_attempts a JOIN students s ON s.id=a.student_id WHERE s.account_id=NEW.id AND json_extract(a.snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_accounts_update_v2 AFTER UPDATE ON accounts WHEN OLD.vip_expires_at IS NOT NEW.vip_expires_at OR OLD.vip_plus_expires_at IS NOT NEW.vip_plus_expires_at OR OLD.status IS NOT NEW.status BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id IN(SELECT id FROM students WHERE account_id=OLD.id)AND attempt_key IN(SELECT a.id FROM school_exam_attempts a JOIN students s ON s.id=a.student_id WHERE s.account_id=OLD.id AND json_extract(a.snapshot,'$.kind')='official')) OR (provider='school'AND student_id IN(SELECT id FROM students WHERE account_id=NEW.id)AND attempt_key IN(SELECT a.id FROM school_exam_attempts a JOIN students s ON s.id=a.student_id WHERE s.account_id=NEW.id AND json_extract(a.snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_accounts_delete_v2 AFTER DELETE ON accounts BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id IN(SELECT id FROM students WHERE account_id=OLD.id)AND attempt_key IN(SELECT a.id FROM school_exam_attempts a JOIN students s ON s.id=a.student_id WHERE s.account_id=OLD.id AND json_extract(a.snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_access_entitlements_insert_v2 AFTER INSERT ON access_entitlements BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id IN(SELECT id FROM students WHERE account_id=NEW.account_id)AND attempt_key IN(SELECT a.id FROM school_exam_attempts a JOIN students s ON s.id=a.student_id WHERE s.account_id=NEW.account_id AND json_extract(a.snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_access_entitlements_update_v2 AFTER UPDATE ON access_entitlements BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id IN(SELECT id FROM students WHERE account_id=OLD.account_id)AND attempt_key IN(SELECT a.id FROM school_exam_attempts a JOIN students s ON s.id=a.student_id WHERE s.account_id=OLD.account_id AND json_extract(a.snapshot,'$.kind')='official')) OR (provider='school'AND student_id IN(SELECT id FROM students WHERE account_id=NEW.account_id)AND attempt_key IN(SELECT a.id FROM school_exam_attempts a JOIN students s ON s.id=a.student_id WHERE s.account_id=NEW.account_id AND json_extract(a.snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_access_entitlements_delete_v2 AFTER DELETE ON access_entitlements BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id IN(SELECT id FROM students WHERE account_id=OLD.account_id)AND attempt_key IN(SELECT a.id FROM school_exam_attempts a JOIN students s ON s.id=a.student_id WHERE s.account_id=OLD.account_id AND json_extract(a.snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_child_referral_periods_insert_v2 AFTER INSERT ON child_referral_periods BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id IN(SELECT id FROM students WHERE account_id=NEW.account_id)AND attempt_key IN(SELECT a.id FROM school_exam_attempts a JOIN students s ON s.id=a.student_id WHERE s.account_id=NEW.account_id AND json_extract(a.snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_child_referral_periods_update_v2 AFTER UPDATE ON child_referral_periods BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id IN(SELECT id FROM students WHERE account_id=OLD.account_id)AND attempt_key IN(SELECT a.id FROM school_exam_attempts a JOIN students s ON s.id=a.student_id WHERE s.account_id=OLD.account_id AND json_extract(a.snapshot,'$.kind')='official')) OR (provider='school'AND student_id IN(SELECT id FROM students WHERE account_id=NEW.account_id)AND attempt_key IN(SELECT a.id FROM school_exam_attempts a JOIN students s ON s.id=a.student_id WHERE s.account_id=NEW.account_id AND json_extract(a.snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_child_referral_periods_delete_v2 AFTER DELETE ON child_referral_periods BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id IN(SELECT id FROM students WHERE account_id=OLD.account_id)AND attempt_key IN(SELECT a.id FROM school_exam_attempts a JOIN students s ON s.id=a.student_id WHERE s.account_id=OLD.account_id AND json_extract(a.snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_family_referral_rewards_v4_insert_v2 AFTER INSERT ON family_referral_rewards_v4 BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id=NEW.student_id AND attempt_key IN(SELECT id FROM school_exam_attempts WHERE student_id=NEW.student_id AND json_extract(snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_family_referral_rewards_v4_update_v2 AFTER UPDATE ON family_referral_rewards_v4 BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id=OLD.student_id AND attempt_key IN(SELECT id FROM school_exam_attempts WHERE student_id=OLD.student_id AND json_extract(snapshot,'$.kind')='official')) OR (provider='school'AND student_id=NEW.student_id AND attempt_key IN(SELECT id FROM school_exam_attempts WHERE student_id=NEW.student_id AND json_extract(snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_family_referral_rewards_v4_delete_v2 AFTER DELETE ON family_referral_rewards_v4 BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id=OLD.student_id AND attempt_key IN(SELECT id FROM school_exam_attempts WHERE student_id=OLD.student_id AND json_extract(snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_family_signup_trials_v1_insert_v2 AFTER INSERT ON family_signup_trials_v1 BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id=NEW.student_id AND attempt_key IN(SELECT id FROM school_exam_attempts WHERE student_id=NEW.student_id AND json_extract(snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_family_signup_trials_v1_update_v2 AFTER UPDATE ON family_signup_trials_v1 BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id=OLD.student_id AND attempt_key IN(SELECT id FROM school_exam_attempts WHERE student_id=OLD.student_id AND json_extract(snapshot,'$.kind')='official')) OR (provider='school'AND student_id=NEW.student_id AND attempt_key IN(SELECT id FROM school_exam_attempts WHERE student_id=NEW.student_id AND json_extract(snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_family_signup_trials_v1_delete_v2 AFTER DELETE ON family_signup_trials_v1 BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE (provider='school'AND student_id=OLD.student_id AND attempt_key IN(SELECT id FROM school_exam_attempts WHERE student_id=OLD.student_id AND json_extract(snapshot,'$.kind')='official')))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_question_withdrawals_v1_insert_v2 AFTER INSERT ON question_withdrawals_v1 BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE ((provider='main'AND display_exam_id IN(SELECT CAST(i.exam_id AS TEXT)FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE (NEW.source_kind='native'AND CAST(v.id AS TEXT)=NEW.source_key)OR(NEW.source_kind='core'AND CAST(v.question_id AS TEXT)=NEW.source_key)))OR(provider='school'AND attempt_key IN(SELECT a.id FROM school_exam_attempts a,json_each(a.snapshot,'$.questions')q WHERE (NEW.source_kind='school'AND json_extract(q.value,'$.id')||':'||COALESCE(json_extract(q.value,'$.revision'),1)=NEW.source_key)OR(NEW.source_kind='native'AND CAST(json_extract(q.value,'$.sourceVersionId')AS TEXT)=NEW.source_key)))))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_question_withdrawals_v1_update_v2 AFTER UPDATE ON question_withdrawals_v1 BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE ((provider='main'AND display_exam_id IN(SELECT CAST(i.exam_id AS TEXT)FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE (OLD.source_kind='native'AND CAST(v.id AS TEXT)=OLD.source_key)OR(OLD.source_kind='core'AND CAST(v.question_id AS TEXT)=OLD.source_key)))OR(provider='school'AND attempt_key IN(SELECT a.id FROM school_exam_attempts a,json_each(a.snapshot,'$.questions')q WHERE (OLD.source_kind='school'AND json_extract(q.value,'$.id')||':'||COALESCE(json_extract(q.value,'$.revision'),1)=OLD.source_key)OR(OLD.source_kind='native'AND CAST(json_extract(q.value,'$.sourceVersionId')AS TEXT)=OLD.source_key)))) OR ((provider='main'AND display_exam_id IN(SELECT CAST(i.exam_id AS TEXT)FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE (NEW.source_kind='native'AND CAST(v.id AS TEXT)=NEW.source_key)OR(NEW.source_kind='core'AND CAST(v.question_id AS TEXT)=NEW.source_key)))OR(provider='school'AND attempt_key IN(SELECT a.id FROM school_exam_attempts a,json_each(a.snapshot,'$.questions')q WHERE (NEW.source_kind='school'AND json_extract(q.value,'$.id')||':'||COALESCE(json_extract(q.value,'$.revision'),1)=NEW.source_key)OR(NEW.source_kind='native'AND CAST(json_extract(q.value,'$.sourceVersionId')AS TEXT)=NEW.source_key)))))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_question_withdrawals_v1_delete_v2 AFTER DELETE ON question_withdrawals_v1 BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT DISTINCT student_id,provider,root_key FROM practice_history_sources_v2 WHERE ((provider='main'AND display_exam_id IN(SELECT CAST(i.exam_id AS TEXT)FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE (OLD.source_kind='native'AND CAST(v.id AS TEXT)=OLD.source_key)OR(OLD.source_kind='core'AND CAST(v.question_id AS TEXT)=OLD.source_key)))OR(provider='school'AND attempt_key IN(SELECT a.id FROM school_exam_attempts a,json_each(a.snapshot,'$.questions')q WHERE (OLD.source_kind='school'AND json_extract(q.value,'$.id')||':'||COALESCE(json_extract(q.value,'$.revision'),1)=OLD.source_key)OR(OLD.source_kind='native'AND CAST(json_extract(q.value,'$.sourceVersionId')AS TEXT)=OLD.source_key)))))q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_entitlement_spends_v1_insert_v2 AFTER INSERT ON entitlement_spends_v1 WHEN (NEW.kind<>'mascot') BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT a.student_id,'main',CAST(COALESCE(r.root_exam_id,a.exam_id)AS TEXT)FROM exam_attempts a LEFT JOIN study_retakes r ON r.exam_id=a.exam_id AND r.student_id=a.student_id WHERE a.student_id=NEW.student_id AND a.request_key='member:'||substr(NEW.request_key,8)AND substr(NEW.request_key,1,7)='export:'AND NEW.kind IN('question_advanced','question_thinking','exam_general') UNION SELECT a.student_id,'school',COALESCE(r.root_id,a.id)FROM school_exam_attempts a LEFT JOIN school_exam_retakes_v1 r ON r.attempt_id=a.id AND r.student_id=a.student_id WHERE a.student_id=NEW.student_id AND a.request_key=substr(NEW.request_key,8)AND substr(NEW.request_key,1,7)='school:'AND NEW.kind='exam_school')q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_entitlement_spends_v1_update_v2 AFTER UPDATE ON entitlement_spends_v1 WHEN (OLD.kind<>'mascot') OR (NEW.kind<>'mascot') BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT a.student_id,'main',CAST(COALESCE(r.root_exam_id,a.exam_id)AS TEXT)FROM exam_attempts a LEFT JOIN study_retakes r ON r.exam_id=a.exam_id AND r.student_id=a.student_id WHERE a.student_id=OLD.student_id AND a.request_key='member:'||substr(OLD.request_key,8)AND substr(OLD.request_key,1,7)='export:'AND OLD.kind IN('question_advanced','question_thinking','exam_general') UNION SELECT a.student_id,'school',COALESCE(r.root_id,a.id)FROM school_exam_attempts a LEFT JOIN school_exam_retakes_v1 r ON r.attempt_id=a.id AND r.student_id=a.student_id WHERE a.student_id=OLD.student_id AND a.request_key=substr(OLD.request_key,8)AND substr(OLD.request_key,1,7)='school:'AND OLD.kind='exam_school' UNION SELECT a.student_id,'main',CAST(COALESCE(r.root_exam_id,a.exam_id)AS TEXT)FROM exam_attempts a LEFT JOIN study_retakes r ON r.exam_id=a.exam_id AND r.student_id=a.student_id WHERE a.student_id=NEW.student_id AND a.request_key='member:'||substr(NEW.request_key,8)AND substr(NEW.request_key,1,7)='export:'AND NEW.kind IN('question_advanced','question_thinking','exam_general') UNION SELECT a.student_id,'school',COALESCE(r.root_id,a.id)FROM school_exam_attempts a LEFT JOIN school_exam_retakes_v1 r ON r.attempt_id=a.id AND r.student_id=a.student_id WHERE a.student_id=NEW.student_id AND a.request_key=substr(NEW.request_key,8)AND substr(NEW.request_key,1,7)='school:'AND NEW.kind='exam_school')q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_entitlement_spends_v1_delete_v2 AFTER DELETE ON entitlement_spends_v1 WHEN (OLD.kind<>'mascot') BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT a.student_id,'main',CAST(COALESCE(r.root_exam_id,a.exam_id)AS TEXT)FROM exam_attempts a LEFT JOIN study_retakes r ON r.exam_id=a.exam_id AND r.student_id=a.student_id WHERE a.student_id=OLD.student_id AND a.request_key='member:'||substr(OLD.request_key,8)AND substr(OLD.request_key,1,7)='export:'AND OLD.kind IN('question_advanced','question_thinking','exam_general') UNION SELECT a.student_id,'school',COALESCE(r.root_id,a.id)FROM school_exam_attempts a LEFT JOIN school_exam_retakes_v1 r ON r.attempt_id=a.id AND r.student_id=a.student_id WHERE a.student_id=OLD.student_id AND a.request_key=substr(OLD.request_key,8)AND substr(OLD.request_key,1,7)='school:'AND OLD.kind='exam_school')q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_entitlement_issues_v1_insert_v2 AFTER INSERT ON entitlement_issues_v1 WHEN (1) BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT a.student_id,'main',CAST(COALESCE(r.root_exam_id,a.exam_id)AS TEXT)FROM exam_attempts a LEFT JOIN study_retakes r ON r.exam_id=a.exam_id AND r.student_id=a.student_id WHERE a.student_id=NEW.student_id AND a.request_key='member:'||NEW.request_key)q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_entitlement_issues_v1_update_v2 AFTER UPDATE ON entitlement_issues_v1 WHEN (1) OR (1) BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT a.student_id,'main',CAST(COALESCE(r.root_exam_id,a.exam_id)AS TEXT)FROM exam_attempts a LEFT JOIN study_retakes r ON r.exam_id=a.exam_id AND r.student_id=a.student_id WHERE a.student_id=OLD.student_id AND a.request_key='member:'||OLD.request_key UNION SELECT a.student_id,'main',CAST(COALESCE(r.root_exam_id,a.exam_id)AS TEXT)FROM exam_attempts a LEFT JOIN study_retakes r ON r.exam_id=a.exam_id AND r.student_id=a.student_id WHERE a.student_id=NEW.student_id AND a.request_key='member:'||NEW.request_key)q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_entitlement_issues_v1_delete_v2 AFTER DELETE ON entitlement_issues_v1 WHEN (1) BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT a.student_id,'main',CAST(COALESCE(r.root_exam_id,a.exam_id)AS TEXT)FROM exam_attempts a LEFT JOIN study_retakes r ON r.exam_id=a.exam_id AND r.student_id=a.student_id WHERE a.student_id=OLD.student_id AND a.request_key='member:'||OLD.request_key)q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_signup_trial_issues_v1_insert_v2 AFTER INSERT ON signup_trial_issues_v1 WHEN (NEW.quantity>0 AND NEW.exam_id IS NOT NULL) BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT a.student_id,'main',CAST(COALESCE(r.root_exam_id,a.exam_id)AS TEXT)FROM exam_attempts a LEFT JOIN study_retakes r ON r.exam_id=a.exam_id AND r.student_id=a.student_id WHERE a.exam_id=NEW.exam_id AND a.student_id=NEW.student_id AND a.request_key='member:'||NEW.request_key AND NEW.quantity>0)q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_signup_trial_issues_v1_update_v2 AFTER UPDATE ON signup_trial_issues_v1 WHEN (OLD.quantity>0 AND OLD.exam_id IS NOT NULL) OR (NEW.quantity>0 AND NEW.exam_id IS NOT NULL) BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT a.student_id,'main',CAST(COALESCE(r.root_exam_id,a.exam_id)AS TEXT)FROM exam_attempts a LEFT JOIN study_retakes r ON r.exam_id=a.exam_id AND r.student_id=a.student_id WHERE a.exam_id=OLD.exam_id AND a.student_id=OLD.student_id AND a.request_key='member:'||OLD.request_key AND OLD.quantity>0 UNION SELECT a.student_id,'main',CAST(COALESCE(r.root_exam_id,a.exam_id)AS TEXT)FROM exam_attempts a LEFT JOIN study_retakes r ON r.exam_id=a.exam_id AND r.student_id=a.student_id WHERE a.exam_id=NEW.exam_id AND a.student_id=NEW.student_id AND a.request_key='member:'||NEW.request_key AND NEW.quantity>0)q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;

CREATE TRIGGER history_change_signup_trial_issues_v1_delete_v2 AFTER DELETE ON signup_trial_issues_v1 WHEN (OLD.quantity>0 AND OLD.exam_id IS NOT NULL) BEGIN
 UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1; INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket) SELECT q.*,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1) FROM (SELECT a.student_id,'main',CAST(COALESCE(r.root_exam_id,a.exam_id)AS TEXT)FROM exam_attempts a LEFT JOIN study_retakes r ON r.exam_id=a.exam_id AND r.student_id=a.student_id WHERE a.exam_id=OLD.exam_id AND a.student_id=OLD.student_id AND a.request_key='member:'||OLD.request_key AND OLD.quantity>0)q WHERE 1 ON CONFLICT(student_id,provider,root_key)DO UPDATE SET revision=revision+1,ticket=excluded.ticket;
END;
