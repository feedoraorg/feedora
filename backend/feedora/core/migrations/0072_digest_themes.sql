-- A digest's themes (architecture §12, Themes): its stories grouped by
-- subject, each theme in order with its name and the topic it is named after.
-- `digest_items.theme` is its story's theme number, NULL in Other stories and
-- in a digest without themes; `digests.deep` marks a deep dive.
CREATE TABLE digest_themes (
    digest_id INTEGER NOT NULL REFERENCES digests (id) ON DELETE CASCADE,
    number INTEGER NOT NULL,
    name TEXT NOT NULL,
    topic_id INTEGER REFERENCES topics (id) ON DELETE SET NULL,
    PRIMARY KEY (digest_id, number)
) STRICT, WITHOUT ROWID;

CREATE INDEX digest_themes_topic ON digest_themes (topic_id);

ALTER TABLE digest_items ADD COLUMN theme INTEGER;

ALTER TABLE digests ADD COLUMN deep INTEGER NOT NULL DEFAULT 0
    CHECK (deep IN (0, 1));
