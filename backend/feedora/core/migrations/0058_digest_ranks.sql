-- Each digest story's place in Top order, from 1, now that a digest shows its
-- stories by date (architecture §12). NULL in digests written before.
ALTER TABLE digest_items ADD COLUMN rank INTEGER CHECK (rank >= 1);
