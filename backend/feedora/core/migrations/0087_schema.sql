-- The whole schema of Feedora 1.0. A new database starts here; a later change is
-- a new file with the next number. The number is this schema's version: a
-- database at it already has all of this (core/db.py).
--
-- Times are UTC ISO 8601 text.
--
-- AUTOINCREMENT: an id a request names is never given to another row, so a page that
-- still shows a deleted article or highlight can't change the one that came after.

-- Accounts. Usernames are compared case-insensitively by the code (casefold),
-- not by SQLite, whose NOCASE covers ASCII only.
CREATE TABLE users (
    id INTEGER PRIMARY KEY CHECK (id > 0),
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
    created_at TEXT NOT NULL
) STRICT;

-- The cookie holds the token; only its SHA-256 is stored.
CREATE TABLE sessions (
    token_hash BLOB PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
) STRICT, WITHOUT ROWID;

CREATE INDEX sessions_user_id ON sessions (user_id);

-- A NULL user_id is an instance-wide setting, otherwise the setting is that
-- user's.
CREATE TABLE settings (
    user_id INTEGER REFERENCES users (id) ON DELETE CASCADE,
    key TEXT NOT NULL,
    value_json TEXT NOT NULL CHECK (json_valid(value_json))
) STRICT;

-- One value per key and user. A unique (user_id, key) would allow repeated
-- instance-wide keys, since NULLs never equal each other.
CREATE UNIQUE INDEX settings_user_key ON settings (ifnull(user_id, 0), key);

-- The source kinds (sources/registry.py), which `sources.kind` references: a new
-- kind is one INSERT. A kind turned off in a release keeps its row.
CREATE TABLE source_kinds (
    name TEXT PRIMARY KEY
) STRICT;

INSERT INTO source_kinds (name) VALUES
    ('rss'), ('hn'), ('youtube'), ('x'), ('facebook'), ('pages'), ('web'), ('mail');

-- An optional group a source belongs to, at most one (sources/categories.py). A
-- category exists while a source has it: the app deletes one that none has left.
CREATE TABLE categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
) STRICT;

-- The sources (sources/registry.py).
-- - `source_key`: the kind's key of the URL, so the check that a URL is already a
--   source is one indexed lookup. Startup fills in the missing ones.
-- - `as_browser`: the site refuses Feedora's own User-Agent and answers a
--   browser's (core/http.py).
-- - `needs_browser`: the site's page comes empty, its scripts loading what it
--   shows, so it is read through the signed-in browser until it holds its data.
-- - `in_stream`: 0 keeps the source's articles out of Stream and Today, unless
--   another source shown there brought them too.
-- - `auto_summaries`: 1 writes a summary of each new article.
-- - `password_enc`: a mail folder's password, encrypted with the instance secret
--   as a provider's key is, never in `url`.
-- - `not_before`: when the site allows the next fetch at the earliest, from the
--   `Retry-After` or `max-age` of its last answer (sources/fetching.py).
CREATE TABLE sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL REFERENCES source_kinds (name),
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    custom_title TEXT,
    text_from TEXT NOT NULL DEFAULT 'page' CHECK (text_from IN ('page', 'feed')),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'paused', 'gone')),
    etag TEXT,
    last_modified TEXT,
    next_fetch_at TEXT,
    last_fetch_at TEXT,
    error_count INTEGER NOT NULL DEFAULT 0,
    error_since TEXT,
    last_error TEXT,
    icon BLOB,
    icon_type TEXT,
    icon_fetched_at TEXT,
    created_at TEXT NOT NULL,
    as_browser INTEGER NOT NULL DEFAULT 0 CHECK (as_browser IN (0, 1)),
    source_key TEXT,
    category_id INTEGER REFERENCES categories (id) ON DELETE SET NULL,
    in_stream INTEGER NOT NULL DEFAULT 1 CHECK (in_stream IN (0, 1)),
    auto_summaries INTEGER NOT NULL DEFAULT 0 CHECK (auto_summaries IN (0, 1)),
    needs_browser INTEGER NOT NULL DEFAULT 0 CHECK (needs_browser IN (0, 1)),
    password_enc BLOB,
    not_before TEXT
) STRICT;

