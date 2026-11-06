import json
from datetime import UTC, datetime, timedelta

import pytest

from feedora.core.db import db_time
from feedora.vitals import routes
from feedora.vitals.routes import p75, purge_vitals

NOW = datetime(2026, 11, 6, 12, tzinfo=UTC)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(routes, "now", lambda: NOW)


async def post(app, asgi_get, headers, body) -> int:
    reply = await asgi_get(
        app,
        "/api/vitals",
        {**headers, "content-type": "application/json"},
        method="POST",
        content=json.dumps(body).encode(),
    )
    return reply.status


def add(db, metric, value, device="phone", at=NOW, page="list"):
    db.execute(
        "INSERT INTO web_vitals (metric, value, device, page, created_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (metric, value, device, page, db_time(at)),
    )


def test_a_page_view_stores_one_row_per_metric_it_measured(run, app, asgi_get):
    async def body(db, headers):
        view = {"page": "article", "device": "phone", "LCP": 1234.5, "CLS": 0.02}
        status = await post(app, asgi_get, headers, view)
        rows = db.execute(
            "SELECT metric, value, device, page, created_at FROM web_vitals"
            " ORDER BY metric"
        ).fetchall()
        return status, rows

    status, rows = run(body)
    assert status == 204
    assert rows == [
        ("CLS", 0.02, "phone", "article", "2026-11-06T12:00:00Z"),
        ("LCP", 1234.5, "phone", "article", "2026-11-06T12:00:00Z"),
    ]


@pytest.mark.parametrize(
    "view",
    [
        {"page": "list", "device": "tablet", "LCP": 1000},
        {"page": "login", "device": "phone", "LCP": 1000},
        {"page": "list", "device": "phone", "LCP": -1},
        {"page": "list", "device": "phone", "INP": 600_001},
        {"page": "list", "device": "phone", "CLS": 101},
        {"page": "list", "device": "phone", "TTFB": 100},
        {"page": "list", "device": "phone", "LCP": "fast"},
    ],
)
def test_a_value_out_of_range_or_an_unknown_field_is_refused(run, app, asgi_get, view):
    async def body(db, headers):
        status = await post(app, asgi_get, headers, view)
        return status, db.execute("SELECT count(*) FROM web_vitals").fetchone()

    assert run(body) == (422, (0,))


def test_a_page_view_needs_a_session_and_feedoras_origin(run, app, asgi_get):
    view = {"page": "list", "device": "phone", "LCP": 1000}

    async def body(db, headers):
        signed_out = await post(app, asgi_get, {"origin": headers["origin"]}, view)
        elsewhere = await post(
            app, asgi_get, {**headers, "origin": "https://evil.example.com"}, view
        )
        return signed_out, elsewhere

    assert run(body) == (401, 403)


def test_the_summary_is_the_p75_per_metric_and_device_over_28_days(run, app, asgi_get):
    async def body(db, headers):
        for value in (400, 100, 300, 200):
            add(db, "LCP", value)
        add(db, "LCP", 9000, at=NOW - timedelta(days=28, seconds=1))
        add(db, "LCP", 800, at=NOW - timedelta(days=28))
        add(db, "LCP", 1500, device="desktop")
        add(db, "CLS", 0.05, device="desktop")
        reply = await asgi_get(app, "/api/vitals", headers)
        return json.loads(reply.body)

    assert run(body) == {
        "vitals": [
            {"metric": "LCP", "device": "phone", "p75": 400},
            {"metric": "LCP", "device": "desktop", "p75": 1500},
            {"metric": "CLS", "device": "desktop", "p75": 0.05},
        ]
    }


@pytest.mark.parametrize(
    ("values", "expected"),
    [([5], 5), ([1, 2], 2), ([1, 2, 3, 4], 3), ([1, 2, 3, 4, 5], 4)],
)
def test_p75_is_the_nearest_rank(values, expected):
    assert p75(values) == expected


def test_the_purge_deletes_what_is_older_than_90_days(run):
    async def body(db, headers):
        add(db, "LCP", 1, at=NOW - timedelta(days=90, seconds=1))
        add(db, "LCP", 2, at=NOW - timedelta(days=90))
        deleted = purge_vitals(db, NOW)
        return deleted, db.execute("SELECT value FROM web_vitals").fetchall()

    assert run(body) == (1, [(2.0,)])
