-- v0.7: `web` sources read through the signed-in browser (architecture §7.6).
-- `via_browser` marks the source, and the analysis that may give one;
-- `signed_out_since` is when its page first asked to sign in again;
-- `paused_until` ends its site's pause after a bot check.

ALTER TABLE source_rules ADD COLUMN via_browser INTEGER NOT NULL DEFAULT 0
    CHECK (via_browser IN (0, 1));

ALTER TABLE source_rules ADD COLUMN signed_out_since TEXT;

ALTER TABLE source_rules ADD COLUMN paused_until TEXT;

ALTER TABLE feed_proposals ADD COLUMN via_browser INTEGER NOT NULL DEFAULT 0
    CHECK (via_browser IN (0, 1));