-- Saved pages is one source.
CREATE UNIQUE INDEX sources_one_pages ON sources (kind) WHERE kind = 'pages';

CREATE INDEX sources_key ON sources (kind, source_key);

CREATE INDEX sources_category_id ON sources (category_id)
    WHERE category_id IS NOT NULL;

-- The rules of a `web` source, a page that lists articles and has no feed
-- (sources/rules.py), written by the model named here from the prompt with this
-- hash.
-- - `pattern`: the model's line on what the rules select.
-- - `baseline_items`: how many articles the rules found when they were approved.
-- - `empty_fetches` and `low_fetches`: the fetches in a row that found none, or
--   under a third of the baseline; `empty_since` is the first empty one, and
--   `broken_since` is set once they show that the page changed.
-- - `via_browser`: read through the signed-in browser. `signed_in_seen` is set
--   once it was seen signed in, `signed_out_since` when it first asked to sign in
--   again, and `paused_until` ends its site's pause after a bot check.
CREATE TABLE source_rules (
    source_id INTEGER PRIMARY KEY REFERENCES sources (id) ON DELETE CASCADE,
    rules_json TEXT NOT NULL,
    pattern TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    baseline_items INTEGER NOT NULL,
    empty_fetches INTEGER NOT NULL DEFAULT 0,
    broken_since TEXT,
    empty_since TEXT,
    low_fetches INTEGER NOT NULL DEFAULT 0,
    via_browser INTEGER NOT NULL DEFAULT 0 CHECK (via_browser IN (0, 1)),
    signed_out_since TEXT,
    paused_until TEXT,
    signed_in_seen INTEGER NOT NULL DEFAULT 0 CHECK (signed_in_seen IN (0, 1))
) STRICT;

-- What an analysis of a page proposed, kept until the user adds a feed of it,
-- dismisses it, or a day passes. `confirm` waits for the user's yes to a long
-- prompt. `source_id` is the `web` source being analyzed again.
CREATE TABLE feed_proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    source_id INTEGER REFERENCES sources (id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN ('running', 'confirm', 'ready', 'failed')),
    result_json TEXT,
    error_json TEXT,
    created_at TEXT NOT NULL,
    via_browser INTEGER NOT NULL DEFAULT 0 CHECK (via_browser IN (0, 1))
) STRICT;

CREATE INDEX feed_proposals_user ON feed_proposals (user_id);

-- The global rules that hide new articles (filters/rules.py). `params_json` holds
-- the kind's parameters; `scope_json` the source kinds and ids a rule is limited
-- to, both empty for all sources.
CREATE TABLE filter_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('max_age', 'title_pattern', 'domain')),
    params_json TEXT NOT NULL,
    scope_json TEXT NOT NULL DEFAULT '{"kinds":[],"sources":[]}',
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1))
) STRICT;

-- One row per article, whatever the number of sources it appears in. The texts
-- are in `item_texts`, so that many rows share a page and counts stay fast.
-- - `url_key`: the normalized URL that identifies the article (items/urls.py).
-- - `listed_at`: the time Latest sorts by, the publisher's date but never later
--   than the arrival.
-- - `content_from`: where the text shown comes from. NULL: not extracted yet;
--   fallback: the page failed and the feed's text is used.
-- - `lang` is the language of the text shown, `feed_lang` the one the feed
--   declares.
-- - `hidden_at` and `hidden_by_rule_id`: set together when a rule hides the
--   article. A deleted rule's articles stay hidden, with no rule named.
-- - `text_removed_at`: Keep article text removed the texts, summaries and chats;
--   the row stays, so that its feed finds it known (items/retention.py).
-- - `page_retry_at` and `page_tries`: another try for a page that failed for a
--   reason that may not last (items/extraction.py).
-- - `page_blocked`: why the page gave no text, or only a part (items/access.py).
-- - `cluster_id`: the story, by the id of its first member (stories/matching.py).
--   NULL until the article is embedded and matched.
-- - `media_*`: its audio or video file, such as a podcast's.
CREATE TABLE items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL,
    url_key TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    author TEXT,
    published_at TEXT,
    first_seen_at TEXT NOT NULL,
    content_from TEXT
        CHECK (content_from IN ('page', 'feed', 'fallback', 'none', 'pdf')),
    content_len INTEGER,
    text_hash TEXT,
    lang TEXT,
    hidden_by_rule_id INTEGER REFERENCES filter_rules (id) ON DELETE SET NULL,
    hidden_at TEXT,
    listed_at TEXT NOT NULL DEFAULT '',
    text_removed_at TEXT,
    feed_lang TEXT,
    page_retry_at TEXT,
    page_tries INTEGER NOT NULL DEFAULT 0,
    page_blocked TEXT CHECK (page_blocked IN ('paywall', 'challenge', 'region')),
    cluster_id INTEGER,
    media_url TEXT,
    media_type TEXT,
    media_seconds INTEGER,
    picture_url TEXT
) STRICT;

