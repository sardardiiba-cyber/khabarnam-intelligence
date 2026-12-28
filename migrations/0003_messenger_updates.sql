-- Apply after schema.sql and migration 0002.
CREATE TABLE IF NOT EXISTS messenger_updates (
  update_id INTEGER PRIMARY KEY,
  platform TEXT NOT NULL,
  channel_id TEXT NOT NULL,
  channel_title TEXT,
  message_id TEXT NOT NULL,
  message_date TEXT,
  text TEXT,
  media_json TEXT NOT NULL DEFAULT '[]',
  raw_payload TEXT NOT NULL,
  received_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_messenger_message
ON messenger_updates(platform, channel_id, message_id);
CREATE INDEX IF NOT EXISTS idx_messenger_received
ON messenger_updates(received_at DESC);
