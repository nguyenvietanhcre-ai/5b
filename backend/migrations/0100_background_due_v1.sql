-- F04: derived scheduler state only; business tables and existing guards stay intact.
CREATE TABLE background_due_v1 (
 job TEXT PRIMARY KEY CHECK(job IN('boss','ai','trial','mail','journey','metadata')),
 next_due_ms INTEGER CHECK(next_due_ms IS NULL OR next_due_ms>=0),
 revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0),
 state TEXT NOT NULL DEFAULT 'idle' CHECK(state IN('idle','pending','running')),
 failures INTEGER NOT NULL DEFAULT 0 CHECK(failures>=0),
 updated_ms INTEGER NOT NULL DEFAULT 0,
 recovery_version INTEGER NOT NULL DEFAULT 0 CHECK(recovery_version IN(0,1))
);
INSERT INTO background_due_v1(job)VALUES('boss'),('ai'),('trial'),('mail'),('journey'),('metadata');

CREATE TRIGGER background_due_boss_events_insert_v1 AFTER INSERT ON boss_events WHEN NEW.settled=0 BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>max(0,min(NEW.closes_at*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000)) THEN max(0,min(NEW.closes_at*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000)) ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='boss' AND(next_due_ms IS NULL OR next_due_ms>max(0,min(NEW.closes_at*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000)) OR state='running');
END;

CREATE TRIGGER background_due_boss_events_update_v1 AFTER UPDATE ON boss_events WHEN (NEW.settled=0)AND(OLD.status IS NOT NEW.status OR OLD.settled IS NOT NEW.settled OR OLD.closes_at IS NOT NEW.closes_at) BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>CASE WHEN NEW.status='defeated' THEN CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000 ELSE max(0,min(NEW.closes_at*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000))END THEN CASE WHEN NEW.status='defeated' THEN CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000 ELSE max(0,min(NEW.closes_at*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000))END ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='boss' AND(next_due_ms IS NULL OR next_due_ms>CASE WHEN NEW.status='defeated' THEN CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000 ELSE max(0,min(NEW.closes_at*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000))END OR state='running');
END;

CREATE TRIGGER background_due_boss_members_insert_v1 AFTER INSERT ON boss_members WHEN 1 BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>coalesce((SELECT max(0,min(closes_at*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000))FROM boss_events WHERE id=NEW.event_id),CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000) THEN coalesce((SELECT max(0,min(closes_at*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000))FROM boss_events WHERE id=NEW.event_id),CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000) ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='boss' AND(next_due_ms IS NULL OR next_due_ms>coalesce((SELECT max(0,min(closes_at*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000))FROM boss_events WHERE id=NEW.event_id),CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000) OR state='running');
END;

CREATE TRIGGER background_due_boss_members_update_v1 AFTER UPDATE ON boss_members WHEN (1)AND(1) BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>coalesce((SELECT max(0,min(closes_at*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000))FROM boss_events WHERE id=NEW.event_id),CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000) THEN coalesce((SELECT max(0,min(closes_at*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000))FROM boss_events WHERE id=NEW.event_id),CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000) ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='boss' AND(next_due_ms IS NULL OR next_due_ms>coalesce((SELECT max(0,min(closes_at*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000))FROM boss_events WHERE id=NEW.event_id),CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000) OR state='running');
END;

CREATE TRIGGER background_due_practice_ai_jobs_insert_v1 AFTER INSERT ON practice_ai_jobs WHEN NEW.state IN('queued','running') BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000 THEN CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000 ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='ai' AND(next_due_ms IS NULL OR next_due_ms>CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000 OR state='running');
END;

CREATE TRIGGER background_due_practice_ai_jobs_update_v1 AFTER UPDATE ON practice_ai_jobs WHEN (NEW.state IN('queued','running'))AND(OLD.state IS NOT NEW.state OR OLD.updated_at IS NOT NEW.updated_at OR OLD.generation IS NOT NEW.generation) BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000 THEN CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000 ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='ai' AND(next_due_ms IS NULL OR next_due_ms>CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000 OR state='running');
END;

CREATE TRIGGER background_due_mail_outbox_insert_v1 AFTER INSERT ON mail_outbox WHEN NEW.kind='reset' AND NEW.state='queued' BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>max(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000,coalesce(CAST(strftime('%s',NEW.next_at)AS INTEGER)*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000)) THEN max(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000,coalesce(CAST(strftime('%s',NEW.next_at)AS INTEGER)*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000)) ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='mail' AND(next_due_ms IS NULL OR next_due_ms>max(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000,coalesce(CAST(strftime('%s',NEW.next_at)AS INTEGER)*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000)) OR state='running');
END;

CREATE TRIGGER background_due_mail_outbox_update_v1 AFTER UPDATE ON mail_outbox WHEN (NEW.kind='reset' AND NEW.state='queued')AND(OLD.state IS NOT NEW.state OR OLD.next_at IS NOT NEW.next_at OR OLD.expires_at IS NOT NEW.expires_at) BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>max(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000,coalesce(CAST(strftime('%s',NEW.next_at)AS INTEGER)*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000)) THEN max(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000,coalesce(CAST(strftime('%s',NEW.next_at)AS INTEGER)*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000)) ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='mail' AND(next_due_ms IS NULL OR next_due_ms>max(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000,coalesce(CAST(strftime('%s',NEW.next_at)AS INTEGER)*1000,CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+1000)) OR state='running');
END;

