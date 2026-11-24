-- The `web` kind (sources/web.py): a page that lists articles and has no feed,
-- read at each fetch with the rules of its `source_rules` row. A CHECK
-- constraint changes only by rebuilding the table; the migrations run with
-- foreign keys off, so the rows that reference a source stay.

CREATE TABLE sources_new (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('rss', 'hn', 'pages', 'web')),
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
    as_browser INTEGER NOT NULL DEFAULT 0 CHECK (as_browser IN (0, 1))
) STRICT;

INSERT INTO sources_new SELECT * FROM sources;

DROP TABLE sources;

ALTER TABLE sources_new RENAME TO sources;

CREATE UNIQUE INDEX sources_one_pages ON sources (kind) WHERE kind = 'pages';

-- The rules of a `web` source (sources/rules.py), written once by the model
-- named here, from the prompt with this hash. `pattern` is the model's line on
-- what the rules select. `baseline_items` is how many articles the rules
-- found on the page when they were approved; `empty_fetches` counts the
-- fetches in a row that found none, and `broken_since` is set once they show
-- that the page changed.
CREATE TABLE source_rules (
    source_id INTEGER PRIMARY KEY REFERENCES sources (id) ON DELETE CASCADE,
    rules_json TEXT NOT NULL,
    pattern TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    baseline_items INTEGER NOT NULL,
    empty_fetches INTEGER NOT NULL DEFAULT 0,
    broken_since TEXT
) STRICT;
