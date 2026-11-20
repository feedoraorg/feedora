-- Listening no longer marks a story as heard: v0.4's digests pick unread
-- articles, and Listen stores nothing. Nothing ever wrote the column.
ALTER TABLE item_state DROP COLUMN audio_covered_at;
