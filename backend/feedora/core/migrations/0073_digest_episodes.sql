-- An audio digest's episodes (architecture §12, Audio digest): each with its
-- own script, file and job. A digest without themes has one, `whole`; a
-- themed digest an `overview`, a `theme` per theme and `other`. An existing
-- digest's audio becomes its whole episode 1, its file kept under its name,
-- and the digests' own audio columns go: a table is rebuilt to drop columns
-- with constraints, with foreign keys off, as the migrations run.
CREATE TABLE digest_episodes (
    digest_id INTEGER NOT NULL REFERENCES digests (id) ON DELETE CASCADE,
    number INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('whole', 'overview', 'theme', 'other')),
    theme INTEGER,
    status TEXT
        CHECK (status IN ('queued', 'making', 'ready', 'failed', 'cancelled')),
    progress REAL,
    error TEXT,
    job INTEGER,
    script TEXT,
    voice TEXT,
    audio_file TEXT,
    seconds REAL,
    created_at TEXT,
    PRIMARY KEY (digest_id, number)
) STRICT, WITHOUT ROWID;

CREATE INDEX digest_episodes_status ON digest_episodes (status);

INSERT INTO digest_episodes (
    digest_id, number, kind, status, progress, error, job, script, voice,
    audio_file, seconds, created_at
)
SELECT id, 1, 'whole', audio_status, audio_progress, audio_error, audio_job,
    script, voice, audio_file, audio_seconds, audio_created_at
FROM digests;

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
    deep INTEGER NOT NULL DEFAULT 0 CHECK (deep IN (0, 1))
) STRICT;

INSERT INTO digests_new
SELECT id, user_id, scope, scope_id, scope_name, lang, detail, text, model,
    created_at, deep
FROM digests;

DROP TABLE digests;

ALTER TABLE digests_new RENAME TO digests;

CREATE INDEX digests_user ON digests (user_id, created_at);
