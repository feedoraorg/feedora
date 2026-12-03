-- Show in Stream (product §2): 0 keeps the source's articles out of Stream and
-- Today, unless another source shown there brought them too.
ALTER TABLE sources ADD COLUMN in_stream INTEGER NOT NULL DEFAULT 1
    CHECK (in_stream IN (0, 1));
