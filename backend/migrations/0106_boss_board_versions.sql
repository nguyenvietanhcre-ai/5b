-- Derived invalidation only. Existing games, answers, deadlines and rewards stay.
CREATE TABLE boss_board_epoch_v1(
 id INTEGER PRIMARY KEY CHECK(id=1),epoch TEXT NOT NULL,names_version TEXT NOT NULL
);
INSERT INTO boss_board_epoch_v1 VALUES(1,lower(hex(randomblob(16))),lower(hex(randomblob(16))));
CREATE TABLE boss_board_versions_v1(
 event_id TEXT NOT NULL REFERENCES boss_events(id),grade INTEGER NOT NULL,
 version TEXT NOT NULL,PRIMARY KEY(event_id,grade)
);
INSERT INTO boss_board_versions_v1 SELECT event_id,grade,lower(hex(randomblob(16)))FROM boss_members WHERE submitted>0 GROUP BY event_id,grade;

CREATE TRIGGER boss_board_insert_v1 AFTER INSERT ON boss_members WHEN NEW.submitted>0
BEGIN
 INSERT INTO boss_board_versions_v1 VALUES(NEW.event_id,NEW.grade,lower(hex(randomblob(16)))) ON CONFLICT(event_id,grade)DO UPDATE SET version=excluded.version;
END;
CREATE TRIGGER boss_board_delete_v1 AFTER DELETE ON boss_members WHEN OLD.submitted>0
BEGIN
 INSERT INTO boss_board_versions_v1 VALUES(OLD.event_id,OLD.grade,lower(hex(randomblob(16)))) ON CONFLICT(event_id,grade)DO UPDATE SET version=excluded.version;
END;
CREATE TRIGGER boss_board_update_v1 AFTER UPDATE OF grade,submitted,correct,answer_seconds ON boss_members
WHEN(OLD.submitted>0 OR NEW.submitted>0)AND(OLD.grade IS NOT NEW.grade OR OLD.submitted IS NOT NEW.submitted OR OLD.correct IS NOT NEW.correct OR OLD.answer_seconds IS NOT NEW.answer_seconds)
BEGIN
 INSERT INTO boss_board_versions_v1 VALUES(OLD.event_id,OLD.grade,lower(hex(randomblob(16)))) ON CONFLICT(event_id,grade)DO UPDATE SET version=excluded.version;
 INSERT INTO boss_board_versions_v1 SELECT NEW.event_id,NEW.grade,lower(hex(randomblob(16)))WHERE NEW.grade IS NOT OLD.grade ON CONFLICT(event_id,grade)DO UPDATE SET version=excluded.version;
END;
CREATE TRIGGER boss_board_names_v1 AFTER UPDATE OF full_name ON students WHEN OLD.full_name IS NOT NEW.full_name
BEGIN
 UPDATE boss_board_epoch_v1 SET names_version=lower(hex(randomblob(16)))WHERE id=1;
END;
