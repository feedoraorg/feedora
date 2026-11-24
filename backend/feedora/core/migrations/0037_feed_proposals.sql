-- v0.6: what an analysis of a page proposed (architecture §11.9), kept until
-- the user adds a feed of it, dismisses it, or a day passes. `confirm` waits
-- for the user's yes to a long prompt. `source_id` is the `web` source being
-- analyzed again.

CREATE TABLE feed_proposals (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    source_id INTEGER REFERENCES sources (id) ON DELETE CASCADE,
    status TEXT NOT NULL
        CHECK (status IN ('running', 'confirm', 'ready', 'failed')),
    result_json TEXT,
    error_json TEXT,
    created_at TEXT NOT NULL
) STRICT;

CREATE INDEX feed_proposals_user ON feed_proposals (user_id);
