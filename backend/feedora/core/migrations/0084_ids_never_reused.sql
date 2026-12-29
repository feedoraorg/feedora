-- An id a request names is never given to another row, so a page that still shows
-- a deleted source or article can't change the one that came after it
-- (architecture §6). `highlights` has been so from the start.
--
-- AUTOINCREMENT changes nothing in the rows stored, only how the next id is
-- chosen, so the definitions are edited in place, as SQLite's documentation
-- allows for such a change (https://sqlite.org/lang_altertable.html#otheralter):
-- a rebuild would copy every article, index and trigger.

-- The highest id so far of each table, kept from now on.
INSERT INTO sqlite_sequence (name, seq)
SELECT name, seq FROM (
    SELECT 'sources' AS name, max(id) AS seq FROM sources
    UNION ALL SELECT 'items', max(id) FROM items
    UNION ALL SELECT 'digests', max(id) FROM digests
    UNION ALL SELECT 'topics', max(id) FROM topics
    UNION ALL SELECT 'topic_suggestions', max(id) FROM topic_suggestions
    UNION ALL SELECT 'saved_searches', max(id) FROM saved_searches
    UNION ALL SELECT 'list_feeds', max(id) FROM list_feeds
    UNION ALL SELECT 'categories', max(id) FROM categories
    UNION ALL SELECT 'filter_rules', max(id) FROM filter_rules
    UNION ALL SELECT 'feed_proposals', max(id) FROM feed_proposals
    UNION ALL SELECT 'providers', max(id) FROM providers
    UNION ALL SELECT 'trends', max(id) FROM trends
) WHERE seq IS NOT NULL;

PRAGMA writable_schema = ON;

UPDATE sqlite_schema
SET sql = replace(
    sql, 'id INTEGER PRIMARY KEY,', 'id INTEGER PRIMARY KEY AUTOINCREMENT,'
)
WHERE type = 'table' AND name IN (
    'sources', 'items', 'digests', 'topics', 'topic_suggestions',
    'saved_searches', 'list_feeds', 'categories', 'filter_rules',
    'feed_proposals', 'providers', 'trends'
);

-- Off again, and the definitions read again.
PRAGMA writable_schema = RESET;
