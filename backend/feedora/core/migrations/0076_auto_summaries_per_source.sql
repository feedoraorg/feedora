-- Automatic summaries are turned on per source (architecture §11.6): 1 runs
-- them for the source's articles. An install that had them on gets every
-- source but Saved pages on, and keeps its daily limit (25 was the default,
-- now 50). The global switch goes, and so does the relevance floor: they were
-- its only use.
ALTER TABLE sources ADD COLUMN auto_summaries INTEGER NOT NULL DEFAULT 0
    CHECK (auto_summaries IN (0, 1));

UPDATE sources SET auto_summaries = 1
WHERE kind <> 'pages' AND EXISTS (
    SELECT 1 FROM settings
    WHERE user_id IS NULL AND key = 'automatic_summaries' AND value_json = 'true'
);

INSERT INTO settings (user_id, key, value_json)
SELECT NULL, 'automatic_summaries_per_day', '25'
WHERE EXISTS (
    SELECT 1 FROM settings
    WHERE user_id IS NULL AND key = 'automatic_summaries' AND value_json = 'true'
) AND NOT EXISTS (
    SELECT 1 FROM settings
    WHERE user_id IS NULL AND key = 'automatic_summaries_per_day'
);

DELETE FROM settings WHERE key IN ('automatic_summaries', 'relevance_floor');
