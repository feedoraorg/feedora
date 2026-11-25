-- The kind's key of each source's URL (architecture §7.2), so the check that a
-- URL is already a source is one indexed lookup. Startup fills it in.
ALTER TABLE sources ADD COLUMN source_key TEXT;

CREATE INDEX sources_key ON sources (kind, source_key);
