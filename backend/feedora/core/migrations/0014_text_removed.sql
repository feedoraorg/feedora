-- When Keep article text removed the article's text (items/retention.py): its
-- text, feed copy, summaries and chats are gone, the row and its state stay, so
-- that its feed finds it known. Re-fetch article clears it.
ALTER TABLE items ADD COLUMN text_removed_at TEXT;
