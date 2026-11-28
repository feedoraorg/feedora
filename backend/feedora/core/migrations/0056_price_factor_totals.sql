-- A model's price factor becomes the ratio of running totals, so one cheap or
-- dear batch of calls doesn't swing it (architecture §12, Estimate). The last
-- ratios kept so far are dropped: they are learned again.

DROP TABLE price_factors;

CREATE TABLE price_factors (
    provider_id INTEGER NOT NULL REFERENCES providers (id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    reported_cost REAL NOT NULL CHECK (reported_cost > 0),
    listed_cost REAL NOT NULL CHECK (listed_cost > 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (provider_id, model)
) STRICT;
