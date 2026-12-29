-- Indexes used by the published feed and background processors.
CREATE INDEX IF NOT EXISTS idx_story_sources_raw_item ON story_sources(raw_item_id);
CREATE INDEX IF NOT EXISTS idx_published_feed_status_time ON published_feed(status, published_at DESC);
CREATE INDEX IF NOT EXISTS idx_editorial_queue_status_created ON editorial_queue(status, created_at);
CREATE INDEX IF NOT EXISTS idx_excluded_items_created ON excluded_items(created_at);
