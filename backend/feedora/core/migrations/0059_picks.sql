-- Picked: the articles a user chose for their next digest, by pick time
-- (architecture §12).
ALTER TABLE item_state ADD COLUMN picked_at TEXT;

CREATE INDEX item_state_picked ON item_state (user_id, picked_at)
    WHERE picked_at IS NOT NULL;
