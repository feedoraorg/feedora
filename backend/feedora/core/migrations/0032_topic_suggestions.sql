-- Topics the AI suggested for the stories no topic covers (architecture
-- §11.8). A pending one waits for Add, Review or Dismiss; a dismissed one only
-- keeps its name, so it isn't suggested again. `examples_json` holds its
-- articles, [{"item_id", "positive"}]; `tagged` and `similar_to` are what the
-- embedding model found when it was suggested, NULL without the model.
CREATE TABLE topic_suggestions (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    keywords TEXT NOT NULL,
    examples_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'dismissed')),
    tagged INTEGER,
    similar_to INTEGER REFERENCES topics (id) ON DELETE SET NULL,
    automatic INTEGER NOT NULL CHECK (automatic IN (0, 1)),
    created_at TEXT NOT NULL
) STRICT;

CREATE INDEX topic_suggestions_user ON topic_suggestions (user_id, status, created_at);
CREATE INDEX topic_suggestions_similar_to ON topic_suggestions (similar_to);
