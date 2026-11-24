-- The Feed discovery model setting (ai/models.py): the model that writes the
-- rules of a site without a feed. With no provider it uses the Text generation
-- setting, as Chat does. A CHECK constraint changes only by rebuilding the
-- table.

CREATE TABLE ai_models_new (
    kind TEXT PRIMARY KEY CHECK (kind IN ('text', 'chat', 'speech', 'discovery')),
    provider_id INTEGER REFERENCES providers (id),
    model TEXT,
    price_in REAL,
    price_out REAL,
    max_input_tokens INTEGER,
    extra_instructions TEXT,
    extra_json TEXT,
    voice TEXT,
    routing TEXT
) STRICT;

INSERT INTO ai_models_new SELECT * FROM ai_models;

DROP TABLE ai_models;

ALTER TABLE ai_models_new RENAME TO ai_models;

CREATE INDEX ai_models_provider_id ON ai_models (provider_id)
    WHERE provider_id IS NOT NULL;
