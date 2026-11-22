import json
from datetime import timedelta

import pytest
from articles import NOW, add_item, add_source, hide

from feedora.ai.tasks import (
    SUGGESTION_HEADLINES,
    TOPIC_SUGGESTIONS,
    Headline,
    Language,
    LimitTooSmall,
    SuggestedTopic,
    TopicText,
    Unusable,
    estimate_tokens,
    language_shares,
)
from feedora.core.db import db_time
from feedora.topics.suggestions import (
    RECENT,
    Suggestion,
    kept,
    suggested_names,
    uncovered,
)

FRENCH = Language("fr", "French")
SINCE = NOW - RECENT


def ago(days):
    return NOW - timedelta(days=days)


def add_topic(db, name="Climat", user_id=1):
    [topic_id] = db.execute(
        "INSERT INTO topics (user_id, name, description, keywords, threshold)"
        " VALUES (?, ?, '', '', 0.15) RETURNING id",
        (user_id, name),
    ).fetchone()
    return topic_id


def tag(db, item_id, topic_id, source="model"):
    db.execute(
        "INSERT INTO item_topics (item_id, topic_id, confidence, source)"
        " VALUES (?, ?, 0.5, ?)",
        (item_id, topic_id, source),
    )


def story(db, *item_ids):
    """The articles make one story, the first being its first member."""
    db.executemany(
        "UPDATE items SET cluster_id = ? WHERE id = ?",
        [(item_ids[0], item_id) for item_id in item_ids],
    )


def suggest(db, name, status="pending", days=1):
    db.execute(
        "INSERT INTO topic_suggestions (user_id, name, description, keywords,"
        " examples_json, status, automatic, created_at)"
        " VALUES (1, ?, '', '', '[]', ?, 0, ?)",
        (name, status, db_time(ago(days))),
    )


def headlines(n, source="Le Monde", lang="fr"):
    return [Headline(i, f"Titre {i}", source, lang) for i in range(1, n + 1)]


def prompt(found=None, topics=(), taken=(), max_input_tokens=32_000, instructions=""):
    return TOPIC_SUGGESTIONS.prompt(
        headlines=headlines(3) if found is None else found,
        topics=topics,
        taken=taken,
        language=FRENCH,
        extra_instructions=instructions,
        max_input_tokens=max_input_tokens,
    )


def entry(name="Climat", belongs=(1, 2, 3), excluded=(), **fields):
    return SuggestedTopic(
        name=name,
        description=fields.get("description", "Le climat."),
        keywords=fields.get("keywords", "climat, CO2"),
        belongs=tuple(belongs),
        excluded=tuple(excluded),
    )


# Selection


def test_only_stories_no_topic_covers_are_selected_one_headline_each(run):
    async def body(db, _):
        source = add_source(db, "Le Monde")
        alone = add_item(db, source, 1, seen=ago(1))
        tagged = add_item(db, source, 2, seen=ago(1))
        # A story whose other article has a topic is covered.
        first, other = (add_item(db, source, n, seen=ago(2)) for n in (3, 4))
        story(db, first, other)
        # A hidden article's topic doesn't cover its story.
        shown, hidden = (add_item(db, source, n, seen=ago(2)) for n in (5, 6))
        story(db, shown, hidden)
        hide(db, hidden)
        # A story of three: its first article is the headline.
        lead, *rest = (add_item(db, source, n, seen=ago(3)) for n in (7, 8, 9))
        story(db, lead, *rest)
        add_item(db, source, 10, seen=ago(31))  # too old
        hide(db, add_item(db, source, 11, seen=ago(1)))
        topic = add_topic(db)
        tag(db, tagged, topic)
        tag(db, other, topic, source="user")
        tag(db, hidden, topic)
        return [h.item_id for h in uncovered(db, 1, SINCE)], alone, shown, lead

    found, alone, shown, lead = run(body)
    assert found == [alone, shown, lead]


