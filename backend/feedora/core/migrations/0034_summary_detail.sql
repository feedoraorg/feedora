-- The detail level a summary was written at (the `summary_detail` setting,
-- ai/summaries.py), for the reader's "Regenerate as" note. Summaries written
-- before the setting used what is now the medium level.
ALTER TABLE summaries ADD COLUMN detail TEXT NOT NULL DEFAULT 'medium'
    CHECK (detail IN ('short', 'medium', 'long'));
