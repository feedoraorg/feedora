-- Stories (stories/matching.py): the articles sharing a cluster_id, which is the
-- id of the story's first member. NULL until the article is embedded and
-- matched; an article from before stories is a story of its own.
ALTER TABLE items ADD COLUMN cluster_id INTEGER;

UPDATE items SET cluster_id = id;

CREATE INDEX items_cluster_id ON items (cluster_id);

-- A deleted first member hands the story to the next one, so the cluster id
-- stays a member's id, and a new article that gets the freed id joins no story.
CREATE TRIGGER items_story_first_member_deleted AFTER DELETE ON items
WHEN OLD.cluster_id = OLD.id
BEGIN
    UPDATE items SET cluster_id = (
        SELECT id FROM items WHERE cluster_id = OLD.id
        ORDER BY first_seen_at, id LIMIT 1
    )
    WHERE cluster_id = OLD.id;
END;
