-- v0.6: what tells that the page of a `web` source changed (architecture
-- §7.2). `empty_since` is when the first of the fetches in a row that found
-- no article was made; `low_fetches` counts the fetches in a row that found
-- under a third of `baseline_items`.

ALTER TABLE source_rules ADD COLUMN empty_since TEXT;

ALTER TABLE source_rules ADD COLUMN low_fetches INTEGER NOT NULL DEFAULT 0;
