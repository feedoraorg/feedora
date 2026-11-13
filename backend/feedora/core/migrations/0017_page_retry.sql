-- Another try for a page that could not be had for a reason that may not last,
-- such as a rate limit (items/extraction.py): when it is due, and the tries
-- made. The feed text shows meanwhile.
ALTER TABLE items ADD COLUMN page_retry_at TEXT;
ALTER TABLE items ADD COLUMN page_tries INTEGER NOT NULL DEFAULT 0;

CREATE INDEX items_page_retry_at ON items (page_retry_at)
    WHERE page_retry_at IS NOT NULL;
