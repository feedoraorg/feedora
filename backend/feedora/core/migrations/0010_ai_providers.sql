-- AI providers (ai/providers.py) and the model settings that use them. The key
-- is stored encrypted with the instance secret (ai/secrets.py). A provider used
-- by a model setting can't be deleted: the route names the setting, and the
-- foreign key backs it.
CREATE TABLE providers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    base_url TEXT NOT NULL,
    api_key_enc BLOB,
    models_json TEXT,
    models_fetched_at TEXT
) STRICT;

-- One row per setting. Chat with no provider uses the Text generation setting.
CREATE TABLE ai_models (
    kind TEXT PRIMARY KEY CHECK (kind IN ('text', 'chat', 'speech')),
    provider_id INTEGER REFERENCES providers (id),
    model TEXT,
    price_in REAL,
    price_out REAL,
    max_input_tokens INTEGER,
    extra_instructions TEXT,
    extra_json TEXT,
    voice TEXT
) STRICT;

CREATE INDEX ai_models_provider_id ON ai_models (provider_id)
    WHERE provider_id IS NOT NULL;
