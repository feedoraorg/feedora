# SPDX-License-Identifier: AGPL-3.0-only

import json
import time
from datetime import timedelta

import pytest
from articles import NOW

from feedora.core.db import start_database
from feedora.filters import hidden as hidden_module
from feedora.filters.rules import source_filters
from feedora.items.storage import Entry, store_entry
from feedora.items.urls import url_key

# Too old when first seen as Add rule makes it, the first rule a test adds.
TOO_OLD = {
    "id": 1,
    "kind": "max_age",
    "params": {"days": 14},
    "scope": {"kinds": [], "sources": []},
    "enabled": True,
    "hidden": 0,
}


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """Recently hidden counts from a day after the articles were stored."""
    monkeypatch.setattr(hidden_module, "now", lambda: NOW + timedelta(days=1))


@pytest.fixture
def db(tmp_path):
    db = start_database(tmp_path)
    yield db.writer
    db.close()


def add_source(db, kind="rss") -> int:
    [source_id] = db.execute(
        "INSERT INTO sources (kind, url, title, created_at)"
        " VALUES (?, 'https://example.com/feed', 'A source', '2026-11-01T09:00:00Z')"
        " RETURNING id",
        (kind,),
    ).fetchone()
    return source_id


def add_rule(db, kind, params, kinds=(), sources=(), enabled=True) -> int:
    [rule_id] = db.execute(
        "INSERT INTO filter_rules (kind, params_json, scope_json, enabled)"
        " VALUES (?, ?, ?, ?) RETURNING id",
        (
            kind,
            json.dumps(params),
            json.dumps({"kinds": list(kinds), "sources": list(sources)}),
            enabled,
        ),
    ).fetchone()
    return rule_id


_count = 0


def store(db, source_id, title="A post", url=None, age: timedelta | None = None):
    """Stores a new entry through the source's filters; returns the rule that
    hid it, or None."""
    global _count
    _count += 1
    entry = Entry(
        guid=f"g{_count}",
        url=url or f"https://example.com/{_count}",
        title=title,
        published_at=NOW - age if age is not None else None,
    )
    hide = source_filters(db, source_id).hiding_rule
    item_id = store_entry(db, source_id, entry, NOW, hide).item_id
    return hidden(db, item_id)


def hidden(db, item_id):
    rule_id, hidden_at = db.execute(
        "SELECT hidden_by_rule_id, hidden_at FROM items WHERE id = ?", (item_id,)
    ).fetchone()
    assert (rule_id is None) == (hidden_at is None)
    return rule_id


# The rules


def test_too_old_when_first_seen_hides_articles_published_long_before(db):
    source_id = add_source(db)
    add_rule(db, "max_age", {"days": 14})

    assert store(db, source_id, age=timedelta(days=14, minutes=1)) == 1
    assert store(db, source_id, age=timedelta(days=14)) is None
    assert store(db, source_id, age=timedelta(days=-3)) is None  # dated ahead
    assert store(db, source_id) is None  # undated
    [hidden_at] = db.execute(
        "SELECT hidden_at FROM items WHERE hidden_by_rule_id = 1"
    ).fetchone()
    assert hidden_at == "2026-11-01T10:00:00Z"


@pytest.mark.parametrize(
    ("title", "hides"),
    [
        ("We're [Hiring] engineers", True),
        ("Thanks to our #sponsored partner", True),
        ("Who is hiring?", False),  # the keyword has its brackets
        ("New AI model", True),
        ("He said so", False),  # a keyword is a whole word
        ("AI-powered search", True),
        ("Ask HN: what do you use?", True),  # a regex, ignoring case
        ("Asking HN: why", False),
    ],
)
def test_title_terms_are_whole_word_keywords_or_regexes(db, title, hides):
    source_id = add_source(db)
    rule = add_rule(
        db, "title_pattern", {"terms": ["[hiring]", "#sponsored", "ai", "/^ask hn:/"]}
    )

    assert store(db, source_id, title=title) == (rule if hides else None)


@pytest.mark.parametrize(
    ("title", "hides"),
    [
        ("新東京駅が開業", True),  # no spaces to bound a word
        ("京東の新店舗", False),
        ("AI技術の未来", True),
        ("RAID技術の未来", False),
    ],
)
def test_a_title_keyword_is_found_inside_a_sentence_without_spaces(db, title, hides):
    source_id = add_source(db)
    rule = add_rule(db, "title_pattern", {"terms": ["東京", "ai"]})

    assert store(db, source_id, title=title) == (rule if hides else None)


@pytest.mark.parametrize("term", ["Café", "Cafe\u0301", "/^Café/"])
@pytest.mark.parametrize("title", ["Café du matin", "Cafe\u0301 du matin"])
def test_a_title_term_matches_an_accent_however_it_is_stored(db, term, title):
    source_id = add_source(db)
    rule = add_rule(db, "title_pattern", {"terms": [term]})

    assert store(db, source_id, title=title) == rule


