-- Article pictures (architecture §7.4): each article's picture address, from
-- its feed, its page or its text, and the picture the picture loop made of
-- it, a small WebP; a row without a picture is one that could not be had,
-- never asked again.

ALTER TABLE items ADD COLUMN picture_url TEXT;

CREATE TABLE item_pictures (
    item_id INTEGER PRIMARY KEY REFERENCES items (id) ON DELETE CASCADE,
    picture BLOB,
    fetched_at TEXT NOT NULL
) STRICT;
