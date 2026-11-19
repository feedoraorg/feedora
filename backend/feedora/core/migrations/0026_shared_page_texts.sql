-- Articles read from their page whose text another article's page gave too are
-- extracted again (architecture §7.4): that text was a block of the site's other
-- headlines, and a long feed text now stands in for it. Only those with a feed
-- text, which can stand in, and with their text still kept: a removed text stays
-- removed. The text shown stays until the new one comes.
UPDATE items SET content_from = NULL, page_retry_at = NULL, page_tries = 0
WHERE hidden_at IS NULL AND content_from = 'page' AND text_removed_at IS NULL
AND feed_content_z IS NOT NULL AND text_hash IN (
    SELECT text_hash FROM items
    WHERE hidden_at IS NULL AND content_from = 'page' AND text_removed_at IS NULL
    AND text_hash IS NOT NULL
    GROUP BY text_hash HAVING count(*) > 1
);
