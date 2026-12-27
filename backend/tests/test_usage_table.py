# SPDX-License-Identifier: AGPL-3.0-only

import json
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from feedora.ai.usage import monthly_usage, prompt_versions
from feedora.core.db import db_time, transaction
from feedora.prompts import prompt_hash

PARIS = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 11, 11, 9, 0, tzinfo=UTC)
KINDS = ["text", "chat", "discovery", "speech"]


def record(db, task, at, tokens_in=100, tokens_out=10, cost=None):
    with transaction(db):
        db.execute(
            "INSERT INTO llm_usage (task, model, tokens_in, tokens_out, cost,"
            " created_at) VALUES (?, 'm', ?, ?, ?, ?)",
            (task, tokens_in, tokens_out, cost, db_time(at)),
        )


def zero(kind):
    return {
        "kind": kind,
        "calls": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "cost": None,
        "uncosted_calls": 0,
    }


def test_six_months_of_every_model_setting_newest_first_with_zeros(run):
    async def body(db, headers):
        return monthly_usage(db, PARIS, NOW)

    months = run(body).model_dump()["months"]
    assert [m["month"] for m in months] == [
        "2026-11",
        "2026-10",
        "2026-09",
        "2026-08",
        "2026-07",
        "2026-06",
    ]
    assert all(m["models"] == [zero(kind) for kind in KINDS] for m in months)


def test_calls_add_up_per_model_setting_and_month_in_the_app_zone(run):
    async def body(db, headers):
        record(db, "summary", datetime(2026, 11, 2, tzinfo=UTC), 1_000, 100, 0.002)
        record(db, "summary", datetime(2026, 11, 3, tzinfo=UTC), 500, 50, None)
        record(db, "chat", datetime(2026, 11, 4, tzinfo=UTC), 2_000, 300, 0.01)
        # 23:30 UTC on Oct 31 is already November in Paris.
        record(db, "chat", datetime(2026, 10, 31, 23, 30, tzinfo=UTC), 10, 1, 0.5)
        record(db, "discussion_summary", datetime(2026, 10, 15, tzinfo=UTC))
        # Before the six months, and a task no longer listed: left out.
        record(db, "summary", datetime(2026, 5, 31, 12, tzinfo=UTC), cost=9.0)
        record(db, "retired_task", datetime(2026, 11, 5, tzinfo=UTC), cost=9.0)
        return monthly_usage(db, PARIS, NOW)

    months = {m["month"]: m["models"] for m in run(body).model_dump()["months"]}
    assert months["2026-11"] == [
        {
            "kind": "text",
            "calls": 2,
            "tokens_in": 1_500,
            "tokens_out": 150,
            "cost": 0.002,
            "uncosted_calls": 1,
        },
        {
            "kind": "chat",
            "calls": 2,
            "tokens_in": 2_010,
            "tokens_out": 301,
            "cost": 0.51,
            "uncosted_calls": 0,
        },
        zero("discovery"),
        zero("speech"),
    ]
    assert months["2026-10"][0] == {
        "kind": "text",
        "calls": 1,
        "tokens_in": 100,
        "tokens_out": 10,
        "cost": None,
        "uncosted_calls": 1,
    }
    assert months["2026-06"] == [zero(kind) for kind in KINDS]


def test_both_summaries_add_up_under_text_generation(run):
    async def body(db, headers):
        record(db, "summary", datetime(2026, 11, 2, tzinfo=UTC), 1_000, 100, 0.25)
        record(db, "discussion_summary", datetime(2026, 11, 3, tzinfo=UTC), 400, 40)
        record(db, "discussion_summary", datetime(2026, 11, 4, tzinfo=UTC), cost=0.5)
        return monthly_usage(db, PARIS, NOW)

    text, chat, *_ = run(body).model_dump()["months"][0]["models"]
    assert text == {
        "kind": "text",
        "calls": 3,
        "tokens_in": 1_500,
        "tokens_out": 150,
        "cost": 0.75,
        "uncosted_calls": 1,
    }
    assert chat == zero("chat")


def test_an_older_audio_script_s_brief_call_still_counts_under_text(run):
    async def body(db, headers):
        record(db, "audio_briefs", datetime(2026, 11, 2, tzinfo=UTC), cost=0.01)
        return monthly_usage(db, PARIS, NOW)

    text, *_ = run(body).months[0].models
    assert (text.calls, text.cost) == (1, 0.01)


def test_chat_counts_under_chat_even_when_it_is_same_as_text(run):
    async def body(db, headers):
        # No chat model row: chat runs on Text generation's model.
        record(db, "chat", datetime(2026, 11, 2, tzinfo=UTC), cost=0.25)
        return monthly_usage(db, PARIS, NOW)

    text, chat, *_ = run(body).months[0].models
    assert (text.calls, chat.calls, chat.cost) == (0, 1, 0.25)