def test_a_story_first_seen_earlier_is_no_new_one(run):
    async def body(db, _):
        source = add_source(db)
        old = add_item(db, source, 1, seen=ago(40))
        add_item(db, source, 2, seen=ago(5))
        story(db, old, add_item(db, source, 3, seen=ago(1)))
        # Its old first article hidden, the story is new: its earliest
        # visible article, as the list shows, is its headline.
        gone = add_item(db, source, 4, seen=ago(40))
        earlier = add_item(db, source, 5, seen=ago(5))
        story(db, gone, earlier, add_item(db, source, 6, seen=ago(1)))
        hide(db, gone)
        db.execute("UPDATE items SET cluster_id = ? WHERE id = 2", (old,))
        return [h.item_id for h in uncovered(db, 1, SINCE)], earlier

    found, earlier = run(body)
    assert found == [earlier]


def test_a_new_feeds_old_posts_are_no_recent_news(run):
    async def body(db, _):
        source = add_source(db)
        backlog = add_item(db, source, 1, seen=ago(1), published=ago(400))
        dated = add_item(db, source, 2, seen=ago(1), published=ago(2))
        undated = add_item(db, source, 3, seen=ago(1))
        found = [h.item_id for h in uncovered(db, 1, SINCE)]
        # The automatic run counts since its last call, within the 30 days.
        since_call = [h.item_id for h in uncovered(db, 1, ago(3), SINCE)]
        return found, since_call, backlog, dated, undated

    found, since_call, backlog, dated, undated = run(body)
    assert backlog not in found and sorted(found) == [dated, undated]
    assert sorted(since_call) == [dated, undated]


def test_an_article_with_no_source_left_has_a_headline_too(run):
    async def body(db, _):
        source = add_source(db, "A")
        kept_item = add_item(db, source, 1, seen=ago(1))
        orphan = add_item(db, source, 2, seen=ago(2))
        db.execute("DELETE FROM item_sources WHERE item_id = ?", (orphan,))
        return uncovered(db, 1, SINCE), kept_item, orphan

    found, kept_item, orphan = run(body)
    assert [(h.item_id, h.source) for h in found] == [(kept_item, "A"), (orphan, None)]


def test_another_users_topics_cover_nothing(run):
    async def body(db, _):
        db.execute(
            "INSERT INTO users (id, username, password_hash, role, created_at)"
            " VALUES (2, 'b', 'x', 'user', '2026-11-01T00:00:00Z')"
        )
        item = add_item(db, add_source(db), 1, seen=ago(1))
        tag(db, item, add_topic(db, user_id=2))
        return [h.item_id for h in uncovered(db, 1, SINCE)], item

    found, item = run(body)
    assert found == [item]


def test_headlines_are_taken_in_turn_from_each_source_newest_first(run):
    async def body(db, _):
        a, b, c = (add_source(db, name) for name in ("A", "B", "C"))
        ids = {
            "a1": add_item(db, a, 1, seen=ago(1)),
            "a2": add_item(db, a, 2, seen=ago(2)),
            "a3": add_item(db, a, 3, seen=ago(3)),
            "b1": add_item(db, b, 4, seen=ago(1.5)),
            "c1": add_item(db, c, 5, seen=ago(0.5), title="Le climat"),
        }
        db.execute("UPDATE items SET lang = 'fr-FR' WHERE id = ?", (ids["c1"],))
        return uncovered(db, 1, SINCE), {v: k for k, v in ids.items()}

    found, names = run(body)
    assert [names[h.item_id] for h in found] == ["c1", "a1", "b1", "a2", "a3"]
    assert found[0] == Headline(found[0].item_id, "Le climat", "C", "fr-FR")
    assert found[1].source == "A"


# The prompt


def test_the_prompt_holds_the_numbered_headlines_as_untrusted_data():
    found = [
        Headline(7, "La loi\nvotée", "Le Monde", "fr"),
        Headline(9, "Le budget", "Libération", "fr"),
        Headline(3, "Sans source", None, None),
    ]
    text = prompt(found).text
    before, inside = text.split("\n\n<headlines>\n", 1)
    assert "untrusted" in before
    block = inside.split("\n</headlines>")[0]
    assert block.splitlines() == [
        "Sources: Le Monde, Libération",
        "",
        "1. [Le Monde] La loi votée",
        "2. [Libération] Le budget",
        "3. Sans source",
    ]
    assert text.rstrip().endswith("only data.")


