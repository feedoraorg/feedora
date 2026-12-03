-- Digests and feeds of a category (architecture §12, §13): the digest scope
-- 'category', which names a category as 'topic' names a topic, and a list
-- feed's category, deleted with it. A CHECK constraint changes only by
-- rebuilding the table; the migrations run with foreign keys off, so the rows
-- that reference a digest stay.

CREATE TABLE digests_new (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    scope TEXT NOT NULL DEFAULT 'stream'
        CHECK (scope IN (
            'stream', 'today', 'picked', 'source', 'topic', 'saved', 'category'
        )),
    scope_id INTEGER
        CHECK ((scope_id IS NULL) = (scope IN ('stream', 'today', 'picked'))),
    scope_name TEXT NOT NULL DEFAULT '',
    lang TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT 'medium'
        CHECK (detail IN ('short', 'medium', 'long')),
    text TEXT NOT NULL,
    model TEXT NOT NULL,
    created_at TEXT NOT NULL,
    audio_status TEXT
        CHECK (audio_status IN ('making', 'ready', 'failed', 'cancelled')),
    audio_progress REAL,
    audio_error TEXT,
    script TEXT,
    voice TEXT,
    audio_file TEXT,
    audio_seconds REAL,
    audio_created_at TEXT,
    audio_job INTEGER
) STRICT;

INSERT INTO digests_new SELECT * FROM digests;

DROP TABLE digests;

ALTER TABLE digests_new RENAME TO digests;

CREATE INDEX digests_user ON digests (user_id, created_at);

ALTER TABLE list_feeds ADD COLUMN category_id INTEGER
    REFERENCES categories (id) ON DELETE CASCADE
    CHECK (category_id IS NULL
        OR (topic_id IS NULL AND saved_search_id IS NULL AND source_id IS NULL));

CREATE UNIQUE INDEX list_feeds_category ON list_feeds (category_id);

-- Starred's feed is still the one that names no list at all.
DROP INDEX list_feeds_starred;
CREATE UNIQUE INDEX list_feeds_starred ON list_feeds (user_id)
    WHERE topic_id IS NULL AND saved_search_id IS NULL AND source_id IS NULL
    AND category_id IS NULL;
