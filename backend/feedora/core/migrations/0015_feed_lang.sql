-- The language the feed declares for an item, kept apart from `lang`, the
-- language of the text shown: a page's text takes its page's language, and the
-- feed's text, after a page that was no article or "Use feed text", takes this
-- one back (items/extraction.py `write_text`). Items whose text came from their
-- page have lost the feed's; the others still have it in `lang`.
ALTER TABLE items ADD COLUMN feed_lang TEXT;

UPDATE items SET feed_lang = lang WHERE content_from IS NULL OR content_from != 'page';
