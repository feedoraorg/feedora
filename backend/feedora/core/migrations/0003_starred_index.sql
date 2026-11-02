-- The Starred view lists a user's starred items by star time.
CREATE INDEX item_state_starred ON item_state (user_id, starred_at)
    WHERE starred_at IS NOT NULL;
