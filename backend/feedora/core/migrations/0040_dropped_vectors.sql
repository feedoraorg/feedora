-- The vectors deleted since the matrix in memory last dropped them
-- (architecture §10.1): a pass reads these rows, never every stored id. A
-- migration that rebuilds `embeddings` must create the trigger again.
CREATE TABLE dropped_vectors (
    item_id INTEGER NOT NULL
) STRICT;

CREATE TRIGGER embeddings_dropped AFTER DELETE ON embeddings
BEGIN
    INSERT INTO dropped_vectors (item_id) VALUES (OLD.item_id);
END;
