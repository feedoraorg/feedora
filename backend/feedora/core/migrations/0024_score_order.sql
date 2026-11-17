-- Top lists a user's scored articles best first (items/listing.py): this
-- index lets the scan follow the scores and stop after a page.
CREATE INDEX item_scores_rank ON item_scores (user_id, score, item_id);
