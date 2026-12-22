-- F03: derived facts only. No source, reward, XP or retention changes.
CREATE TABLE group_game_results_v1(
 room_id TEXT NOT NULL REFERENCES group_game_rooms(id)ON DELETE CASCADE,
 student_id INTEGER NOT NULL,mode TEXT NOT NULL CHECK(mode IN('capture_flag','animal_race')),
 outcome TEXT NOT NULL CHECK(outcome IN('win','lose','draw')),source_revision INTEGER NOT NULL,
 PRIMARY KEY(room_id,student_id)
);
CREATE INDEX group_game_results_owner_v1 ON group_game_results_v1(student_id,outcome);
CREATE TABLE group_game_result_work_v1(
 id INTEGER PRIMARY KEY CHECK(id=1),cursor INTEGER,
 ready INTEGER NOT NULL DEFAULT 0 CHECK(ready IN(0,1)),enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN(0,1)),
 capture_enabled INTEGER NOT NULL DEFAULT 1 CHECK(capture_enabled IN(0,1)),
 capture_revision INTEGER NOT NULL DEFAULT 0,conflict_room_id TEXT
);
INSERT INTO group_game_result_work_v1(id)VALUES(1);
CREATE TRIGGER group_results_before_insert_v1 BEFORE INSERT ON group_game_rooms BEGIN
 UPDATE group_game_result_work_v1 SET conflict_room_id=(SELECT id FROM group_game_rooms WHERE code=NEW.code AND id<>NEW.id)WHERE id=1 AND conflict_room_id IS NOT (SELECT id FROM group_game_rooms WHERE code=NEW.code AND id<>NEW.id);
END;
CREATE TRIGGER group_results_before_update_v1 BEFORE UPDATE ON group_game_rooms WHEN OLD.id IS NOT NEW.id OR OLD.rowid IS NOT NEW.rowid OR OLD.code IS NOT NEW.code OR OLD.mode IS NOT NEW.mode OR OLD.status IS NOT NEW.status OR OLD.payload_json IS NOT NEW.payload_json BEGIN
 UPDATE group_game_result_work_v1 SET conflict_room_id=(SELECT id FROM group_game_rooms WHERE code=NEW.code AND id<>NEW.id AND id<>OLD.id)WHERE id=1 AND conflict_room_id IS NOT (SELECT id FROM group_game_rooms WHERE code=NEW.code AND id<>NEW.id AND id<>OLD.id);
END;
CREATE TRIGGER group_results_after_insert_v1 AFTER INSERT ON group_game_rooms WHEN (NEW.status='finished' OR EXISTS(SELECT 1 FROM group_game_results_v1 WHERE room_id=NEW.id)OR(SELECT conflict_room_id FROM group_game_result_work_v1 WHERE id=1)IS NOT NULL)BEGIN
 UPDATE group_game_result_work_v1 SET capture_revision=capture_revision+1 WHERE id=1;
 DELETE FROM group_game_results_v1 WHERE room_id=NEW.id;
 DELETE FROM group_game_results_v1 WHERE room_id=(SELECT conflict_room_id FROM group_game_result_work_v1 WHERE id=1)AND NOT EXISTS(SELECT 1 FROM group_game_rooms r WHERE r.id=group_game_results_v1.room_id);
 INSERT INTO group_game_results_v1(room_id,student_id,mode,outcome,source_revision)
      SELECT s.room_id,s.student_id,s.mode,
        CASE WHEN s.winner_type IN('integer','real','true','false')AND s.winner=s.student_id THEN 'win'
          WHEN(s.winner_type IS NOT NULL AND s.winner_type<>'null')OR
            CASE json_type(s.player,'$.forfeited')
              WHEN 'true'THEN 1 WHEN 'integer'THEN json_extract(s.player,'$.forfeited')<>0
              WHEN 'real'THEN json_extract(s.player,'$.forfeited')<>0
              WHEN 'text'THEN length(json_extract(s.player,'$.forfeited'))>0
              WHEN 'array'THEN json_array_length(json_extract(s.player,'$.forfeited'))>0
              WHEN 'object'THEN EXISTS(SELECT 1 FROM json_each(json_extract(s.player,'$.forfeited'))LIMIT 1)
              ELSE 0 END THEN 'lose'ELSE 'draw'END,
        (SELECT capture_revision FROM group_game_result_work_v1 WHERE id=1)
      FROM(SELECT r.id room_id,r.mode,CASE WHEN p.type='object'THEN p.value ELSE '{}'END player,CAST(json_extract(CASE WHEN p.type='object'THEN p.value ELSE '{}'END,'$.studentId')AS INTEGER)student_id,
          json_extract(r.payload_json,'$.winnerId')winner,json_type(r.payload_json,'$.winnerId')winner_type,
          ROW_NUMBER()OVER(PARTITION BY r.id,CAST(json_extract(CASE WHEN p.type='object'THEN p.value ELSE '{}'END,'$.studentId')AS INTEGER)ORDER BY CAST(p.key AS INTEGER))ordinal
        FROM (SELECT NEW.id id,NEW.mode mode,NEW.status status,NEW.payload_json payload_json) r CROSS JOIN json_each(CASE WHEN r.status='finished'AND r.mode IN('capture_flag','animal_race')AND(SELECT capture_enabled FROM group_game_result_work_v1 WHERE id=1)=1 THEN r.payload_json ELSE '{}'END,'$.players')p
        WHERE json_type(CASE WHEN p.type='object'THEN p.value ELSE '{}'END,'$.studentId')IN('integer','real','true','false')
          AND json_extract(CASE WHEN p.type='object'THEN p.value ELSE '{}'END,'$.studentId')BETWEEN -9223372036854775808 AND 9223372036854775807
          AND json_extract(CASE WHEN p.type='object'THEN p.value ELSE '{}'END,'$.studentId')=CAST(json_extract(CASE WHEN p.type='object'THEN p.value ELSE '{}'END,'$.studentId')AS INTEGER) )s WHERE ordinal=1;
 UPDATE group_game_result_work_v1 SET conflict_room_id=NULL WHERE id=1 AND conflict_room_id IS NOT NULL;
