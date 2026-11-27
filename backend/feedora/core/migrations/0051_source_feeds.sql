-- A source read from a page with rules can be published as a feed too
-- (architecture §13): it has no feed of its own. Deleted with the source.
ALTER TABLE list_feeds ADD COLUMN source_id INTEGER
    REFERENCES sources (id) ON DELETE CASCADE
    CHECK (source_id IS NULL OR (topic_id IS NULL AND saved_search_id IS NULL));

CREATE UNIQUE INDEX list_feeds_source ON list_feeds (source_id);

-- Starred's feed is the one that names no list at all.
DROP INDEX list_feeds_starred;
CREATE UNIQUE INDEX list_feeds_starred ON list_feeds (user_id)
    WHERE topic_id IS NULL AND saved_search_id IS NULL AND source_id IS NULL;
