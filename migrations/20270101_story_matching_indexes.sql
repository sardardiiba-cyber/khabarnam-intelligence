-- Indexes for idempotent cross-run story matching and queue lookup.
CREATE INDEX IF NOT EXISTS idx_story_sources_raw_item ON story_sources(raw_item_id);
CREATE INDEX IF NOT EXISTS idx_editorial_queue_cluster_status ON editorial_queue(cluster_id, status);
CREATE INDEX IF NOT EXISTS idx_story_clusters_status_updated ON story_clusters(status, updated_at);
