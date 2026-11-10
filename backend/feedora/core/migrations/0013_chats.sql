-- One saved conversation per user and article (ai/chats.py). `messages_json`
-- holds its messages in order; `text_hash` is the article text's hash when the
-- conversation started, for the "article text changed" note.
CREATE TABLE chats (
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    messages_json TEXT NOT NULL,
    text_hash TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, item_id)
) STRICT, WITHOUT ROWID;

CREATE INDEX chats_item_id ON chats (item_id);
