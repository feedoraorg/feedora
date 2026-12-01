-- A script model's written share: the running totals of the spoken words and
-- planned words of its scripts, so an audio digest's estimated length and
-- speech cost follow what it writes, at most its words and often fewer
-- (architecture §12, Estimate).

CREATE TABLE script_lengths (
    provider_id INTEGER NOT NULL REFERENCES providers (id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    written REAL NOT NULL CHECK (written > 0),
    planned REAL NOT NULL CHECK (planned > 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (provider_id, model)
) STRICT;
