-- v0.7: for each provider and model, its billed input tokens over Feedora's
-- estimate on its last page analysis, which the size question scales by
-- (architecture §11.9, Proposals). The estimate stays safe for any tokenizer,
-- so most models are billed fewer.

CREATE TABLE discovery_ratios (
    provider_id INTEGER NOT NULL REFERENCES providers (id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    ratio REAL NOT NULL CHECK (ratio > 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (provider_id, model)
) STRICT;
