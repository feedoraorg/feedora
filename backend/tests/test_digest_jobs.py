# SPDX-License-Identifier: AGPL-3.0-only

import asyncio
import json

from test_digests import get, news, post, set_up_model, writer
from test_summaries import events

from feedora.core.sse import event
from feedora.digests.jobs import STOPPED, Choice, DigestJobs, Draft, draft_event


def held(gate: asyncio.Event):
    """The writer's model, whose answers wait for `gate`."""
    answer = writer()

    async def handler(request):
        await gate.wait()
        return answer(request)

    return handler


async def follow(app, asgi_get, headers):
    reply = await asgi_get(app, "/api/digests/writing", headers)
    if reply.status != 200:
        return reply.status, json.loads(reply.body)
    return reply.status, events(reply.body)


async def started(app, asgi_get, headers):
    """Starts a digest whose client then leaves, once it is being written."""
    client = asyncio.ensure_future(post(app, asgi_get, headers))
    while app.state.digest_jobs.running(1) is None:
        await asyncio.sleep(0.01)
    client.cancel()
    await asyncio.gather(client, return_exceptions=True)


def test_a_digest_goes_on_when_its_page_leaves_and_a_page_joins_it(app, run, asgi_get):
    async def body(db, headers):
        news(db)
        gate = asyncio.Event()
        set_up_model(app, held(gate))
        await started(app, asgi_get, headers)
        status = await get(app, asgi_get, headers, "/api/status")
        gate.set()
        joined = await follow(app, asgi_get, headers)
        # Ended: joined again, its events come again, the outcome last.
        again = await follow(app, asgi_get, headers)
        stored = db.execute("SELECT count(*) FROM digests").fetchone()
        after = await get(app, asgi_get, headers, "/api/status")
        return status, joined, again, stored, after

    status, joined, again, stored, after = run(body)
    assert status[1]["writing_digest"] == {"view": "stream", "id": None, "job": ""}
    assert joined[0] == 200 and joined == again
    names = [name for name, _ in joined[1]]
    assert names[0] == "delta" and names[-1] == "done"
    text = "".join(data["text"] for name, data in joined[1] if name == "delta")
    assert text.startswith("Une journée chargée.")
    assert stored == (1,)
    assert after[1]["writing_digest"] is None


def test_stop_ends_the_digest_being_written_and_stores_nothing(app, run, asgi_get):
    async def body(db, headers):
        news(db)
        gate = asyncio.Event()
        set_up_model(app, held(gate))
        await started(app, asgi_get, headers)
        stop = await asgi_get(app, "/api/digests/writing", headers, method="DELETE")
        joined = await follow(app, asgi_get, headers)
        # Once ended, Stop changes nothing.
        again = await asgi_get(app, "/api/digests/writing", headers, method="DELETE")
        stored = db.execute("SELECT count(*) FROM digests").fetchone()
        return stop.status, joined, again.status, stored

    stop, joined, again, stored = run(body)
    assert (stop, again) == (204, 204)
    assert joined == (
        200,
        [("error", {"code": "digest_stopped", "detail": "The digest was stopped."})],
    )
    assert stored == (0,)


def test_a_late_stop_leaves_the_next_digest_alone(app, run, asgi_get):
    async def body(db, headers):
        news(db)
        gate = asyncio.Event()
        gate.set()
        set_up_model(app, held(gate))
        first = await post(app, asgi_get, headers, job="first")
        gate.clear()
        second = asyncio.ensure_future(post(app, asgi_get, headers, job="second"))
        while app.state.digest_jobs.running(1) is None:
            await asyncio.sleep(0.01)
        path = "/api/digests/writing?job="
        late = await asgi_get(app, path + "first", headers, method="DELETE")
        rejoined = await asgi_get(app, path + "first", headers)
        status = await get(app, asgi_get, headers, "/api/status")
        await asgi_get(app, path + "second", headers, method="DELETE")
        return first[1][-1][0], late.status, rejoined.status, status[1], await second

    first, late, rejoined, status, second = run(body)
    assert (first, late, rejoined) == ("done", 204, 409)
    assert status["writing_digest"] == {"view": "stream", "id": None, "job": "second"}
    assert second[1][-1][1]["code"] == "digest_stopped"


