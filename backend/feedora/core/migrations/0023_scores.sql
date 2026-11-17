-- Ranking (ranking/): each user's score of each article with a vector, and
-- each user's trained model. `first_score` is written once, when the article
-- is first ranked; a rescore changes only `score`. Cold-start scores have
-- `model_version` 0, and `ranking_models` holds a row only once a model is
-- trained.
CREATE TABLE item_scores (
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    score REAL NOT NULL,
    first_score REAL NOT NULL,
    model_version INTEGER NOT NULL,
    PRIMARY KEY (user_id, item_id)
) STRICT, WITHOUT ROWID;

CREATE INDEX item_scores_item_id ON item_scores (item_id);

CREATE TABLE ranking_models (
    user_id INTEGER PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    weights BLOB NOT NULL,
    meta_json TEXT NOT NULL,
    trained_at TEXT NOT NULL
) STRICT;