CREATE TRIGGER background_due_student_journey_dirty_insert_v1 AFTER INSERT ON student_journey_dirty WHEN 1 BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000 THEN CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000 ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='journey' AND(next_due_ms IS NULL OR next_due_ms>CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000 OR state='running');
END;

CREATE TRIGGER background_due_student_journey_dirty_update_v1 AFTER UPDATE ON student_journey_dirty WHEN (1)AND(OLD.student_id IS NOT NEW.student_id OR OLD.provider IS NOT NEW.provider OR OLD.attempt_id IS NOT NEW.attempt_id) BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000 THEN CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000 ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='journey' AND(next_due_ms IS NULL OR next_due_ms>CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000 OR state='running');
END;

CREATE TRIGGER background_due_practice_inventory_revision_v1_insert_v1 AFTER INSERT ON practice_inventory_revision_v1 WHEN 1 BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000 THEN CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000 ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='metadata' AND(next_due_ms IS NULL OR next_due_ms>CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000 OR state='running');
END;

CREATE TRIGGER background_due_practice_inventory_revision_v1_update_v1 AFTER UPDATE ON practice_inventory_revision_v1 WHEN (1)AND(OLD.identity IS NOT NEW.identity OR OLD.generation IS NOT NEW.generation) BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000 THEN CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000 ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='metadata' AND(next_due_ms IS NULL OR next_due_ms>CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+10000 OR state='running');
END;

CREATE TRIGGER background_due_trial_events_insert_v1 AFTER INSERT ON trial_events WHEN 1 BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.occurred_at+604800000)) THEN max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.occurred_at+604800000)) ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='trial' AND(next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.occurred_at+604800000)) OR state='running');
END;

CREATE TRIGGER background_due_trial_events_update_v1 AFTER UPDATE ON trial_events WHEN (1)AND(1) BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.occurred_at+604800000)) THEN max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.occurred_at+604800000)) ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='trial' AND(next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.occurred_at+604800000)) OR state='running');
END;

CREATE TRIGGER background_due_trial_keep_packages_insert_v1 AFTER INSERT ON trial_keep_packages WHEN 1 BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+0)) THEN max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+0)) ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='trial' AND(next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+0)) OR state='running');
END;

CREATE TRIGGER background_due_trial_keep_packages_update_v1 AFTER UPDATE ON trial_keep_packages WHEN (1)AND(1) BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+0)) THEN max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+0)) ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='trial' AND(next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+0)) OR state='running');
END;

CREATE TRIGGER background_due_trial_sessions_insert_v1 AFTER INSERT ON trial_sessions WHEN 1 BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.absolute_expires_at,NEW.last_activity_at+1800000,CASE WHEN NEW.revoked_at IS NOT NULL THEN CAST((julianday('now')-2440587.5)*86400000 AS INTEGER) ELSE NEW.absolute_expires_at END)) THEN max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.absolute_expires_at,NEW.last_activity_at+1800000,CASE WHEN NEW.revoked_at IS NOT NULL THEN CAST((julianday('now')-2440587.5)*86400000 AS INTEGER) ELSE NEW.absolute_expires_at END)) ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='trial' AND(next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.absolute_expires_at,NEW.last_activity_at+1800000,CASE WHEN NEW.revoked_at IS NOT NULL THEN CAST((julianday('now')-2440587.5)*86400000 AS INTEGER) ELSE NEW.absolute_expires_at END)) OR state='running');
END;

CREATE TRIGGER background_due_trial_sessions_update_v1 AFTER UPDATE ON trial_sessions WHEN (1)AND(1) BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.absolute_expires_at,NEW.last_activity_at+1800000,CASE WHEN NEW.revoked_at IS NOT NULL THEN CAST((julianday('now')-2440587.5)*86400000 AS INTEGER) ELSE NEW.absolute_expires_at END)) THEN max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.absolute_expires_at,NEW.last_activity_at+1800000,CASE WHEN NEW.revoked_at IS NOT NULL THEN CAST((julianday('now')-2440587.5)*86400000 AS INTEGER) ELSE NEW.absolute_expires_at END)) ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='trial' AND(next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.absolute_expires_at,NEW.last_activity_at+1800000,CASE WHEN NEW.revoked_at IS NOT NULL THEN CAST((julianday('now')-2440587.5)*86400000 AS INTEGER) ELSE NEW.absolute_expires_at END)) OR state='running');
END;

CREATE TRIGGER background_due_trial_counters_insert_v1 AFTER INSERT ON trial_counters WHEN 1 BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+0)) THEN max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+0)) ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='trial' AND(next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+0)) OR state='running');
END;

CREATE TRIGGER background_due_trial_counters_update_v1 AFTER UPDATE ON trial_counters WHEN (1)AND(1) BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+0)) THEN max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+0)) ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='trial' AND(next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+0)) OR state='running');
END;

CREATE TRIGGER background_due_trial_browsers_insert_v1 AFTER INSERT ON trial_browsers WHEN 1 BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+1)) THEN max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+1)) ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='trial' AND(next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+1)) OR state='running');
END;

CREATE TRIGGER background_due_trial_browsers_update_v1 AFTER UPDATE ON trial_browsers WHEN (1)AND(1) BEGIN
 UPDATE background_due_v1 SET next_due_ms=CASE WHEN next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+1)) THEN max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+1)) ELSE next_due_ms END,
  revision=revision+1,state=CASE WHEN state='idle' THEN 'pending' ELSE state END,updated_ms=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)
 WHERE job='trial' AND(next_due_ms IS NULL OR next_due_ms>max(0,min(CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)+300000,NEW.expires_at+1)) OR state='running');
END;
