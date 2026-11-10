-- One row per finished or stopped AI call (ai/calls.py), for the usage table by
-- task and month. Rows outlive their provider and article. A NULL cost is
-- unknown: no price reported by the provider or set in the model setting.
CREATE TABLE llm_usage (
    id INTEGER PRIMARY KEY,
    task TEXT NOT NULL,
    provider_id INTEGER REFERENCES providers (id) ON DELETE SET NULL,
    model TEXT NOT NULL,
    item_id INTEGER REFERENCES items (id) ON DELETE SET NULL,
    tokens_in INTEGER NOT NULL,
    tokens_out INTEGER NOT NULL,
    cost REAL,
    created_at TEXT NOT NULL
) STRICT;

CREATE INDEX llm_usage_created_at ON llm_usage (created_at);
CREATE INDEX llm_usage_provider_id ON llm_usage (provider_id)
    WHERE provider_id IS NOT NULL;
CREATE INDEX llm_usage_item_id ON llm_usage (item_id) WHERE item_id IS NOT NULL;