CREATE INDEX items_first_seen_at ON items (first_seen_at);

CREATE INDEX items_hidden_at ON items (hidden_at) WHERE hidden_at IS NOT NULL;

CREATE INDEX items_hidden_by_rule_id ON items (hidden_by_rule_id)
    WHERE hidden_by_rule_id IS NOT NULL;

CREATE INDEX items_listed_at ON items (listed_at, id);

CREATE INDEX items_page_retry_at ON items (page_retry_at)
    WHERE page_retry_at IS NOT NULL;

CREATE INDEX items_cluster_id ON items (cluster_id);

-- The few articles that joined another's story, so the counts find the stories with
-- several members without reading every article.
CREATE INDEX items_story_members ON items (cluster_id) WHERE cluster_id != id;

-- The articles without a text yet, for the extract loop.
CREATE INDEX items_unextracted ON items (first_seen_at)
WHERE content_from IS NULL AND hidden_at IS NULL;

-- A deleted first member hands the story to the next one, so the cluster id stays a
-- member's id, and a new article that gets the freed id joins no story.
CREATE TRIGGER items_story_first_member_deleted AFTER DELETE ON items
WHEN OLD.cluster_id = OLD.id
BEGIN
    UPDATE items SET cluster_id = (
        SELECT id FROM items WHERE cluster_id = OLD.id
        ORDER BY first_seen_at, id LIMIT 1
    )
    WHERE cluster_id = OLD.id;
END;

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

-- An article's texts, zlib-compressed Markdown.
CREATE TABLE item_texts (
    item_id INTEGER PRIMARY KEY REFERENCES items (id) ON DELETE CASCADE,
    -- The text the reader shows, from the page or the feed. First, as the
    -- one read most: reading it never walks past the feed's.
    content_md_z BLOB,
    -- The feed's content as given, before any extraction.
    feed_content_z BLOB
) STRICT;

-- The search index. Contentless: the rowid is items.id and the app writes the
-- title and plain text. The app deletes a row with its article, as no cascade
-- reaches here.
CREATE VIRTUAL TABLE items_fts USING fts5 (
    title,
    content,
    content = '',
    contentless_delete = 1,
    tokenize = 'unicode61 remove_diacritics 2'
);

-- An appearance of an article in a source, found again by the entry's guid.
CREATE TABLE item_sources (
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    source_id INTEGER NOT NULL REFERENCES sources (id) ON DELETE CASCADE,
    guid TEXT NOT NULL,
    comments_url TEXT,
    first_seen_at TEXT NOT NULL,
    PRIMARY KEY (source_id, guid)
) STRICT, WITHOUT ROWID;

CREATE INDEX item_sources_item_id ON item_sources (item_id);

-- A user's state for an article; no row means unread, unstarred, no feedback.
-- `picked_at`: chosen for the next digest. `learned_seconds`: the part of
-- `read_seconds` that may teach the ranking, counted with reading activity on since
-- the last reset.
CREATE TABLE item_state (
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    read_at TEXT,
    read_via TEXT CHECK (read_via IN ('open', 'manual', 'cluster', 'bulk')),
    starred_at TEXT,
    feedback INTEGER CHECK (feedback IN (-1, 1)),
    feedback_at TEXT,
    read_seconds INTEGER,
    read_seconds_at TEXT,
    ai_action_at TEXT,
    picked_at TEXT,
    learned_seconds INTEGER,
    PRIMARY KEY (user_id, item_id)
) STRICT, WITHOUT ROWID;

CREATE INDEX item_state_item_id ON item_state (item_id);

