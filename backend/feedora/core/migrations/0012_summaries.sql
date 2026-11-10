-- One summary per article and kind (ai/summaries.py); Regenerate replaces it.
-- `text` is the model's output as written; the summary card splits it.
-- `lang` is the output language's tag, `text_hash` the article text's hash and
-- `shortened` whether its middle was left out, for the reader's flags.
CREATE TABLE summaries (
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('article', 'discussion')),
    lang TEXT NOT NULL,
    text TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_hash TEXT NOT NULL,
    text_hash TEXT,
    shortened INTEGER NOT NULL CHECK (shortened IN (0, 1)),
    created_at TEXT NOT NULL,
    PRIMARY KEY (item_id, kind)
) STRICT, WITHOUT ROWID;
