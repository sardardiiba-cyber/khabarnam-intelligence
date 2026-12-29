-- Reduce recurring D1 scans and make messenger processing idempotent.
ALTER TABLE raw_items ADD COLUMN processed_at TEXT;
CREATE INDEX IF NOT EXISTS idx_raw_items_source_processed_fetched
ON raw_items(source_id, processed_at, fetched_at);
CREATE INDEX IF NOT EXISTS idx_story_sources_raw_item
ON story_sources(raw_item_id);
CREATE INDEX IF NOT EXISTS idx_published_feed_status_time
ON published_feed(status, published_at DESC);
CREATE INDEX IF NOT EXISTS idx_editorial_queue_status_created
ON editorial_queue(status, created_at);