CREATE INDEX item_state_starred ON item_state (user_id, starred_at)
    WHERE starred_at IS NOT NULL;

CREATE INDEX item_state_picked ON item_state (user_id, picked_at)
    WHERE picked_at IS NOT NULL;

-- The small WebP made of an article's picture; a row without a picture is one that
-- could not be had, never asked again.
CREATE TABLE item_pictures (
    item_id INTEGER PRIMARY KEY REFERENCES items (id) ON DELETE CASCADE,
    picture BLOB,
    fetched_at TEXT NOT NULL
) STRICT;

-- A user's highlights of an article's text. The browser anchors one to the
-- rendered text: `quote` is its exact text, `prefix` and `suffix` up to 32
-- characters around it and `start` its offset, in UTF-16 code units, when it was
-- made.
CREATE TABLE highlights (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    quote TEXT NOT NULL,
    prefix TEXT NOT NULL,
    suffix TEXT NOT NULL,
    start INTEGER NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
) STRICT;

CREATE INDEX highlights_item ON highlights (item_id);

CREATE INDEX highlights_user ON highlights (user_id, created_at, id);

-- List views over the articles that match a query, of one source when `source_id`
-- is set (items/saved_searches.py). A deleted source leaves its saved searches
-- over every source.
CREATE TABLE saved_searches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    query TEXT NOT NULL,
    source_id INTEGER REFERENCES sources (id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
) STRICT;

CREATE INDEX saved_searches_user_id ON saved_searches (user_id);

CREATE INDEX saved_searches_source_id ON saved_searches (source_id)
    WHERE source_id IS NOT NULL;

-- The published feeds of lists, each at the secret address of its token: a
-- topic's, a saved search's, a source's or a category's, or Starred's when all are
-- NULL. One feed per list.
CREATE TABLE list_feeds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    token TEXT NOT NULL UNIQUE,
    topic_id INTEGER REFERENCES topics (id) ON DELETE CASCADE,
    saved_search_id INTEGER REFERENCES saved_searches (id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    source_id INTEGER
        REFERENCES sources (id) ON DELETE CASCADE
        CHECK (source_id IS NULL
            OR (topic_id IS NULL AND saved_search_id IS NULL)),
    category_id INTEGER
        REFERENCES categories (id) ON DELETE CASCADE
        CHECK (category_id IS NULL
            OR (topic_id IS NULL AND saved_search_id IS NULL AND source_id IS NULL)),
    CHECK (topic_id IS NULL OR saved_search_id IS NULL)
) STRICT;

CREATE UNIQUE INDEX list_feeds_topic ON list_feeds (topic_id);

CREATE UNIQUE INDEX list_feeds_saved_search ON list_feeds (saved_search_id);

CREATE UNIQUE INDEX list_feeds_source ON list_feeds (source_id);

CREATE UNIQUE INDEX list_feeds_category ON list_feeds (category_id);

CREATE UNIQUE INDEX list_feeds_starred ON list_feeds (user_id)
    WHERE topic_id IS NULL AND saved_search_id IS NULL AND source_id IS NULL
    AND category_id IS NULL;

-- One vector per article (embeddings/vectors.py): the model's dimension in
-- little-endian float32. Derived from the title and text, so it can always be
-- computed again.
--
-- A migration that rebuilds `embeddings` or `items` must create their triggers
-- again.
CREATE TABLE embeddings (
    item_id INTEGER PRIMARY KEY REFERENCES items (id) ON DELETE CASCADE,
    vec BLOB NOT NULL
) STRICT;

CREATE TRIGGER embeddings_dropped AFTER DELETE ON embeddings
BEGIN
    INSERT INTO dropped_vectors (item_id) VALUES (OLD.item_id);
END;

CREATE TRIGGER embed_queue_vector_stored AFTER INSERT ON embeddings
BEGIN
    DELETE FROM embed_queue WHERE item_id = NEW.item_id;
END;

CREATE TRIGGER embed_queue_vector_deleted AFTER DELETE ON embeddings
BEGIN
    INSERT OR REPLACE INTO embed_queue (item_id, first_seen_at)
    SELECT id, first_seen_at FROM items
    WHERE id = OLD.item_id AND hidden_at IS NULL AND content_from IS NOT NULL
        AND text_removed_at IS NULL;
