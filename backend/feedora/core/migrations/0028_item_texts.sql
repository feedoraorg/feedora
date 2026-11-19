-- The articles' texts move to a table of their own. In `items`, a row with its
-- texts spans a page or more, the columns added after the texts (hidden_at,
-- listed_at, cluster_id…) at its end: every count and list walked that far
-- for each article. Without them, many rows share a page.
CREATE TABLE item_texts (
    item_id INTEGER PRIMARY KEY REFERENCES items (id) ON DELETE CASCADE,
    -- The text the reader shows, from the page or the feed. First, as the
    -- one read most: reading it never walks past the feed's.
    content_md_z BLOB,
    -- The feed's content as given, before any extraction.
    feed_content_z BLOB
) STRICT;

INSERT INTO item_texts (item_id, content_md_z, feed_content_z)
SELECT id, content_md_z, feed_content_z FROM items
WHERE feed_content_z IS NOT NULL OR content_md_z IS NOT NULL;

ALTER TABLE items DROP COLUMN feed_content_z;
ALTER TABLE items DROP COLUMN content_md_z;
