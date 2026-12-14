-- Trending (product §5, architecture §10.6): what several sources shown in
-- Stream cover much more than usual, worked out by the trends loop.
-- Instance-wide, as sources are; only the unread state is per user. A trend
-- whose `ended_at` is set left the list, and is deleted 7 days later.
CREATE TABLE trends (
    id INTEGER PRIMARY KEY,
    -- Its name's story; NULL once that article is deleted.
    lead_item_id INTEGER REFERENCES items (id) ON DELETE SET NULL,
    articles INTEGER NOT NULL,
    sources INTEGER NOT NULL,
    score REAL NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    ended_at TEXT
) STRICT;

-- A trend's articles in its last window.
CREATE TABLE trend_items (
    trend_id INTEGER NOT NULL REFERENCES trends (id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    PRIMARY KEY (trend_id, item_id)
) STRICT, WITHOUT ROWID;

-- The cascade from a deleted article.
CREATE INDEX trend_items_item ON trend_items (item_id);
CREATE INDEX trends_lead ON trends (lead_item_id);
