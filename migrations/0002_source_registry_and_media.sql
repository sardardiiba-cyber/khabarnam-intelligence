-- Apply after the original schema.sql on an existing D1 database.
CREATE TABLE IF NOT EXISTS sources (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, category TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'needs-verification', endpoint TEXT, adapter TEXT,
  enabled INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_sources_kind_category ON sources(kind, category);
ALTER TABLE raw_items ADD COLUMN original_publisher TEXT;
ALTER TABLE raw_items ADD COLUMN media_json TEXT;