END;

-- The vectors deleted since the matrix in memory last dropped them: a pass reads
-- these rows, never every stored id.
CREATE TABLE dropped_vectors (
    item_id INTEGER NOT NULL
) STRICT;

-- The articles waiting for a vector: visible, extracted, with their text, without a
-- vector. The triggers keep it in the transaction of each change, so no code path
-- keeps it by hand.
CREATE TABLE embed_queue (
    item_id INTEGER PRIMARY KEY,
    first_seen_at TEXT NOT NULL
) STRICT;

CREATE INDEX embed_queue_first_seen_at ON embed_queue (first_seen_at);

-- The user's topics (topics/), each with a prototype vector computed from its
-- definition and positive examples. A NULL prototype is a topic to (re)tag.
CREATE TABLE topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    keywords TEXT NOT NULL,
    threshold REAL NOT NULL,
    prototype BLOB
) STRICT;

CREATE INDEX topics_user_id ON topics (user_id);

-- Articles the user said belong to a topic (positive = 1) or not (0).
CREATE TABLE topic_examples (
    topic_id INTEGER NOT NULL REFERENCES topics (id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    positive INTEGER NOT NULL CHECK (positive IN (0, 1)),
    PRIMARY KEY (topic_id, item_id)
) STRICT, WITHOUT ROWID;

CREATE INDEX topic_examples_item_id ON topic_examples (item_id);

-- An article's topics: tagged by the model (confidence = cosine) or added by the
-- user, which the model never overwrites.
CREATE TABLE item_topics (
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    topic_id INTEGER NOT NULL REFERENCES topics (id) ON DELETE CASCADE,
    confidence REAL,
    source TEXT NOT NULL CHECK (source IN ('model', 'user')),
    PRIMARY KEY (item_id, topic_id)
) STRICT, WITHOUT ROWID;

CREATE INDEX item_topics_topic_id ON item_topics (topic_id);

-- Topics the AI suggested for the stories no topic covers. A dismissed one only
-- keeps its name, so that it isn't suggested again. `examples_json` holds its
-- articles, [{"item_id", "positive"}]; `tagged` and `similar_to` are what the
-- embedding model found, NULL without the model.
CREATE TABLE topic_suggestions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    keywords TEXT NOT NULL,
    examples_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'dismissed')),
    tagged INTEGER,
    similar_to INTEGER REFERENCES topics (id) ON DELETE SET NULL,
    automatic INTEGER NOT NULL CHECK (automatic IN (0, 1)),
    created_at TEXT NOT NULL
) STRICT;

CREATE INDEX topic_suggestions_user ON topic_suggestions (user_id, status, created_at);

CREATE INDEX topic_suggestions_similar_to ON topic_suggestions (similar_to);

-- Each user's score of each article with a vector (ranking/). `first_score` is
-- written once; a rescore changes only `score`. `model_version` 0 is a score from
-- before any trained model. `first_opened`: the user had opened the article before
-- its first score, which then says nothing of how well the ranking foresaw it.
CREATE TABLE item_scores (
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    score REAL NOT NULL,
    first_score REAL NOT NULL,
    model_version INTEGER NOT NULL,
    first_opened INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, item_id)
) STRICT, WITHOUT ROWID;

CREATE INDEX item_scores_item_id ON item_scores (item_id);

-- Top's order: the scan follows the scores and stops after a page.
CREATE INDEX item_scores_rank ON item_scores (user_id, score, item_id);

-- Each user's trained ranking model; no row until one is trained.
CREATE TABLE ranking_models (
    user_id INTEGER PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    weights BLOB NOT NULL,
    meta_json TEXT NOT NULL,
    trained_at TEXT NOT NULL
) STRICT;

-- Trending: what several sources shown in Stream cover much more than usual,
-- worked out by the trends loop. A trend whose `ended_at` is set left the list, and
-- is deleted 7 days later.
CREATE TABLE trends (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    -- Its name's story; NULL once that article is deleted.
    lead_item_id INTEGER REFERENCES items (id) ON DELETE SET NULL,
    articles INTEGER NOT NULL,
    sources INTEGER NOT NULL,
    score REAL NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    ended_at TEXT
) STRICT;

