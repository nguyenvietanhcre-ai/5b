-- The SGK source is independently versioned, so a boss event may pin that
-- source without pretending it is an administrator-reviewed boss bank.
PRAGMA defer_foreign_keys = ON;
CREATE TABLE boss_events_replacement (
 id TEXT PRIMARY KEY, boss TEXT NOT NULL, day TEXT NOT NULL, slot TEXT NOT NULL,
 opens_at INTEGER NOT NULL, closes_at INTEGER NOT NULL, max_hp INTEGER NOT NULL,
 hp INTEGER NOT NULL, status TEXT NOT NULL, final_student INTEGER REFERENCES students(id),
 settled INTEGER NOT NULL DEFAULT 0, bank_revision TEXT NOT NULL,
 UNIQUE(day,slot), CHECK(hp>=0 AND hp<=max_hp)
);
INSERT INTO boss_events_replacement SELECT * FROM boss_events;
DROP TABLE boss_events;
ALTER TABLE boss_events_replacement RENAME TO boss_events;
CREATE INDEX boss_events_pending ON boss_events(status,closes_at,settled);
ALTER TABLE boss_members ADD COLUMN answer_seconds INTEGER NOT NULL DEFAULT 0;
