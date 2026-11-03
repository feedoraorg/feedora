-- The global rules that hide new articles (filters/rules.py). params_json holds
-- the kind's parameters; scope_json the source kinds and ids a rule is limited
-- to, both empty for all sources.
CREATE TABLE filter_rules (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('max_age', 'title_pattern', 'domain')),
    params_json TEXT NOT NULL,
    scope_json TEXT NOT NULL DEFAULT '{"kinds":[],"sources":[]}',
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1))
) STRICT;

-- Too old when first seen: stickied posts, a new feed's back catalog.
INSERT INTO filter_rules (kind, params_json) VALUES ('max_age', '{"days":14}');

-- Set together when a rule hides an item on its first insert. A deleted rule's
-- items stay hidden, with no rule named, unless the deletion restores them.
ALTER TABLE items ADD COLUMN hidden_by_rule_id INTEGER
    REFERENCES filter_rules (id) ON DELETE SET NULL;
ALTER TABLE items ADD COLUMN hidden_at TEXT;

-- Recently hidden and the purge read the few hidden items by time, a rule's
-- count and its deletion by rule.
CREATE INDEX items_hidden_at ON items (hidden_at) WHERE hidden_at IS NOT NULL;
CREATE INDEX items_hidden_by_rule_id ON items (hidden_by_rule_id)
    WHERE hidden_by_rule_id IS NOT NULL;
