-- One article date (architecture §6): a publisher's date filled in after an
-- article was stored, and older than its listed_at, now lowers it. Articles
-- dated that way before this change take it now, except in Saved pages,
-- which keep their save time.
UPDATE items SET listed_at = published_at
WHERE published_at IS NOT NULL
  AND published_at < listed_at
  AND NOT EXISTS (
    SELECT 1 FROM item_sources a JOIN sources s ON s.id = a.source_id
    WHERE a.item_id = items.id AND s.kind = 'pages'
  );
