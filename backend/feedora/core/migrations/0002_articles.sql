-- Sources, articles, their appearances, per-user state and the search index.
-- Times are UTC ISO 8601 text; texts are zlib-compressed Markdown.

CREATE TABLE sources (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('rss', 'hn')),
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

-- One row per article, whatever the number of sources it appears in. url_key is
-- the normalized URL that identifies it (items/urls.py).
CREATE TABLE items (
    id INTEGER PRIMARY KEY,
    url TEXT NOT NULL,
    url_key TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    author TEXT,
    published_at TEXT,
    first_seen_at TEXT NOT NULL,
    -- The feed's content as given, before any extraction.
    feed_content_z BLOB,
    content_md_z BLOB,
    -- NULL: not extracted yet; fallback: the page failed and the feed text is used.
    content_from TEXT
        CHECK (content_from IN ('page', 'feed', 'fallback', 'none', 'pdf')),
    content_len INTEGER,
    text_hash TEXT,
    lang TEXT
) STRICT;

CREATE INDEX items_first_seen_at ON items (first_seen_at);

-- An appearance of an item in a source, found again by the entry's guid.
CREATE TABLE item_sources (
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    source_id INTEGER NOT NULL REFERENCES sources (id) ON DELETE CASCADE,
    guid TEXT NOT NULL,
    comments_url TEXT,
    first_seen_at TEXT NOT NULL,
    PRIMARY KEY (source_id, guid)
) STRICT, WITHOUT ROWID;

CREATE INDEX item_sources_item_id ON item_sources (item_id);

-- A user's state for an item; no row means unread, unstarred, no feedback.
CREATE TABLE item_state (
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    read_at TEXT,
    read_via TEXT CHECK (read_via IN ('open', 'manual', 'cluster', 'bulk')),
    starred_at TEXT,
    feedback INTEGER CHECK (feedback IN (-1, 1)),
    feedback_at TEXT,
    read_seconds INTEGER,
    read_seconds_at TEXT,
    ai_action_at TEXT,
    audio_covered_at TEXT,
    PRIMARY KEY (user_id, item_id)
) STRICT, WITHOUT ROWID;

CREATE INDEX item_state_item_id ON item_state (item_id);

-- Contentless: the rowid is items.id and the app writes the title and plain
-- text. Rows are deleted by the app with their item, as no cascade reaches here.
CREATE VIRTUAL TABLE items_fts USING fts5 (
    title,
    content,
    content = '',
    contentless_delete = 1,
    tokenize = 'unicode61 remove_diacritics 2'
);
