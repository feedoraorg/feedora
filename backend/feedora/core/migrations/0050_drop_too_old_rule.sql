-- No rule is seeded any more (product §3): Too old when first seen hid a new
-- feed's back catalog, often what a person adds the feed for, and Add rule makes
-- it again. The rule 0004 seeded is deleted only while it is still as seeded; one
-- that was changed is kept. Foreign keys are off while migrating, so the
-- articles it hid lose its id by hand, as ON DELETE SET NULL would: they stay
-- hidden, under a deleted rule, until restored or purged.

UPDATE items SET hidden_by_rule_id = NULL
WHERE hidden_by_rule_id IN (
    SELECT id FROM filter_rules
    WHERE kind = 'max_age' AND params_json = '{"days":14}'
        AND scope_json = '{"kinds":[],"sources":[]}' AND enabled
);

DELETE FROM filter_rules
WHERE kind = 'max_age' AND params_json = '{"days":14}'
    AND scope_json = '{"kinds":[],"sources":[]}' AND enabled;