def test_one_digest_is_written_at_a_time(app, run, asgi_get):
    async def body(db, headers):
        news(db)
        gate = asyncio.Event()
        set_up_model(app, held(gate))
        await started(app, asgi_get, headers)
        second = await post(app, asgi_get, headers)
        gate.set()
        await follow(app, asgi_get, headers)
        third = await post(app, asgi_get, headers)
        return second, third

    second, third = run(body)
    assert (second[0], second[1]["code"]) == (409, "digest_writing")
    # The first ended: the next one is written.
    assert third[0] == 200 and third[1][-1][0] == "done"


def test_without_a_digest_written_there_is_nothing_to_join(app, run, asgi_get):
    async def body(db, headers):
        return await follow(app, asgi_get, headers)

    status, problem = run(body)
    assert (status, problem["code"]) == (404, "not_found")


def test_feedora_stopping_cancels_the_digest_being_written(app, run, asgi_get):
    async def body(db, headers):
        news(db)
        gate = asyncio.Event()
        set_up_model(app, held(gate))
        await started(app, asgi_get, headers)
        job = app.state.digest_jobs.last(1)
        await app.state.digest_jobs.close()
        stored = db.execute("SELECT count(*) FROM digests").fetchone()
        return job.ended, stored

    assert run(body) == (True, (0,))


def test_a_digest_stopped_as_it_starts_ends_stopped(run):
    async def body(db, headers):
        async def writing():
            yield "never"

        jobs = DigestJobs()
        job = jobs.start(1, Choice("stream", None), writing())
        # In the same step: before its task first runs.
        jobs.stop(1)
        followed = [text async for text in job.follow()]
        return followed, jobs.running(1)

    followed, running = run(body)
    assert followed == [event("error", STOPPED)] and running is None


def test_a_stopped_digest_is_no_longer_written_while_its_calls_end(run):
    async def body(db, headers):
        ending = asyncio.Event()

        async def writing():
            try:
                yield event("delta", {"text": "Une"})
                await asyncio.Event().wait()
            finally:
                # A model's stream, closed slowly.
                await ending.wait()

        jobs = DigestJobs()
        job = jobs.start(1, Choice("stream", None), writing())
        await asyncio.sleep(0)
        jobs.stop(1)
        # The status says so at once: a page doesn't join it again.
        during = jobs.running(1), job.ended
        ending.set()
        followed = [text async for text in job.follow()]
        return during, followed[-1]

    during, last = run(body)
    assert during == (None, False) and last == event("error", STOPPED)


def test_a_page_that_joins_gets_the_parts_sent_then_the_draft(run):
    async def body(db, headers):
        going = asyncio.Event()

        async def writing():
            yield event("delta", {"text": "Une "})
            yield Draft("journée")
            yield Draft("journée chargée")
            await going.wait()
            yield event("delta", {"text": "journée chargée."})

        jobs = DigestJobs()
        job = jobs.start(1, Choice("stream", None), writing())
        await asyncio.sleep(0)
        joined = job.follow()
        first = [await anext(joined), await anext(joined)]
        going.set()
        rest = [text async for text in joined]
        return first, rest

    first, rest = run(body)
    # The sent parts, then the latest draft whole; the draft ends with the
    # next part.
    assert first == [
        event("delta", {"text": "Une "}),
        event("draft", {"keep": 0, "text": "journée chargée"}),
    ]
    assert rest == [event("delta", {"text": "journée chargée."})]


def test_a_draft_keeps_what_the_page_shows_in_its_own_units():
    assert draft_event("Un 🎉 jour", "Un 🎉 journal") == event(
        "draft", {"keep": 10, "text": "nal"}
    )
    assert draft_event("Titre", "Texte") == event("draft", {"keep": 1, "text": "exte"})


def test_a_stream_asks_a_proxy_in_front_not_to_buffer_it(app, run, asgi_get):
    async def body(db, headers):
        news(db)
        set_up_model(app, writer())
        await post(app, asgi_get, headers)
        return await asgi_get(app, "/api/digests/writing", headers)

    reply = run(body)
    assert reply.status == 200 and reply.headers.get("x-accel-buffering") == "no"