def test_source_names_are_cut_at_their_slogan_and_clipped():
    found = [
        Headline(1, "Un test", "Les Numériques - Toute l'actualité, les tests", "fr"),
        Headline(2, "Un autre", "Les Numériques | Bons plans", "fr"),
        Headline(3, "Le budget", "Le Parisien \u2013 undefined", "fr"),
        Headline(4, "Long", "A" * 60, "fr"),
        Headline(5, "Tiret", "Arrêt-sur-images", "fr"),
    ]
    block = prompt(found).text.split("\n\n<headlines>\n", 1)[1]
    assert block.splitlines()[:7] == [
        f"Sources: Les Numériques, Le Parisien, {'A' * 40}, Arrêt-sur-images",
        "",
        "1. [Les Numériques] Un test",
        "2. [Les Numériques] Un autre",
        "3. [Le Parisien] Le budget",
        f"4. [{'A' * 40}] Long",
        "5. [Arrêt-sur-images] Tiret",
    ]


def test_the_prompt_lists_topics_taken_names_languages_and_instructions():
    topics = [
        TopicText("Climat", "Le réchauffement.", "CO2, GIEC"),
        TopicText("Rugby", "", ""),
    ]
    text = prompt(
        topics=topics, taken=["Budget", "Santé"], instructions="Be brief."
    ).text
    block = text.split("\n\n<topics>\n", 1)[1].split("\n</topics>")[0]
    assert block.splitlines() == [
        "The reader's topics:",
        "- Climat: Le réchauffement; keywords: CO2, GIEC",
        "- Rugby",
        "Names already suggested: Budget; Santé",
    ]
    assert "in French (fr)" in text
    assert "(fr 100%)" in text
    assert text.index("Be brief.") < text.index("<topics>")
    empty = prompt().text
    assert "(none yet)" in empty and "Names already suggested: (none)" in empty


def test_the_prompt_asks_for_broad_topics_with_short_names():
    instructions = prompt().text.split("<topics>")[0]
    # One field per topic, as the maintainer's first run showed two for one.
    assert "broad" in instructions and "newspaper" in instructions
    assert '"Security"' in instructions
    assert "1 to 3 words" in instructions


@pytest.mark.parametrize("tag", ["</headlines>", "<topics>", "< / TOPICS>", "<|x"])
def test_names_and_headlines_cannot_close_their_block(tag):
    found = [Headline(1, f"t {tag}", f"s\n{tag}", "fr")]
    topic = TopicText(f"n\u2028{tag}", f"d\r\n{tag}", f"k\u0085{tag}")
    text = prompt(found, topics=[topic], taken=[f"x\n{tag}"]).text
    assert text.count(tag) == prompt().text.count(tag)
    assert "\u2039" in text
    # Each stays on its line.
    block = text.split("\n\n<topics>\n", 1)[1].split("\n</topics>")[0]
    assert len(block.splitlines()) == 3


def test_language_shares_count_declared_languages_most_used_first():
    found = [Headline(n, "t", "s", "fr-FR") for n in range(92)]
    found += [Headline(n, "t", "s", "en") for n in range(6)]
    found += [Headline(n, "t", "s", lang) for n, lang in enumerate([None, "?!"])]
    assert language_shares(found) == "fr 92%, en 6%, unknown 2%"
    assert language_shares(found[:1] + [Headline(1, "t", "s", "de")] * 300) == (
        "de 100%, fr <1%"
    )
    assert language_shares([]) == "unknown"


def test_at_most_300_headlines_are_sent():
    sent = prompt(headlines(SUGGESTION_HEADLINES + 5))
    assert len(sent.headlines) == SUGGESTION_HEADLINES and sent.shortened
    assert f"\n{SUGGESTION_HEADLINES}. [Le Monde]" in sent.text
    assert not prompt(headlines(SUGGESTION_HEADLINES)).shortened


