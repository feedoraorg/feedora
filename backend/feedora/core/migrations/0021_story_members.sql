-- The articles that joined another's story: few, so the counts find the
-- stories with several members without reading every article.
CREATE INDEX items_story_members ON items (cluster_id) WHERE cluster_id != id;
