-- One translation per article and language (ai/translations.py); translating
-- into that language again replaces it. `lang` is the target's tag, `title`
-- and `text` the translated title and Markdown, `text_hash` the article
-- text's hash it was made from, for the reader's "text changed" line.
CREATE TABLE translations (
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    lang TEXT NOT NULL,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_hash TEXT NOT NULL,
    text_hash TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (item_id, lang)
) STRICT, WITHOUT ROWID;