@pytest.mark.parametrize(
    ("url", "hides"),
    [
        ("https://youtube.com/watch?v=1", True),
        ("https://www.youtube.com/watch?v=1", True),
        ("https://m.YouTube.com/watch?v=1", True),
        ("http://music.youtube.com:8080/x", True),
        ("https://notyoutube.com/x", False),
        ("https://youtube.com.example.org/x", False),
        ("https://example.com/youtube.com", False),
    ],
)
def test_blocked_domains_cover_their_subdomains(db, url, hides):
    source_id = add_source(db)
    rule = add_rule(db, "domain", {"domains": ["youtube.com"]})

    assert store(db, source_id, url=url) == (rule if hides else None)


def test_a_rule_applies_to_the_kinds_and_sources_of_its_scope(db):
    rss, hn, other_hn = add_source(db), add_source(db, "hn"), add_source(db, "hn")
    for_hn = add_rule(db, "title_pattern", {"terms": ["hn"]}, kinds=["hn"])
    for_rss = add_rule(db, "title_pattern", {"terms": ["rss"]}, sources=[rss])
    either = add_rule(db, "title_pattern", {"terms": ["both"]}, ["hn"], [rss])

    assert store(db, rss, title="hn") is None
    assert store(db, hn, title="hn") == for_hn
    assert store(db, other_hn, title="rss") is None
    assert store(db, rss, title="rss") == for_rss
    assert store(db, rss, title="both") == either
    assert store(db, other_hn, title="both") == either


def test_a_scope_left_with_deleted_sources_matches_nothing(db):
    gone, kept = add_source(db), add_source(db)
    add_rule(db, "title_pattern", {"terms": ["x"]}, sources=[gone])
    db.execute("DELETE FROM sources WHERE id = ?", (gone,))

    assert store(db, kept, title="x") is None


def test_a_disabled_rule_hides_nothing_and_the_first_match_wins(db):
    source_id = add_source(db)
    add_rule(db, "title_pattern", {"terms": ["x"]}, enabled=False)
    second = add_rule(db, "title_pattern", {"terms": ["x"]})
    add_rule(db, "title_pattern", {"terms": ["x"]})

    assert store(db, source_id, title="x") == second


def test_rules_run_only_when_an_article_is_first_stored(db):
    hn, rss = add_source(db, "hn"), add_source(db)
    add_rule(db, "domain", {"domains": ["example.com"]}, kinds=["hn"])
    url = "https://example.com/post"

    assert store(db, rss, url=url) is None
    # Hacker News links the same article: it stays visible.
    assert store(db, hn, url=url) is None
    assert db.execute("SELECT count(*) FROM items").fetchone() == (1,)


# The API


async def send(app, asgi_get, headers, method, path="", body=None):
    reply = await asgi_get(
        app,
        f"/api/filters{path}",
        {**headers, "content-type": "application/json"},
        method=method,
        content=json.dumps(body).encode() if body is not None else b"",
    )
    return reply.status, json.loads(reply.body) if reply.body else None


def test_there_is_no_rule_at_first(run, app, asgi_get):
    async def body(db, headers):
        return await send(app, asgi_get, headers, "GET")

    assert run(body) == (200, [])


def test_a_rule_is_added_with_its_parameters_normalized(run, app, asgi_get):
    async def body(db, headers):
        source_id = add_source(db, "hn")
        added = await send(
            app,
            asgi_get,
            headers,
            "POST",
            body={
                "kind": "domain",
                "params": {
                    "domains": [
                        "www.YouTube.com",
                        "https://youtube.com/watch?v=1",
                        "*.vimeo.com",
                        "bücher.example",
                    ]
                },
                "scope": {"kinds": ["hn", "hn"], "sources": [source_id]},
            },
        )
        return added, await send(app, asgi_get, headers, "GET")

    (status, rule), (_, rules) = run(body)
    assert status == 201
    assert rule == {
        "id": 1,
        "kind": "domain",
        "params": {"domains": ["youtube.com", "vimeo.com", "xn--bcher-kva.example"]},
        "scope": {"kinds": ["hn"], "sources": [1]},
        "enabled": True,
        "hidden": 0,
    }
    assert rules == [rule]


