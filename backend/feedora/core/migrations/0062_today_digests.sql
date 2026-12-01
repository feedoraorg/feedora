-- Digests of the Today view (architecture §12): the scope 'today', which, like
-- the Stream's and Picked, names no source, topic or saved search. A CHECK
-- constraint changes only by rebuilding the table; the migrations run with
-- foreign keys off, so the rows that reference a digest stay.

CREATE TABLE digests_new (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    scope TEXT NOT NULL DEFAULT 'stream'
        CHECK (scope IN ('stream', 'today', 'picked', 'source', 'topic', 'saved')),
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
