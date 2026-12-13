-- A user's highlights of an article's text (product §5, architecture §14).
-- The browser anchors one to the rendered text: `quote` is its exact text,
-- `prefix` and `suffix` up to 32 characters around it and `start` its offset,
-- in UTF-16 code units, when it was made. The server never reads the text.
CREATE TABLE highlights (
    id INTEGER PRIMARY KEY,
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

-- An article's, for the reader, the merge and the cascade.
CREATE INDEX highlights_item ON highlights (item_id);
-- The Highlights view, newest first.
CREATE INDEX highlights_user ON highlights (user_id, created_at, id);
