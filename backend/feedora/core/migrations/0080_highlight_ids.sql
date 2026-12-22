-- A highlight's id is never given to another one: a page that still shows a
-- removed highlight could otherwise change or remove the newer one that took
-- its id (architecture §14, Highlights). No table references this one.
CREATE TABLE new_highlights (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    quote TEXT NOT NULL,
    prefix TEXT NOT NULL,
    suffix TEXT NOT NULL,
    start INTEGER NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
) STRICT;

INSERT INTO new_highlights
SELECT id, user_id, item_id, quote, prefix, suffix, start, note, created_at, updated_at
FROM highlights;

DROP TABLE highlights;
ALTER TABLE new_highlights RENAME TO highlights;

CREATE INDEX highlights_item ON highlights (item_id);
CREATE INDEX highlights_user ON highlights (user_id, created_at, id);
