-- Whether a call was made with no person asking, such as an automatic summary:
-- automatic summaries count theirs for their daily limit (architecture §11.6).
-- Calls before it are counted as asked for.
ALTER TABLE llm_usage ADD COLUMN automatic INTEGER NOT NULL DEFAULT 0
    CHECK (automatic IN (0, 1));