END;
CREATE TRIGGER group_results_after_update_v1 AFTER UPDATE ON group_game_rooms WHEN (OLD.id IS NOT NEW.id OR OLD.rowid IS NOT NEW.rowid OR OLD.code IS NOT NEW.code OR OLD.mode IS NOT NEW.mode OR OLD.status IS NOT NEW.status OR OLD.payload_json IS NOT NEW.payload_json)AND (NEW.status='finished' OR OLD.status='finished' OR EXISTS(SELECT 1 FROM group_game_results_v1 WHERE room_id=NEW.id OR room_id=OLD.id)OR(SELECT conflict_room_id FROM group_game_result_work_v1 WHERE id=1)IS NOT NULL)BEGIN
 UPDATE group_game_result_work_v1 SET capture_revision=capture_revision+1 WHERE id=1;
 DELETE FROM group_game_results_v1 WHERE room_id=NEW.id OR room_id=OLD.id;
 DELETE FROM group_game_results_v1 WHERE room_id=(SELECT conflict_room_id FROM group_game_result_work_v1 WHERE id=1)AND NOT EXISTS(SELECT 1 FROM group_game_rooms r WHERE r.id=group_game_results_v1.room_id);
 INSERT INTO group_game_results_v1(room_id,student_id,mode,outcome,source_revision)
      SELECT s.room_id,s.student_id,s.mode,
        CASE WHEN s.winner_type IN('integer','real','true','false')AND s.winner=s.student_id THEN 'win'
          WHEN(s.winner_type IS NOT NULL AND s.winner_type<>'null')OR
            CASE json_type(s.player,'$.forfeited')
              WHEN 'true'THEN 1 WHEN 'integer'THEN json_extract(s.player,'$.forfeited')<>0
              WHEN 'real'THEN json_extract(s.player,'$.forfeited')<>0
              WHEN 'text'THEN length(json_extract(s.player,'$.forfeited'))>0
              WHEN 'array'THEN json_array_length(json_extract(s.player,'$.forfeited'))>0
              WHEN 'object'THEN EXISTS(SELECT 1 FROM json_each(json_extract(s.player,'$.forfeited'))LIMIT 1)
              ELSE 0 END THEN 'lose'ELSE 'draw'END,
        (SELECT capture_revision FROM group_game_result_work_v1 WHERE id=1)
      FROM(SELECT r.id room_id,r.mode,CASE WHEN p.type='object'THEN p.value ELSE '{}'END player,CAST(json_extract(CASE WHEN p.type='object'THEN p.value ELSE '{}'END,'$.studentId')AS INTEGER)student_id,
          json_extract(r.payload_json,'$.winnerId')winner,json_type(r.payload_json,'$.winnerId')winner_type,
          ROW_NUMBER()OVER(PARTITION BY r.id,CAST(json_extract(CASE WHEN p.type='object'THEN p.value ELSE '{}'END,'$.studentId')AS INTEGER)ORDER BY CAST(p.key AS INTEGER))ordinal
        FROM (SELECT NEW.id id,NEW.mode mode,NEW.status status,NEW.payload_json payload_json) r CROSS JOIN json_each(CASE WHEN r.status='finished'AND r.mode IN('capture_flag','animal_race')AND(SELECT capture_enabled FROM group_game_result_work_v1 WHERE id=1)=1 THEN r.payload_json ELSE '{}'END,'$.players')p
        WHERE json_type(CASE WHEN p.type='object'THEN p.value ELSE '{}'END,'$.studentId')IN('integer','real','true','false')
          AND json_extract(CASE WHEN p.type='object'THEN p.value ELSE '{}'END,'$.studentId')BETWEEN -9223372036854775808 AND 9223372036854775807
          AND json_extract(CASE WHEN p.type='object'THEN p.value ELSE '{}'END,'$.studentId')=CAST(json_extract(CASE WHEN p.type='object'THEN p.value ELSE '{}'END,'$.studentId')AS INTEGER) )s WHERE ordinal=1;
 UPDATE group_game_result_work_v1 SET conflict_room_id=NULL WHERE id=1 AND conflict_room_id IS NOT NULL;
END;
CREATE TRIGGER group_results_after_delete_v1 AFTER DELETE ON group_game_rooms BEGIN
 DELETE FROM group_game_results_v1 WHERE room_id=OLD.id;
 UPDATE group_game_result_work_v1 SET capture_revision=capture_revision+1 WHERE id=1;
END;