CREATE INDEX trends_lead ON trends (lead_item_id);

-- A trend's articles in its last window.
CREATE TABLE trend_items (
    trend_id INTEGER NOT NULL REFERENCES trends (id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    PRIMARY KEY (trend_id, item_id)
) STRICT, WITHOUT ROWID;

CREATE INDEX trend_items_item ON trend_items (item_id);

-- AI providers (ai/providers.py). The key is encrypted with the instance secret
-- (ai/secrets.py).
CREATE TABLE providers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    base_url TEXT NOT NULL,
    api_key_enc BLOB,
    models_json TEXT,
    models_fetched_at TEXT
) STRICT;

-- The model settings, one row each (ai/models.py). Without a provider, Chat and
-- Feed discovery use the Text generation setting. `routing` is OpenRouter's mode,
-- 'nitro' or 'floor'; NULL is its default.
CREATE TABLE ai_models (
    kind TEXT PRIMARY KEY CHECK (kind IN ('text', 'chat', 'speech', 'discovery')),
    provider_id INTEGER REFERENCES providers (id),
    model TEXT,
    price_in REAL,
    price_out REAL,
    max_input_tokens INTEGER,
    extra_instructions TEXT,
    extra_json TEXT,
    voice TEXT,
    routing TEXT
) STRICT;

CREATE INDEX ai_models_provider_id ON ai_models (provider_id)
    WHERE provider_id IS NOT NULL;

-- One row per finished or stopped AI call (ai/calls.py). Rows outlive their
-- provider and article. A NULL cost is unknown. `automatic`: made with no person
-- asking, such as an automatic summary.
CREATE TABLE llm_usage (
    id INTEGER PRIMARY KEY,
    task TEXT NOT NULL,
    provider_id INTEGER REFERENCES providers (id) ON DELETE SET NULL,
    model TEXT NOT NULL,
    item_id INTEGER REFERENCES items (id) ON DELETE SET NULL,
    tokens_in INTEGER NOT NULL,
    tokens_out INTEGER NOT NULL,
    cost REAL,
    created_at TEXT NOT NULL,
    automatic INTEGER NOT NULL DEFAULT 0 CHECK (automatic IN (0, 1))
) STRICT;

CREATE INDEX llm_usage_created_at ON llm_usage (created_at);

CREATE INDEX llm_usage_provider_id ON llm_usage (provider_id)
    WHERE provider_id IS NOT NULL;

CREATE INDEX llm_usage_item_id ON llm_usage (item_id) WHERE item_id IS NOT NULL;

-- One summary per article and kind (ai/summaries.py); Regenerate replaces it.
-- `text_hash` is the article text's hash and `shortened` whether its middle was
-- left out, for the reader's notes.
CREATE TABLE summaries (
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('article', 'discussion')),
    lang TEXT NOT NULL,
    text TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_hash TEXT NOT NULL,
    text_hash TEXT,
    shortened INTEGER NOT NULL CHECK (shortened IN (0, 1)),
    created_at TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT 'medium'
        CHECK (detail IN ('short', 'medium', 'long')),
    PRIMARY KEY (item_id, kind)
) STRICT, WITHOUT ROWID;

-- One translation per article and language (ai/translations.py). `text_hash` is the
-- hash of the article text it was made from.
CREATE TABLE translations (
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    lang TEXT NOT NULL,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_hash TEXT NOT NULL,
    text_hash TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (item_id, lang)
) STRICT, WITHOUT ROWID;

-- One saved conversation per user and article (ai/chats.py). `text_hash` is the
-- article text's hash when it started.
CREATE TABLE chats (
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    messages_json TEXT NOT NULL,
    text_hash TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, item_id)
) STRICT, WITHOUT ROWID;

CREATE INDEX chats_item_id ON chats (item_id);

-- Digests of a list (digests/). `scope_name` is the list's name as it was written,
-- so a source, topic or saved search renamed or deleted later leaves its digests
-- named as they were. `deep` marks a deep dive.
CREATE TABLE digests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    scope TEXT NOT NULL DEFAULT 'stream'
        CHECK (scope IN (
            'stream', 'today', 'picked', 'source', 'topic', 'saved', 'category'
        )),
    scope_id INTEGER
        CHECK ((scope_id IS NULL) = (scope IN ('stream', 'today', 'picked'))),
    scope_name TEXT NOT NULL DEFAULT '',
    lang TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT 'medium'
        CHECK (detail IN ('short', 'medium', 'long')),
    text TEXT NOT NULL,
    model TEXT NOT NULL,
    created_at TEXT NOT NULL,
    deep INTEGER NOT NULL DEFAULT 0 CHECK (deep IN (0, 1))
) STRICT;