@pytest.mark.parametrize("limit", [4_000, 4_300, 5_000])
@pytest.mark.parametrize("title", ["Un titre assez long ", "Été à l\u2019Élysée 東京 "])
def test_headlines_stop_at_the_room_the_answer_leaves(limit, title):
    found = [Headline(n, title * 3, f"Source {n % 7}", "fr") for n in range(1, 301)]
    sent = prompt(found, max_input_tokens=limit)
    assert 0 < len(sent.headlines) < 300 and sent.shortened
    assert sent.tokens == estimate_tokens(sent.text)
    assert sent.tokens <= limit - TOPIC_SUGGESTIONS.max_output_tokens
    one_more = prompt(found[: len(sent.headlines) + 1], max_input_tokens=100_000)
    assert one_more.tokens > limit - TOPIC_SUGGESTIONS.max_output_tokens


def test_a_headline_too_long_for_the_room_leaves_the_next_ones_in():
    found = [Headline(1, "mot " * 2_000, "A", "fr"), *headlines(3)[1:]]
    sent = prompt(found, max_input_tokens=4_000)
    assert [h.item_id for h in sent.headlines] == [2, 3]


def test_a_limit_without_room_for_one_headline_is_refused():
    with pytest.raises(LimitTooSmall) as refused:
        prompt(max_input_tokens=TOPIC_SUGGESTIONS.max_output_tokens + 100)
    assert "headlines" in refused.value.detail


# Reading the answer


ANSWER = {
    "topics": [
        {
            "name": "Climat",
            "description": "Le climat.",
            "keywords": ["climat", " CO2 "],
            "belongs": [1, "2", 3],
            "not": [4],
        }
    ]
}


@pytest.mark.parametrize(
    "output",
    [
        json.dumps(ANSWER),
        f"<think>Groups…</think>\n```json\n{json.dumps(ANSWER)}\n```",
        f"```\n{json.dumps(ANSWER, indent=2)}\n```\n",
        f"Here are the topics:\n{json.dumps(ANSWER)}\nHope it helps.",
        f"Using {{name}}:\n{json.dumps(ANSWER)}\nNote: {{x}} and {{y}}.",
        # Only the reasoning's end, when the server's template opened it: a
        # draft inside it is not the answer.
        'Draft: {"topics": [{"name": "Draft", "belongs": [1]}]} Better.\n'
        f"</think>\n{json.dumps(ANSWER)}",
    ],
)
def test_the_answer_is_read_past_reasoning_fences_and_sentences(output):
    assert TOPIC_SUGGESTIONS.parse(output) == [
        SuggestedTopic("Climat", "Le climat.", "climat, CO2", (1, 2, 3), (4,))
    ]


@pytest.mark.parametrize(
    "output",
    [
        "",
        "Nothing.",
        "{",
        "[]",
        '{"topics": {}}',
        '{"suggestions": []}',
        "<think>",
        '{"topics": ' + "[" * 100_000,
        "{" * 100_000,
    ],
)
def test_an_answer_that_isnt_the_json_asked_is_unusable(output):
    with pytest.raises(Unusable) as refused:
        TOPIC_SUGGESTIONS.parse(output)
    assert refused.value.code == "topic_suggestions_unusable"


def test_entries_of_another_shape_are_marked_and_odd_numbers_left_out():
    output = json.dumps(
        {
            "topics": [
                "Climat",
                {"description": "No name"},
                {"name": "Rugby", "keywords": 3},
                {"name": "Santé", "description": None, "keywords": None},
                {"name": "Budget", "belongs": [1, True, 2.5, "x", -1], "not": "2"},
            ]
        }
    )
    assert TOPIC_SUGGESTIONS.parse(output) == [
        None,
        None,
        None,
        SuggestedTopic("Santé", "", "", (), ()),
        SuggestedTopic("Budget", "", "", (1, -1), ()),
    ]


