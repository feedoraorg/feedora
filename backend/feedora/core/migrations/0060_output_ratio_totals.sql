-- A model's output ratio becomes that of running totals of output tokens and
-- planned words, so a small digest, whose thinking weighs more per word,
-- doesn't swing the next large one's estimate (architecture §12, Estimate).
-- A ratio kept so far counts as one answer of 1,000 words.

CREATE TABLE output_totals (
    provider_id INTEGER NOT NULL REFERENCES providers (id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    task TEXT NOT NULL,
    tokens REAL NOT NULL CHECK (tokens > 0),
    words REAL NOT NULL CHECK (words > 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (provider_id, model, task)
) STRICT;

INSERT INTO output_totals (provider_id, model, task, tokens, words, updated_at)
SELECT provider_id, model, task, ratio * 1000, 1000, updated_at
FROM output_ratios;

DROP TABLE output_ratios;

ALTER TABLE output_totals RENAME TO output_ratios;