@pytest.mark.parametrize(
    ("rule", "code", "detail"),
    [
        (
            {"kind": "title_pattern", "params": {"terms": ["ok", "/[a-/"]}},
            "invalid_pattern",
            "/[a-/: unterminated character set at position 3",
        ),
        (
            {"kind": "title_pattern", "params": {"terms": ["/^ask hn:/i"]}},
            "pattern_flags",
            "/^ask hn:/i: write it without flags after the last /;"
            " matching already ignores case",
        ),
        (
            {"kind": "domain", "params": {"domains": ["not a domain"]}},
            "invalid_domain",
            "not a domain: not a domain",
        ),
        (
            {"kind": "domain", "params": {"days": 3}},
            "validation_error",
            "body: Value error, params: not those of a domain rule",
        ),
        (
            {"kind": "max_age", "params": {"days": 0}},
            "validation_error",
            None,
        ),
        (
            {
                "kind": "max_age",
                "params": {"days": 3},
                "scope": {"kinds": [], "sources": [9]},
            },
            "validation_error",
            "scope.sources: no source 9",
        ),
    ],
)
def test_a_rule_that_isnt_valid_is_refused(run, app, asgi_get, rule, code, detail):
    async def body(db, headers):
        refused = await send(app, asgi_get, headers, "POST", body=rule)
        return refused, await send(app, asgi_get, headers, "GET")

    (status, problem), (_, rules) = run(body)
    assert (status, problem["code"]) == (422, code)
    if detail:
        assert problem["detail"] == detail
    # The interface's message is general: `said` names what is wrong.
    assert problem["said"]
    assert rules == []


@pytest.mark.timing
def test_a_regex_that_backtracks_too_long_hides_nothing_and_is_reported(db, caplog):
    source_id = add_source(db)
    rule = add_rule(db, "title_pattern", {"terms": ["/(a|aa)+$/"]})

    started = time.monotonic()
    assert store(db, source_id, title="a" * 34 + "!") is None
    # `re` takes seconds on this title, and hours on a longer one.
    assert time.monotonic() - started < 1
    [problem] = [r for r in caplog.records if r.name == "feedora.filters.rules"]
    assert problem.getMessage() == "A filter regex ran out of time"
    assert problem.fields == {"rule": rule, "term": "/(a|aa)+$/"}
    # The rule still hides the titles it matches in time.
    assert store(db, source_id, title="aaa") == rule


@pytest.mark.timing
def test_a_regex_that_ran_out_of_time_is_skipped_for_the_rest_of_the_fetch(db, caplog):
    source_id = add_source(db)
    rule = add_rule(db, "title_pattern", {"terms": ["/(a|aa)+$/", "news"]})
    hide = source_filters(db, source_id).hiding_rule

    def hides(title):
        entry = Entry(guid=title, url=f"https://example.com/{title}", title=title)
        return hide(url_key(entry.url), entry, NOW)

    started = time.monotonic()
    assert [hides("a" * 34 + "!" + str(n)) for n in range(20)] == [None] * 20
    # One time-out, not twenty.
    assert time.monotonic() - started < 1
    assert hides("aaa") is None
    # The rule's other terms still apply.
    assert hides("Weekly news") == rule
    assert len([r for r in caplog.records if r.name == "feedora.filters.rules"]) == 1


@pytest.mark.parametrize(
    ("term", "status"),
    [
        ("/(a+)+$/", 201),
        ("/(a|ab)*/", 201),
        ("/a*a*a*a*b/", 201),
        ("/\\d{4} edition/", 201),
        ("/(?:a{10}){100}/", 201),
        # `regex` writes repeats out: this one would take gigabytes.
        ("/(?:a{100}){100}/", 422),
        ("/(?:a{,100}){1000,}/", 422),
    ],
)
def test_a_regex_is_saved_unless_its_repeat_counts_are_too_large(
    run, app, asgi_get, term, status
):
    async def body(db, headers):
        rule = {"kind": "title_pattern", "params": {"terms": [term]}}
        return await send(app, asgi_get, headers, "POST", body=rule)

    assert run(body)[0] == status


def test_a_rule_is_changed_field_by_field(run, app, asgi_get):
    async def body(db, headers):
        source_id = add_source(db)
        add_rule(db, "max_age", {"days": 14})
        return [
            await send(app, asgi_get, headers, "PATCH", "/1", {"enabled": False}),
            await send(app, asgi_get, headers, "PATCH", "/1", {"params": {"days": 30}}),
            await send(
                app,
                asgi_get,
                headers,
                "PATCH",
                "/1",
                {"scope": {"kinds": ["rss"], "sources": [source_id]}},
            ),
            await send(
                app, asgi_get, headers, "PATCH", "/1", {"params": {"terms": ["x"]}}
            ),
            await send(app, asgi_get, headers, "PATCH", "/7", {"enabled": True}),
        ]

    disabled, longer, scoped, other_kind, missing = run(body)
    assert disabled == (200, {**TOO_OLD, "enabled": False})
    assert longer == (200, {**TOO_OLD, "enabled": False, "params": {"days": 30}})
    assert scoped == (
        200,
        {
            **TOO_OLD,
            "enabled": False,
            "params": {"days": 30},
            "scope": {"kinds": ["rss"], "sources": [1]},
        },
    )
    assert other_kind[0] == 422
    assert other_kind[1]["detail"] == "params: not those of a max_age rule"
    assert missing[0] == 404


