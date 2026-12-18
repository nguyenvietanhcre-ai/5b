CREATE TABLE IF NOT EXISTS ai_calls (
 attempt_id TEXT NOT NULL, operation TEXT NOT NULL, claim TEXT NOT NULL,
 digest TEXT NOT NULL, state TEXT NOT NULL, created_at TEXT NOT NULL,
 reservation REAL NOT NULL, result TEXT, PRIMARY KEY(attempt_id,operation));
CREATE INDEX IF NOT EXISTS ai_calls_created ON ai_calls(created_at);
