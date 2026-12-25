-- A source whose site's page comes empty, its scripts loading what it shows
-- (architecture §7.2, X): it is read through the signed-in browser, by the
-- browser's loop, until the page holds its data again.
ALTER TABLE sources ADD COLUMN needs_browser INTEGER NOT NULL DEFAULT 0
    CHECK (needs_browser IN (0, 1));