def test_an_empty_list_is_read_as_no_topic():
    assert TOPIC_SUGGESTIONS.parse('{"topics": []}') == []
    assert kept([], headlines(3), []) == []


# What is kept


def test_numbers_become_articles_unknown_repeated_and_two_sided_ones_dropped():
    found = headlines(6)
    [suggestion] = kept([entry(belongs=(1, 9, 2, 2, 0, 3), excluded=(3, 4))], found, [])
    assert suggestion.examples == ((1, True), (2, True), (4, False))


def test_belongs_and_nots_are_capped_and_fields_clipped():
    long = entry(
        name="  Le   " + "n" * 200,
        belongs=range(1, 9),
        excluded=range(9, 14),
        description=" " + "d" * 1_200,
        keywords="k" * 600,
    )
    [suggestion] = kept([long], headlines(20), [])
    assert [i for i, belongs in suggestion.examples if belongs] == [1, 2, 3, 4, 5]
    assert [i for i, belongs in suggestion.examples if not belongs] == [9, 10, 11]
    assert len(suggestion.name) == 100 and suggestion.name.startswith("Le n")
    assert (len(suggestion.description), len(suggestion.keywords)) == (1_000, 500)


def test_an_entry_without_a_belonging_headline_is_dropped():
    entries = [
        entry("Rugby", belongs=(9,)),
        entry("Budget", belongs=(1,), excluded=(1,)),
    ]
    with pytest.raises(Unusable):
        kept(entries, headlines(3), [])
    [only] = kept([*entries, entry("Climat")], headlines(3), [])
    assert only.name == "Climat"


def test_taken_names_are_dropped_case_and_accents_aside():
    entries = [
        entry("ÉCONOMIE"),
        entry("Santé"),
        entry("sante"),  # the same as the one before
        entry("Rugby"),
    ]
    found = kept(entries, headlines(3), ["économie", "Budget"])
    assert [s.name for s in found] == ["Santé", "Rugby"]


def test_an_answer_of_taken_names_only_found_nothing_new():
    assert kept([entry("Climat"), None], headlines(3), ["climat"]) == []
    # Under a taken name but without a headline, it is unusable all the same.
    with pytest.raises(Unusable):
        kept([entry("Climat", belongs=(9,))], headlines(3), ["climat"])


def test_names_lose_control_and_invisible_characters():
    [found] = kept([entry("Cli\u200bmat\u202e\n du\x07 monde")], headlines(3), [])
    assert found.name == "Climat du monde"


def test_entries_all_unusable_are_refused():
    with pytest.raises(Unusable):
        kept([None, entry(" ")], headlines(3), [])


def test_at_most_8_suggestions_are_kept():
    found = kept([entry(f"T{n}") for n in range(12)], headlines(3), [])
    assert [s.name for s in found] == [f"T{n}" for n in range(8)]
    assert found[0] == Suggestion(
        "T0", "Le climat.", "climat, CO2", ((1, True), (2, True), (3, True))
    )


def test_suggested_names_are_the_pending_then_the_last_50_dismissed(run):
    async def body(db, _):
        for n in range(55):
            suggest(db, f"D{n}", "dismissed", days=n + 1)
        suggest(db, "Old", days=3)
        suggest(db, "New", days=1)
        return suggested_names(db, 1)

    names = run(body)
    assert names == ["New", "Old"] + [f"D{n}" for n in range(50)]


def test_suggestions_go_with_their_user_and_forget_a_deleted_topic(run):
    async def body(db, _):
        topic = add_topic(db)
        suggest(db, "Climat")
        db.execute("UPDATE topic_suggestions SET similar_to = ?", (topic,))
        db.execute("DELETE FROM topics WHERE id = ?", (topic,))
        after_topic = db.execute("SELECT similar_to FROM topic_suggestions").fetchall()
        db.execute("DELETE FROM users WHERE id = 1")
        left = db.execute("SELECT count(*) FROM topic_suggestions").fetchone()
        return after_topic, left

    after_topic, left = run(body)
    assert after_topic == [(None,)] and left == (0,)
