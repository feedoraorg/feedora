-- The `pages` kind: the one Saved pages source, which is never fetched. A CHECK
-- constraint changes only by rebuilding the table; the migrations run with
-- foreign keys off, so the appearances that reference it stay.

CREATE TABLE sources_new (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('rss', 'hn', 'pages')),
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    custom_title TEXT,
    text_from TEXT NOT NULL DEFAULT 'page' CHECK (text_from IN ('page', 'feed')),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'paused', 'gone')),
    etag TEXT,
    last_modified TEXT,
    next_fetch_at TEXT,
    last_fetch_at TEXT,
    error_count INTEGER NOT NULL DEFAULT 0,
    error_since TEXT,
    last_error TEXT,
    icon BLOB,
    icon_type TEXT,
    icon_fetched_at TEXT,
    created_at TEXT NOT NULL
) STRICT;

INSERT INTO sources_new SELECT * FROM sources;

DROP TABLE sources;

ALTER TABLE sources_new RENAME TO sources;

CREATE UNIQUE INDEX sources_one_pages ON sources (kind) WHERE kind = 'pages';
