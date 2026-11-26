-- The published feeds of lists (architecture §13): a topic's, a saved search's,
-- or Starred's when both are NULL, each at the secret address of its token.
CREATE TABLE list_feeds (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    token TEXT NOT NULL UNIQUE,
    topic_id INTEGER REFERENCES topics (id) ON DELETE CASCADE,
    saved_search_id INTEGER REFERENCES saved_searches (id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    CHECK (topic_id IS NULL OR saved_search_id IS NULL)
) STRICT;

-- One feed per list; the cascades look their rows up in it too.
CREATE UNIQUE INDEX list_feeds_topic ON list_feeds (topic_id);
CREATE UNIQUE INDEX list_feeds_saved_search ON list_feeds (saved_search_id);
CREATE UNIQUE INDEX list_feeds_starred ON list_feeds (user_id)
    WHERE topic_id IS NULL AND saved_search_id IS NULL;
