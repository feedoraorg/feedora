-- Saved searches (items/saved_searches.py): list views over the articles that
-- match a query as the search box reads it, of one source when source_id is
-- set. A deleted source leaves its saved searches over every source.
CREATE TABLE saved_searches (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    query TEXT NOT NULL,
    source_id INTEGER REFERENCES sources (id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
) STRICT;

CREATE INDEX saved_searches_user_id ON saved_searches (user_id);
CREATE INDEX saved_searches_source_id ON saved_searches (source_id)
    WHERE source_id IS NOT NULL;
