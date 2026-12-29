PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS sources (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,
  category TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'needs-verification',
  endpoint TEXT,
  adapter TEXT,
  enabled INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_sources_kind_category ON sources(kind, category);

CREATE TABLE IF NOT EXISTS source_state (
  source_id TEXT PRIMARY KEY,
  last_checked_at TEXT,
  last_success_at TEXT,
  etag TEXT,
  last_modified TEXT,
  consecutive_failures INTEGER NOT NULL DEFAULT 0,
  disabled_until TEXT,
  FOREIGN KEY(source_id) REFERENCES sources(id)
);

CREATE TABLE IF NOT EXISTS raw_items (
  id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL,
  source_name TEXT NOT NULL,
  canonical_url TEXT NOT NULL,
  title TEXT NOT NULL,
  content TEXT,
  published_at TEXT,
  fetched_at TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  raw_payload TEXT,
  processed_at TEXT,
  original_publisher TEXT,
  discovery_source_id TEXT,
  UNIQUE(source_id, canonical_url),
  FOREIGN KEY(source_id) REFERENCES sources(id),
  FOREIGN KEY(discovery_source_id) REFERENCES sources(id)
);

CREATE INDEX IF NOT EXISTS idx_raw_items_fetched_at ON raw_items(fetched_at);
CREATE INDEX IF NOT EXISTS idx_raw_items_published_at ON raw_items(published_at);
CREATE INDEX IF NOT EXISTS idx_raw_items_content_hash ON raw_items(content_hash);
CREATE INDEX IF NOT EXISTS idx_raw_items_source_processed_fetched ON raw_items(source_id, processed_at, fetched_at);

CREATE TABLE IF NOT EXISTS story_clusters (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending'
);

CREATE TABLE IF NOT EXISTS story_sources (
  cluster_id TEXT NOT NULL,
  raw_item_id TEXT NOT NULL,
  PRIMARY KEY(cluster_id, raw_item_id),
  FOREIGN KEY(cluster_id) REFERENCES story_clusters(id),
  FOREIGN KEY(raw_item_id) REFERENCES raw_items(id)
);
CREATE INDEX IF NOT EXISTS idx_story_sources_raw_item ON story_sources(raw_item_id);

CREATE TABLE IF NOT EXISTS editorial_queue (
  id TEXT PRIMARY KEY,
  cluster_id TEXT,
  status TEXT NOT NULL DEFAULT 'pending',
  confidence REAL,
  notes TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(cluster_id) REFERENCES story_clusters(id)
);

CREATE TABLE IF NOT EXISTS published_feed (
  id TEXT PRIMARY KEY,
  cluster_id TEXT,
  title TEXT NOT NULL,
  summary TEXT,
  body TEXT,
  source_names TEXT NOT NULL,
  published_at TEXT NOT NULL,
  first_seen_at TEXT NOT NULL,
  importance REAL,
  revision INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'published',
  FOREIGN KEY(cluster_id) REFERENCES story_clusters(id)
);

CREATE INDEX IF NOT EXISTS idx_published_feed_time ON published_feed(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_published_feed_status_time ON published_feed(status, published_at DESC);
CREATE INDEX IF NOT EXISTS idx_editorial_queue_status_created ON editorial_queue(status, created_at);

CREATE TABLE IF NOT EXISTS pipeline_runs (
  id TEXT PRIMARY KEY,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  status TEXT NOT NULL,
  fetched_count INTEGER NOT NULL DEFAULT 0,
  inserted_count INTEGER NOT NULL DEFAULT 0,
  error_count INTEGER NOT NULL DEFAULT 0,
  details TEXT
);
