-- A source whose site refuses Feedora's own User-Agent and answers a browser's:
-- its feed, and its articles' pages on the same site, are asked as a browser
-- (core/http.py). Set at Add or by the fetch that finds it out.
ALTER TABLE sources ADD COLUMN as_browser INTEGER NOT NULL DEFAULT 0
    CHECK (as_browser IN (0, 1));
