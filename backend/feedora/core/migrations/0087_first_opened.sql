-- Whether the user had opened the article before its first score, which then says
-- nothing of how well the ranking foresaw it (architecture §10.4). Unknown for
-- the scores already there: counted as not opened.
ALTER TABLE item_scores ADD COLUMN first_opened INTEGER NOT NULL DEFAULT 0;