def test_a_changed_pattern_is_checked_too(run, app, asgi_get):
    async def body(db, headers):
        add_rule(db, "title_pattern", {"terms": []})
        return await send(
            app, asgi_get, headers, "PATCH", "/1", {"params": {"terms": ["/(/"]}}
        )

    status, problem = run(body)
    assert (status, problem["code"]) == (422, "invalid_pattern")


def test_deleting_a_rule_keeps_or_restores_its_articles(run, app, asgi_get):
    async def body(db, headers):
        source_id = add_source(db)
        add_rule(db, "max_age", {"days": 14})
        old = timedelta(days=30)
        kept = add_rule(db, "title_pattern", {"terms": ["kept"]})
        restored = add_rule(db, "title_pattern", {"terms": ["restored"]})
        store(db, source_id, title="kept")
        store(db, source_id, title="restored")
        store(db, source_id, age=old)  # hidden by Too old when first seen, which stays
        replies = [
            await send(app, asgi_get, headers, "DELETE", f"/{kept}?restore=false"),
            await send(app, asgi_get, headers, "DELETE", f"/{restored}?restore=true"),
            await send(app, asgi_get, headers, "DELETE", f"/{kept}?restore=false"),
        ]
        rows = db.execute(
            "SELECT title, hidden_by_rule_id, hidden_at IS NOT NULL FROM items"
            " ORDER BY id"
        ).fetchall()
        return replies, rows, await send(app, asgi_get, headers, "GET")

    (kept, restored, again), rows, listed = run(body)
    assert kept == restored == (204, None)
    assert again[0] == 404
    assert rows == [
        ("kept", None, 1),  # still hidden, with no rule named
        ("restored", None, 0),
        ("A post", 1, 1),
    ]
    assert listed == (200, [{**TOO_OLD, "hidden": 1}])


def test_restoring_a_rules_articles_keeps_those_another_rule_hides(run, app, asgi_get):
    async def body(db, headers):
        one, other = add_source(db), add_source(db)
        deleted = add_rule(db, "title_pattern", {"terms": ["both", "only", "old"]})
        domain = add_rule(db, "domain", {"domains": ["blocked.example"]}, sources=[one])
        add_rule(db, "title_pattern", {"terms": ["both"]}, enabled=False)
        too_old = add_rule(db, "max_age", {"days": 20})
        blocked = "https://blocked.example/a"
        store(db, one, title="both", url=blocked)
        store(db, one, title="only")
        store(db, other, title="both", url=blocked + "b")  # out of the domain's scope
        store(db, one, title="old", age=timedelta(days=25))
        db.execute("UPDATE items SET hidden_at = '2026-10-20T08:00:00Z'")
        reply = await send(app, asgi_get, headers, "DELETE", f"/{deleted}?restore=true")
        rows = db.execute(
            "SELECT title, hidden_by_rule_id, hidden_at FROM items ORDER BY id"
        ).fetchall()
        return reply, rows, domain, too_old

    reply, rows, domain, too_old = run(body)
    assert reply == (204, None)
    assert rows == [
        ("both", domain, "2026-10-20T08:00:00Z"),  # its hiding time stays
        ("only", None, None),
        ("both", None, None),
        ("old", too_old, "2026-10-20T08:00:00Z"),
    ]


def test_restoring_a_rules_articles_wakes_the_extract_loop(run, app, asgi_get):
    async def body(db, headers):
        source_id = add_source(db)
        kept = add_rule(db, "title_pattern", {"terms": ["kept"]})
        empty = add_rule(db, "title_pattern", {"terms": ["nothing"]})
        restored = add_rule(db, "title_pattern", {"terms": ["restored"]})
        store(db, source_id, title="kept")
        store(db, source_id, title="restored")
        woken = []
        app.state.jobs.wake = woken.append
        await send(app, asgi_get, headers, "DELETE", f"/{kept}?restore=false")
        await send(app, asgi_get, headers, "DELETE", f"/{empty}?restore=true")
        before = list(woken)
        await send(app, asgi_get, headers, "DELETE", f"/{restored}?restore=true")
        return before, woken

    before, woken = run(body)
    assert before == []
    assert woken == ["extract"]


def test_deleting_a_rule_needs_the_choice_for_its_articles(run, app, asgi_get):
    async def body(db, headers):
        return await send(app, asgi_get, headers, "DELETE", "/1")

    status, problem = run(body)
    assert (status, problem["code"]) == (422, "validation_error")


def test_the_rules_need_a_session(run, app, asgi_get):
    async def body(db, headers):
        reply = await asgi_get(app, "/api/filters")
        return reply.status

    assert run(body) == 401
