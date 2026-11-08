-- The time Latest sorts by: the publisher's date, never later than the arrival,
-- so that the articles of all sources interleave. Set once, at insert.
ALTER TABLE items ADD COLUMN listed_at TEXT NOT NULL DEFAULT '';

UPDATE items SET listed_at = min(coalesce(published_at, first_seen_at), first_seen_at);

CREATE INDEX items_listed_at ON items (listed_at, id);
