-- The reading time that may teach the ranking (architecture §10.4): counted with
-- reading activity on, since the last reset. `read_seconds` stays the whole time.
ALTER TABLE item_state ADD COLUMN learned_seconds INTEGER;

-- What counted until now: all the time of an article opened since the last reset.
UPDATE item_state SET learned_seconds = read_seconds
WHERE read_seconds > 0 AND NOT EXISTS (
    SELECT 1 FROM settings s
    WHERE s.user_id = item_state.user_id AND s.key = 'implicit_since'
        AND coalesce(item_state.read_at, item_state.read_seconds_at, '')
            <= s.value_json ->> '$'
);
