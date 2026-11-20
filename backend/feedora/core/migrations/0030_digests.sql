-- Text digests (architecture §6, §12): a source's or, with no source, the
-- Stream's. A deleted source leaves its digests, with no source. The audio
-- columns stay empty until an audio digest is made from the text.
CREATE TABLE digests (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    source_id INTEGER REFERENCES sources (id) ON DELETE SET NULL,
    days INTEGER NOT NULL CHECK (days BETWEEN 1 AND 30),
    lang TEXT NOT NULL,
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
    audio_created_at TEXT
) STRICT;

CREATE INDEX digests_user ON digests (user_id, created_at);
CREATE INDEX digests_source ON digests (source_id);

-- The articles of the stories a digest covers, in its order.
CREATE TABLE digest_items (
    digest_id INTEGER NOT NULL REFERENCES digests (id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    PRIMARY KEY (digest_id, item_id)
) STRICT, WITHOUT ROWID;

CREATE INDEX digest_items_item ON digest_items (item_id);