CREATE INDEX digests_user ON digests (user_id, created_at);

-- The articles of the stories a digest covers. `position` is the digest's order,
-- `rank` the story's place in Top order, and `theme` its theme's number, NULL in
-- Other stories.
CREATE TABLE digest_items (
    digest_id INTEGER NOT NULL REFERENCES digests (id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    rank INTEGER CHECK (rank >= 1),
    theme INTEGER,
    PRIMARY KEY (digest_id, item_id)
) STRICT, WITHOUT ROWID;

CREATE INDEX digest_items_item ON digest_items (item_id);

-- A digest's themes in order, each with the topic it is named after.
CREATE TABLE digest_themes (
    digest_id INTEGER NOT NULL REFERENCES digests (id) ON DELETE CASCADE,
    number INTEGER NOT NULL,
    name TEXT NOT NULL,
    topic_id INTEGER REFERENCES topics (id) ON DELETE SET NULL,
    PRIMARY KEY (digest_id, number)
) STRICT, WITHOUT ROWID;

CREATE INDEX digest_themes_topic ON digest_themes (topic_id);

-- An audio digest's episodes, each with its own script, file and job. A digest
-- without themes has one, `whole`; a themed one an `overview`, a `theme` per theme
-- and `other`. Each start of a job gets a new random `job` token: it stores its
-- audio only while the episode still has it (audio/job.py).
CREATE TABLE digest_episodes (
    digest_id INTEGER NOT NULL REFERENCES digests (id) ON DELETE CASCADE,
    number INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('whole', 'overview', 'theme', 'other')),
    theme INTEGER,
    status TEXT
        CHECK (status IN ('queued', 'making', 'ready', 'failed', 'cancelled')),
    progress REAL,
    error TEXT,
    job INTEGER,
    script TEXT,
    voice TEXT,
    audio_file TEXT,
    seconds REAL,
    created_at TEXT,
    PRIMARY KEY (digest_id, number)
) STRICT, WITHOUT ROWID;

CREATE INDEX digest_episodes_status ON digest_episodes (status);

-- What the estimates learned. For each model, its billed input tokens over
-- Feedora's estimate on its last page analysis.
CREATE TABLE discovery_ratios (
    provider_id INTEGER NOT NULL REFERENCES providers (id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    ratio REAL NOT NULL CHECK (ratio > 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (provider_id, model)
) STRICT;

-- For each model and task, the running totals of its output tokens and of the words
-- planned.
CREATE TABLE output_ratios (
    provider_id INTEGER NOT NULL REFERENCES providers (id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    task TEXT NOT NULL,
    tokens REAL NOT NULL CHECK (tokens > 0),
    words REAL NOT NULL CHECK (words > 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (provider_id, model, task)
) STRICT;

-- For each script model, the running totals of the words written and planned.
CREATE TABLE script_lengths (
    provider_id INTEGER NOT NULL REFERENCES providers (id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    written REAL NOT NULL CHECK (written > 0),
    planned REAL NOT NULL CHECK (planned > 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (provider_id, model)
) STRICT;

-- For each speech model and voice, the words a minute it reads. Kept by address, as
-- a provider's models are listed.
CREATE TABLE speech_paces (
    base_url TEXT NOT NULL,
    model TEXT NOT NULL,
    voice TEXT NOT NULL,
    words_per_minute REAL NOT NULL CHECK (words_per_minute > 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (base_url, model, voice)
) STRICT;

-- For each model, the running totals of its reported cost and of the same tokens at
-- its stored prices.
CREATE TABLE price_factors (
    provider_id INTEGER NOT NULL REFERENCES providers (id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    reported_cost REAL NOT NULL CHECK (reported_cost > 0),
    listed_cost REAL NOT NULL CHECK (listed_cost > 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (provider_id, model)
) STRICT;
