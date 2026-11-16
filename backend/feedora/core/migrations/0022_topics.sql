-- Topics (topics/): the user's own, each with a prototype vector computed from
-- its definition and positive examples. A NULL prototype is a topic to (re)tag:
-- the retag loop computes it and tags the archive. Derived data, so
-- `feedora reset-embeddings` sets every prototype back to NULL.
CREATE TABLE topics (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    keywords TEXT NOT NULL,
    threshold REAL NOT NULL,
    prototype BLOB
) STRICT;

CREATE INDEX topics_user_id ON topics (user_id);

-- Articles the user said belong to a topic (positive = 1) or not (0).
CREATE TABLE topic_examples (
    topic_id INTEGER NOT NULL REFERENCES topics (id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    positive INTEGER NOT NULL CHECK (positive IN (0, 1)),
    PRIMARY KEY (topic_id, item_id)
) STRICT, WITHOUT ROWID;

CREATE INDEX topic_examples_item_id ON topic_examples (item_id);

-- An article's topics: tagged by the model (confidence = cosine) or added by
-- the user, which the model never overwrites.
CREATE TABLE item_topics (
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    topic_id INTEGER NOT NULL REFERENCES topics (id) ON DELETE CASCADE,
    confidence REAL,
    source TEXT NOT NULL CHECK (source IN ('model', 'user')),
    PRIMARY KEY (item_id, topic_id)
) STRICT, WITHOUT ROWID;

CREATE INDEX item_topics_topic_id ON item_topics (topic_id);
