-- A digest keeps the Summary detail it was written at, so its audio follows
-- it (architecture §12). Existing digests take the setting as it is now.
ALTER TABLE digests ADD COLUMN detail TEXT NOT NULL DEFAULT 'medium'
    CHECK (detail IN ('short', 'medium', 'long'));

UPDATE digests SET detail = coalesce(
    (SELECT json_extract(value_json, '$') FROM settings
     WHERE user_id IS NULL AND key = 'summary_detail'
       AND json_extract(value_json, '$') IN ('short', 'medium', 'long')),
    'medium'
);
