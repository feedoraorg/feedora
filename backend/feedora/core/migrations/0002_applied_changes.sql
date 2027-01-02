-- SPDX-License-Identifier: AGPL-3.0-only

-- The changes made offline that were applied, by the id the device gave each one:
-- sent again because its answer was lost, a change is applied once
-- (offline/changes.py). Kept 90 days.
CREATE TABLE applied_changes (
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    applied_at TEXT NOT NULL,
    PRIMARY KEY (user_id, id)
) STRICT, WITHOUT ROWID;
