-- How the embed and extract loops find their work without walking the archive
-- (architecture §8).
--
-- The articles waiting for a vector: visible, extracted, with their text,
-- without a vector. The triggers below keep it in the transaction of each
-- change, so no code path keeps it by hand. A migration that rebuilds `items`
-- or `embeddings` must create them again.
CREATE TABLE embed_queue (
    item_id INTEGER PRIMARY KEY,
    first_seen_at TEXT NOT NULL
) STRICT;

-- Read backwards: newest first, then the highest id.
CREATE INDEX embed_queue_first_seen_at ON embed_queue (first_seen_at);

INSERT INTO embed_queue (item_id, first_seen_at)
SELECT id, first_seen_at FROM items i
WHERE hidden_at IS NULL AND content_from IS NOT NULL AND text_removed_at IS NULL
    AND NOT EXISTS (SELECT 1 FROM embeddings e WHERE e.item_id = i.id);

CREATE TRIGGER embed_queue_item_added AFTER INSERT ON items
WHEN NEW.hidden_at IS NULL AND NEW.content_from IS NOT NULL
    AND NEW.text_removed_at IS NULL
BEGIN
    INSERT OR REPLACE INTO embed_queue (item_id, first_seen_at)
    SELECT NEW.id, NEW.first_seen_at
    WHERE NOT EXISTS (SELECT 1 FROM embeddings WHERE item_id = NEW.id);
END;

CREATE TRIGGER embed_queue_item_changed
AFTER UPDATE OF hidden_at, content_from, text_removed_at, first_seen_at ON items
BEGIN
    DELETE FROM embed_queue WHERE item_id = OLD.id;
    INSERT INTO embed_queue (item_id, first_seen_at)
    SELECT NEW.id, NEW.first_seen_at
    WHERE NEW.hidden_at IS NULL AND NEW.content_from IS NOT NULL
        AND NEW.text_removed_at IS NULL
        AND NOT EXISTS (SELECT 1 FROM embeddings WHERE item_id = NEW.id);
END;

CREATE TRIGGER embed_queue_item_deleted AFTER DELETE ON items
BEGIN
    DELETE FROM embed_queue WHERE item_id = OLD.id;
END;

CREATE TRIGGER embed_queue_vector_stored AFTER INSERT ON embeddings
BEGIN
    DELETE FROM embed_queue WHERE item_id = NEW.item_id;
END;

-- A vector deleted with its article finds no row here: the article is gone.
CREATE TRIGGER embed_queue_vector_deleted AFTER DELETE ON embeddings
BEGIN
    INSERT OR REPLACE INTO embed_queue (item_id, first_seen_at)
    SELECT id, first_seen_at FROM items
    WHERE id = OLD.item_id AND hidden_at IS NULL AND content_from IS NOT NULL
        AND text_removed_at IS NULL;
END;

-- The articles without a text yet, newest first, for the extract loop; read
-- backwards. Those due for another try of their page use items_page_retry_at.
CREATE INDEX items_unextracted ON items (first_seen_at)
WHERE content_from IS NULL AND hidden_at IS NULL;
