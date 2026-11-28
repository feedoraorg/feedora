-- For each provider and model, its last reported cost over the same tokens
-- at its stored prices, so an estimate follows what a router such as
-- OpenRouter's balanced mode really bills (architecture §12, Estimate).

CREATE TABLE price_factors (
    provider_id INTEGER NOT NULL REFERENCES providers (id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    factor REAL NOT NULL CHECK (factor > 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (provider_id, model)
) STRICT;
