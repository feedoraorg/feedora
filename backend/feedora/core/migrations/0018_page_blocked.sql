-- Why the page last read gave no text, or only a part, told from its structure
-- (items/access.py): a subscriber article, a bot check or a region block.
ALTER TABLE items ADD COLUMN page_blocked TEXT
    CHECK (page_blocked IN ('paywall', 'challenge', 'region'));