def test_the_usage_route_answers_the_table(run, app, asgi_get):
    async def body(db, headers):
        record(db, "chat", datetime.now(UTC), cost=0.25)
        reply = await asgi_get(app, "/api/ai/usage", headers)
        anonymous = await asgi_get(app, "/api/ai/usage")
        return reply.status, json.loads(reply.body), anonymous.status

    status, answer, anonymous = run(body)
    assert status == 200
    [chat] = [m for m in answer["months"][0]["models"] if m["kind"] == "chat"]
    assert (chat["calls"], chat["cost"]) == (1, 0.25)
    assert anonymous == 401


def test_prompt_versions_follow_each_model_s_extra_instructions(run, app, asgi_get):
    async def body(db, headers):
        with transaction(db):
            [provider] = db.execute(
                "INSERT INTO providers (name, base_url) VALUES ('A', 'https://a.example')"
                " RETURNING id"
            ).fetchone()
            db.execute(
                "INSERT INTO ai_models (kind, provider_id, model, extra_instructions)"
                " VALUES ('text', ?, 'm', 'Be brief.')",
                (provider,),
            )
        reply = await asgi_get(app, "/api/system", headers)
        return prompt_versions(db), json.loads(reply.body)["prompts"]

    versions, shown = run(body)
    assert [v.model_dump() for v in versions] == [
        {"task": "summary", "hash": prompt_hash("summary", "Be brief.")},
        {
            "task": "discussion_summary",
            "hash": prompt_hash("discussion_summary", "Be brief."),
        },
        # Chat with no provider of its own runs on Text generation's.
        {"task": "chat", "hash": prompt_hash("chat", "Be brief.")},
        *(
            {"task": task, "hash": prompt_hash(task, "Be brief.")}
            for task in (
                "digest_opening",
                "digest_sections",
                "digest_briefs",
                "digest_themes",
            )
        ),
        *(
            {"task": task, "hash": prompt_hash(task, "Be brief.")}
            for task in ("audio_sections", "audio_frame", "audio_overview")
        ),
        {
            "task": "topic_suggestions",
            "hash": prompt_hash("topic_suggestions", "Be brief."),
        },
        # So does Feed discovery.
        {"task": "feed_discovery", "hash": prompt_hash("feed_discovery", "Be brief.")},
        {"task": "translation", "hash": prompt_hash("translation", "Be brief.")},
    ]
    assert shown == [v.model_dump() for v in versions]


def test_the_oldest_month_starts_at_midnight_in_the_app_zone(run):
    async def body(db, headers):
        # June 1 00:00 in Paris is May 31 22:00 UTC.
        record(db, "summary", datetime(2026, 5, 31, 21, 59, 59, tzinfo=UTC))
        record(db, "summary", datetime(2026, 5, 31, 22, 0, tzinfo=UTC))
        return monthly_usage(db, PARIS, NOW)

    [june] = [m for m in run(body).months if m.month == "2026-06"]
    assert june.models[0].calls == 1


def test_the_months_cross_the_year_boundary(run):
    async def body(db, headers):
        return monthly_usage(db, PARIS, datetime(2027, 2, 10, tzinfo=UTC))

    assert [m.month for m in run(body).months] == [
        "2027-02",
        "2027-01",
        "2026-12",
        "2026-11",
        "2026-10",
        "2026-09",
    ]


def test_a_free_model_costs_zero_not_unknown(run):
    async def body(db, headers):
        record(db, "chat", datetime(2026, 11, 2, tzinfo=UTC), cost=0.0)
        return monthly_usage(db, PARIS, NOW)

    chat = run(body).months[0].models[1]
    assert (chat.calls, chat.cost, chat.uncosted_calls) == (1, 0.0, 0)


def test_chat_s_own_model_gives_its_own_prompt_version(run):
    async def body(db, headers):
        with transaction(db):
            [provider] = db.execute(
                "INSERT INTO providers (name, base_url) VALUES ('A', 'https://a.example')"
                " RETURNING id"
            ).fetchone()
            db.executemany(
                "INSERT INTO ai_models (kind, provider_id, model, extra_instructions)"
                " VALUES (?, ?, 'm', ?)",
                [("text", provider, "Be brief."), ("chat", provider, "Be kind.")],
            )
        return prompt_versions(db)

    versions = {v.task: v.hash for v in run(body)}
    assert versions["chat"] == prompt_hash("chat", "Be kind.")
    assert versions["summary"] == prompt_hash("summary", "Be brief.")


def test_speech_counts_its_characters_under_speech(run):
    async def body(db, headers):
        record(db, "speech", datetime(2026, 11, 2, tzinfo=UTC), 150, 0, 0.0045)
        return monthly_usage(db, PARIS, NOW)

    *_, speech = run(body).model_dump()["months"][0]["models"]
    assert speech == {
        "kind": "speech",
        "calls": 1,
        "tokens_in": 150,
        "tokens_out": 0,
        "cost": 0.0045,
        "uncosted_calls": 0,
    }
