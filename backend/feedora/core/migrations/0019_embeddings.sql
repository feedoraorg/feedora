-- One vector per article (embeddings/vectors.py): the model's dimension in
-- little-endian float32. Derived from the article's title and text, so it can
-- always be computed again.
CREATE TABLE embeddings (
    item_id INTEGER PRIMARY KEY REFERENCES items (id) ON DELETE CASCADE,
    vec BLOB NOT NULL
) STRICT;
