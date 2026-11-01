-- Accounts, sessions and settings. Times are UTC ISO 8601 text.

-- Usernames are compared case-insensitively by the code (casefold), not by SQLite,
-- whose NOCASE covers ASCII only.
CREATE TABLE users (
    id INTEGER PRIMARY KEY CHECK (id > 0),
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
    created_at TEXT NOT NULL
) STRICT;

-- The cookie holds the token; only its SHA-256 is stored.
CREATE TABLE sessions (
    token_hash BLOB PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
) STRICT, WITHOUT ROWID;

CREATE INDEX sessions_user_id ON sessions (user_id);

-- A NULL user_id is an instance-wide setting, otherwise the setting is that user's.
CREATE TABLE settings (
    user_id INTEGER REFERENCES users (id) ON DELETE CASCADE,
    key TEXT NOT NULL,
    value_json TEXT NOT NULL CHECK (json_valid(value_json))
) STRICT;

-- One value per key and user. A unique (user_id, key) would allow repeated
-- instance-wide keys, since NULLs never equal each other.
CREATE UNIQUE INDEX settings_user_key ON settings (ifnull(user_id, 0), key);
