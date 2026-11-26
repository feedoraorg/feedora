-- An article's audio or video file, such as a podcast episode's enclosure
-- (architecture §6, §7.2); NULL when its entry carries none.
ALTER TABLE items ADD COLUMN media_url TEXT;
ALTER TABLE items ADD COLUMN media_type TEXT;
ALTER TABLE items ADD COLUMN media_seconds INTEGER;
