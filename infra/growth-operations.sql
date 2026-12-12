CREATE TABLE IF NOT EXISTS operations (
 id TEXT PRIMARY KEY, created TEXT NOT NULL, revision TEXT NOT NULL, command TEXT NOT NULL,
 site TEXT NOT NULL, target TEXT NOT NULL, decision TEXT NOT NULL, state TEXT NOT NULL,
 run_id INTEGER, recorded INTEGER NOT NULL DEFAULT 0, conclusion TEXT, resource TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS operations_recent ON operations(created DESC);
CREATE UNIQUE INDEX IF NOT EXISTS operations_active ON operations(resource)
 WHERE state IN ('requested','queued','running','unknown');
