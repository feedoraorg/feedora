-- For each provider, model and task, the output tokens its last answer took
-- for each word the app planned, a reasoning model's thinking included, so
-- an estimate counts the answer too (architecture §12, Estimate).

CREATE TABLE output_ratios (
    provider_id INTEGER NOT NULL REFERENCES providers (id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    task TEXT NOT NULL,
    ratio REAL NOT NULL CHECK (ratio > 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (provider_id, model, task)
) STRICT;
