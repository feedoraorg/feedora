-- The source kinds as a table (architecture §7.7), which `sources.kind`
-- references in place of a CHECK constraint: a new kind's migration is one
-- INSERT, not a rebuild of `sources`. A kind turned off in a release keeps its
-- row. The migrations run with foreign keys off, so the rows that reference a
-- source stay.

CREATE TABLE source_kinds (
    name TEXT PRIMARY KEY
) STRICT;

INSERT INTO source_kinds (name)
VALUES ('rss'), ('hn'), ('youtube'), ('x'), ('facebook'), ('pages'), ('web');

CREATE TABLE sources_new (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL REFERENCES source_kinds (name),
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
    source_key TEXT,
    category_id INTEGER REFERENCES categories (id) ON DELETE SET NULL,
    in_stream INTEGER NOT NULL DEFAULT 1 CHECK (in_stream IN (0, 1))
) STRICT;

INSERT INTO sources_new SELECT * FROM sources;

DROP TABLE sources;

ALTER TABLE sources_new RENAME TO sources;

CREATE UNIQUE INDEX sources_one_pages ON sources (kind) WHERE kind = 'pages';

CREATE INDEX sources_key ON sources (kind, source_key);

CREATE INDEX sources_category_id ON sources (category_id)
    WHERE category_id IS NOT NULL;
