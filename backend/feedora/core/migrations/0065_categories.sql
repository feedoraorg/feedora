-- Categories (sources/categories.py): an optional group a source belongs to,
-- at most one, read together in a list view of its own. A category exists while
-- a source has it: the app deletes one that none has left.
CREATE TABLE categories (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
) STRICT;

ALTER TABLE sources ADD COLUMN category_id INTEGER
    REFERENCES categories (id) ON DELETE SET NULL;

CREATE INDEX sources_category_id ON sources (category_id)
    WHERE category_id IS NOT NULL;
