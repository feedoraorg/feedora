-- The `facebook` kind (sources/facebook.py): a Facebook Page, read signed out
-- through its Page Plugin. A CHECK constraint changes only by rebuilding the
-- table; the migrations run with foreign keys off, so the rows that reference a
-- source stay.

CREATE TABLE sources_new (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL
        CHECK (kind IN ('rss', 'hn', 'youtube', 'x', 'facebook', 'pages', 'web')),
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
    created_at TEXT NOT NULL,
    as_browser INTEGER NOT NULL DEFAULT 0 CHECK (as_browser IN (0, 1)),
    source_key TEXT
) STRICT;

INSERT INTO sources_new SELECT * FROM sources;

DROP TABLE sources;

ALTER TABLE sources_new RENAME TO sources;

CREATE UNIQUE INDEX sources_one_pages ON sources (kind) WHERE kind = 'pages';

CREATE INDEX sources_key ON sources (kind, source_key);
