-- The `youtube` kind (sources/youtube.py): a channel's or playlist's official
-- feed, whose videos take their description as text. A CHECK constraint
-- changes only by rebuilding the table; the migrations run with foreign keys
-- off, so the rows that reference a source stay.

CREATE TABLE sources_new (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('rss', 'hn', 'youtube', 'pages', 'web')),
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

-- A YouTube feed added as RSS is read as YouTube from now on; its articles
-- keep the text they have. Its site icon, youtube.com's logo, makes way for
-- the kind's.
UPDATE sources
SET kind = 'youtube', icon = NULL, icon_type = NULL, icon_fetched_at = NULL
WHERE kind = 'rss'
    AND (
        url LIKE 'https://youtube.com/feeds/videos.xml?%'
        OR url LIKE 'https://www.youtube.com/feeds/videos.xml?%'
        OR url LIKE 'https://m.youtube.com/feeds/videos.xml?%'
        OR url LIKE 'http://youtube.com/feeds/videos.xml?%'
        OR url LIKE 'http://www.youtube.com/feeds/videos.xml?%'
        OR url LIKE 'http://m.youtube.com/feeds/videos.xml?%'
    );
