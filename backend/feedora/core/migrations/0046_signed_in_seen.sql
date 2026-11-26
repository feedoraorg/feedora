-- v0.7: a source read through the signed-in browser that was once seen signed
-- in, with articles and no link to sign in; from then on such a link means
-- signed out (architecture §7.6, Signed out).

ALTER TABLE source_rules ADD COLUMN signed_in_seen INTEGER NOT NULL DEFAULT 0
    CHECK (signed_in_seen IN (0, 1));
