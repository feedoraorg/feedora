-- A digest's scope (architecture §12): the Stream, a source, a topic, a saved
-- search or the picked articles, with no date range. It keeps the scope's name
-- as it was written, so a source, topic or saved search renamed or deleted
-- later leaves its digests named as they were. Digests of a source deleted
-- before this migration had lost it and are the Stream's. A CHECK constraint
-- changes only by rebuilding the table; the migrations run with foreign keys
-- off, so the rows that reference a digest stay.

CREATE TABLE digests_new (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    scope TEXT NOT NULL DEFAULT 'stream'
        CHECK (scope IN ('stream', 'picked', 'source', 'topic', 'saved')),
    scope_id INTEGER CHECK ((scope_id IS NULL) = (scope IN ('stream', 'picked'))),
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

INSERT INTO digests_new
SELECT d.id, d.user_id,
    CASE WHEN s.id IS NULL THEN 'stream' ELSE 'source' END, s.id,
    coalesce(s.custom_title, s.title, ''),
    d.lang, d.detail, d.text, d.model, d.created_at, d.audio_status,
    d.audio_progress, d.audio_error, d.script, d.voice, d.audio_file,
    d.audio_seconds, d.audio_created_at, d.audio_job
FROM digests d LEFT JOIN sources s ON s.id = d.source_id;

DROP TABLE digests;

ALTER TABLE digests_new RENAME TO digests;

CREATE INDEX digests_user ON digests (user_id, created_at);
