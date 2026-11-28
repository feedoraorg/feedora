-- For each speech model and voice, the words a minute it reads, learned from
-- its last audio digest, so the next script fits 20 minutes (architecture
-- §12, Pace). Kept by address, as a provider's models are listed.

CREATE TABLE speech_paces (
    base_url TEXT NOT NULL,
    model TEXT NOT NULL,
    voice TEXT NOT NULL,
    words_per_minute REAL NOT NULL CHECK (words_per_minute > 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (base_url, model, voice)
) STRICT;
