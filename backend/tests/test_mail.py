# SPDX-License-Identifier: AGPL-3.0-only

"""Mail folders (architecture §7.2, Mail folders): the source kind, a message
as an article, and the folder in the fetch loop. tests/test_imap.py has the
address and the session."""

import asyncio
import imaplib
import ssl
from datetime import UTC, datetime

import pytest

from feedora.core.db import db_time, transaction
from feedora.core.http import BlockedAddress
from feedora.core.secrets import CHANGED_KEY, Secrets, secret_changed_at
from feedora.core.stored import store
from feedora.items.markdown import fragment_text
from feedora.items.urls import url_key
from feedora.sources import mail
from feedora.sources.imap import Message
from feedora.sources.kinds import MailLoginRefused, MailNoFolder, SourceUnreachable
from feedora.sources.mail import Mail, clean_html, message_entry
from feedora.sources.routes import load_sources
from tests.test_fetching import INTERVAL, NOW, Site, add_source, items, source, world
from tests.test_imap import FOLDER, HOST, URL, Server, raw
from tests.test_sources_api import Site as Web
from tests.test_sources_api import app, call, run

__all__ = ["app", "call", "run", "world"]


def public(monkeypatch, *ips: str):
    async def addresses(host: str, port: int) -> list[str]:
        return list(ips or ["203.0.113.5"])

    monkeypatch.setattr(mail, "public_addresses", addresses)


def discover(kind: Mail, url: str = URL):
    return asyncio.run(kind.discover(None, url))  # ty: ignore[invalid-argument-type]


def fetch(kind: Mail, etag: str | None = None, url: str = URL):
    headers = {"If-None-Match": etag} if etag else {}
    return asyncio.run(kind.fetch(None, url, headers))  # ty: ignore[invalid-argument-type]


def test_a_mail_address_is_its_own_url_key():
    assert url_key("mid:issue-1@news.example.com") == "mid:issue-1@news.example.com"
    for bad in ("mid:", "mid:a b"):
        with pytest.raises(ValueError):
            url_key(bad)


# The kind


def test_a_preview_reads_the_newest_messages_without_changing_the_folder(monkeypatch):
    public(monkeypatch)
    server = Server({FOLDER: (7, {uid: raw(uid) for uid in range(1, 31)})})

    feed = discover(Mail(server))

    assert feed.title == "Letters"
    assert [e.title for e in feed.entries][:2] == ["Issue 30", "Issue 29"]
    assert len(feed.entries) == mail.FIRST
    assert server.connected == [(HOST, "203.0.113.5", 993)]
    assert ("EXAMINE", '"News/Letters"') in server.commands
    assert not any(c[0] == "SELECT" or "STORE" in c for c in server.commands)
    fetched = [c[2] for c in server.commands if c[0] == "FETCH"]
    assert all("PEEK" in what or what == "(RFC822.SIZE)" for what in fetched)
    assert server.logged_out == 1


def test_a_message_the_parser_chokes_on_is_skipped_not_the_folder(monkeypatch):
    public(monkeypatch)
    server = Server()
    real = mail.message_entry

    def choke(message, validity, host):
        if message.uid == 2:
            raise ValueError("unreadable")
        return real(message, validity, host)

    monkeypatch.setattr(mail, "message_entry", choke)

    polled = fetch(Mail(server))

    assert polled.feed is not None
    assert [e.title for e in polled.feed.entries] == ["Issue 3", "Issue 1"]
    assert polled.fetched.headers["ETag"] == "imap:7:3"


def test_the_inbox_is_named_after_its_user(monkeypatch):
    public(monkeypatch)
    server = Server({"INBOX": (1, {1: raw(1)})})

    feed = discover(Mail(server), "imaps://reader:app-pass@imap.example.com")

    assert feed.title == "reader inbox"


def test_a_fetch_reads_only_new_messages_and_keeps_its_place(monkeypatch):
    public(monkeypatch)
    server = Server()
    kind = Mail(server)

    first = fetch(kind)
    server.folders[FOLDER][1][4] = raw(4)
    second = fetch(kind, first.fetched.headers["ETag"])
    none_new = fetch(kind, second.fetched.headers["ETag"])

    assert first.fetched.status == 200
    assert first.fetched.headers["ETag"] == "imap:7:3"
    assert first.feed is not None and len(first.feed.entries) == 3
    assert second.fetched.headers["ETag"] == "imap:7:4"
    assert second.feed is not None
    assert [e.title for e in second.feed.entries] == ["Issue 4"]
    # The last message matches `5:*` too, and is not read again.
    assert none_new.fetched.status == 304
    assert none_new.feed is None
    assert none_new.fetched.headers["ETag"] == "imap:7:4"


@pytest.mark.parametrize(
    ("server", "error", "says"),
    [
        (Server(password="other"), MailLoginRefused, "refused the user name"),
        (Server({"INBOX": (1, {})}), MailNoFolder, "No folder News/Letters"),
    ],
)
def test_a_refusal_is_told_without_the_password(monkeypatch, server, error, says):
    public(monkeypatch)

    with pytest.raises(error, match=says) as refused:
        discover(Mail(server))

    assert "app-pass" not in str(refused.value)
    assert server.logged_out == 1


@pytest.mark.parametrize(
    ("raised", "says"),
    [
        (ssl.SSLCertVerificationError("bad certificate"), "no valid TLS certificate"),
        (ConnectionRefusedError(), "didn't answer as a mail server"),
        (TimeoutError(), "didn't answer as a mail server"),
        (imaplib.IMAP4.abort("socket error: EOF"), "didn't answer as a mail server"),
    ],
)
def test_a_server_that_fails_is_unreachable(monkeypatch, raised, says):
    public(monkeypatch)

    def connect(host, ip, port):
        raise raised

    with pytest.raises(SourceUnreachable, match=says):
        discover(Mail(connect))


def test_a_private_server_is_refused_before_connecting(monkeypatch):
    async def blocked(host, port):
        raise BlockedAddress(f"{host} is on a private network")

    monkeypatch.setattr(mail, "public_addresses", blocked)
    server = Server()

    with pytest.raises(SourceUnreachable, match="private network"):
        discover(Mail(server))

    assert server.connected == []


# A message as an article


def entry_of(data: bytes, uid: int = 3):
    received = datetime(2026, 12, 3, 10, tzinfo=UTC)
    return message_entry(
        Message(uid=uid, raw=data, received=received), 7, f"0a1b2c@{HOST}"
    )


def test_a_message_is_an_article_with_its_subject_sender_and_date():
    entry = entry_of(raw(1, html="<p>Hello <b>you</b></p>", Content_Language="fr"))

    assert entry is not None
    assert entry.guid == "issue-1@news.example.com"
    assert entry.url == "mid:issue-1@news.example.com"
    assert entry.title == "Issue 1"
    assert entry.author == "Weekly"
    assert entry.published_at == datetime(2026, 11, 2, 8, tzinfo=UTC)
    assert entry.lang == "fr"
    assert entry.content is not None and "<b>you</b>" in entry.content
    assert url_key(entry.url) == entry.url


def test_a_message_without_id_subject_or_date_still_is_one():
    data = raw(1, message_id=None, subject="", sender="news@example.com", date="")

    entry = entry_of(data)

    assert entry is not None
    assert entry.guid == "uid:7:3:0a1b2c"
    assert entry.url == f"mid:7.3.0a1b2c@{HOST}"
    assert entry.title == entry.author == "news@example.com"
    assert entry.published_at == datetime(2026, 12, 3, 10, tzinfo=UTC)


def test_a_date_past_the_calendars_end_is_when_the_server_got_it():
    entry = entry_of(raw(1, date="Fri, 31 Dec 9999 23:59:59 -0500"))

    assert entry is not None
    assert entry.published_at == datetime(2026, 12, 3, 10, tzinfo=UTC)


def test_an_encoded_subject_is_decoded():
    entry = entry_of(raw(1, subject="Café — l'édition"))

    assert entry is not None and entry.title == "Café — l'édition"


def test_the_html_part_is_preferred_and_plain_text_becomes_paragraphs():
    both = entry_of(raw(1, plain="plain one", html="<p>html one</p>"))
    plain = entry_of(raw(2, plain="First line\n\nSee https://example.com/a <b>"))

    assert both is not None and both.content is not None
    assert "html one" in both.content and "plain one" not in both.content
    assert plain is not None and plain.content is not None
    assert '<a href="https://example.com/a">' in plain.content
    assert "&lt;b&gt;" in plain.content


def test_tracking_pixels_hidden_images_and_attachments_are_removed():
    cleaned = clean_html(
        "<html><head><style>p{}</style><title>x</title></head><body>"
        '<p>Hi</p><img src="https://t.example.com/o.gif" width="1" height="1">'
        '<img src="https://t.example.com/p.gif" style="width:0px;height:0px">'
        '<img src="https://t.example.com/q.gif" style="display: none">'
        '<img src="cid:logo@x">'
        '<img src="https://news.example.com/chart.png" width="600">'
        "<script>alert(1)</script></body></html>"
    )

    assert "t.example.com" not in cleaned
    assert "cid:" not in cleaned
    assert "chart.png" in cleaned
    assert "<style" not in cleaned and "<script" not in cleaned
    assert "<p>Hi</p>" in cleaned


# A newsletter laid out with tables, as most are: an outer one, centered at
# 600 pixels, holding one with two columns of a picture and its paragraph.
LAID_OUT = """<html><body>
<table role="presentation" width="100%"><tr><td align="center">
<table width="600" cellpadding="0"><tbody>
<tr><td><img src="https://news.example.com/logo.png" alt="Weekly Bytes"
  width="200" height="50"></td></tr>
<tr><td><h1>Weekly Bytes #42</h1><p>Hello reader, this week: Rust.</p></td></tr>
<tr><td><table><tr>
  <td width="200"><img src="https://news.example.com/rust.png" alt="Rust"></td>
  <td><h2>The big story</h2><p>Compilers got faster this week.</p></td>
</tr></table></td></tr>
<tr><td><img src="https://news.example.com/sign.png" alt="Signed"> Thanks
  for reading, see you next week.</td></tr>
</tbody></table>
</td></tr></table>
</body></html>"""


def test_a_newsletters_layout_tables_are_unwrapped_and_its_text_kept():
    cleaned = clean_html(LAID_OUT)
    text = fragment_text(cleaned, "mid:issue-42@news.example.com")

    assert "<table" not in cleaned and "<td" not in cleaned
    assert text is not None
    assert "|" not in text
    assert "# Weekly Bytes #42" in text
    assert "## The big story" in text
    assert "![Rust](https://news.example.com/rust.png)" in text
    assert text.index("Hello reader") < text.index("Compilers got faster")
    assert text.index("Compilers got faster") < text.index("Thanks")
    assert "for reading, see you next week." in text


@pytest.mark.parametrize(
    "table",
    [
        # It says so.
        '<table role="presentation"><tr><td>One</td><td>Two</td></tr></table>',
        # One cell a row.
        "<table><tr><td>One</td></tr><tr><td>Two</td></tr></table>",
        # A cell holds a block.
        "<table><tr><td><p>One</p></td><td>Two</td></tr></table>",
    ],
)
def test_a_table_that_only_lays_out_is_unwrapped(table):
    cleaned = clean_html(f"<body>{table}</body>")

    assert "<table" not in cleaned and "<tr" not in cleaned
    assert "One" in cleaned and "Two" in cleaned


def test_a_table_of_data_stays_a_table():
    prices = (
        "<table><tr><th>Plan</th><th>Price</th></tr>"
        "<tr><td>Basic</td><td>$5</td></tr><tr><td>Pro</td><td>$12</td></tr></table>"
    )

    cleaned = clean_html(
        f"<body><table width='600'><tr><td><p>Our prices:</p>{prices}</td></tr></table>"
    )

    assert cleaned.count("<table") == 1
    assert "<td>Basic</td><td>$5</td>" in cleaned


# In the fetch loop


def test_a_mail_folder_is_fetched_by_the_loop_and_a_quiet_one_is_a_304(
    monkeypatch, world
):
    public(monkeypatch)
    server = Server()
    monkeypatch.setattr(mail.MAIL, "_connect", server)
    source_id = add_source(world.db, url=URL, kind="mail")

    world.run(Site({}))
    world.clock.now = NOW + INTERVAL
    world.run(Site({}))

    assert items(world.db) == [
        "mid:issue-1@news.example.com",
        "mid:issue-2@news.example.com",
        "mid:issue-3@news.example.com",
    ]
    stored = source(world.db, source_id)
    assert stored["etag"] == "imap:7:3"
    assert stored["error_count"] == 0
    assert stored["next_fetch_at"] is not None
    assert len(server.connected) == 2
    searches = [c for c in server.commands if c[0] == "SEARCH"]
    assert searches[-1] == ("SEARCH", "UID", "4:*")
    texts = world.db.execute("SELECT count(*) FROM item_texts").fetchone()[0]
    assert texts == 3


@pytest.mark.parametrize(
    "answer",
    [
        ("NO", [b"Try later"]),
        ("OK", [None]),
        imaplib.IMAP4.error("UID command error: BAD"),
    ],
)
def test_a_message_the_server_does_not_give_is_asked_again(monkeypatch, world, answer):
    public(monkeypatch)
    server = Server()
    server.withheld = {2: answer}
    monkeypatch.setattr(mail.MAIL, "_connect", server)
    source_id = add_source(world.db, url=URL, kind="mail", etag="imap:7:1")

    world.run(Site({}))
    assert items(world.db) == ["mid:issue-3@news.example.com"]
    assert source(world.db, source_id)["etag"] == "imap:7:3:2"

    # Still withheld, with nothing new: the place stays.
    world.clock.now += INTERVAL
    world.run(Site({}))
    assert source(world.db, source_id)["etag"] == "imap:7:3:2"
    assert source(world.db, source_id)["error_count"] == 0

    server.withheld = {}
    world.clock.now += INTERVAL
    world.run(Site({}))
    assert items(world.db) == [
        "mid:issue-3@news.example.com",
        "mid:issue-2@news.example.com",
    ]
    assert source(world.db, source_id)["etag"] == "imap:7:3"


def test_a_withheld_message_since_deleted_is_forgotten(monkeypatch):
    public(monkeypatch)
    server = Server()
    del server.folders[FOLDER][1][2]

    polled = fetch(Mail(server), "imap:7:3:2")

    assert polled.fetched.headers["ETag"] == "imap:7:3"


@pytest.mark.parametrize("search", [True, False])
def test_a_server_that_gives_no_new_message_fails_and_keeps_its_place(
    monkeypatch, world, search
):
    public(monkeypatch)
    server = Server()
    server.refuses_search = search
    server.withheld = {} if search else {3: ("NO", [b"Try later"])}
    monkeypatch.setattr(mail.MAIL, "_connect", server)
    source_id = add_source(world.db, url=URL, kind="mail", etag="imap:7:2")

    world.run(Site({}))

    stored = source(world.db, source_id)
    assert (stored["etag"], stored["error_count"]) == ("imap:7:2", 1)


def test_messages_without_an_id_are_told_apart_by_their_folder(monkeypatch, world):
    public(monkeypatch)
    other = URL.replace("News%2FLetters", "Other")
    server = Server(
        {
            FOLDER: (7, {2: raw(22, message_id=None)}),
            "Other": (7, {2: raw(23, message_id=None)}),
        }
    )
    monkeypatch.setattr(mail.MAIL, "_connect", server)
    add_source(world.db, url=URL, kind="mail")
    add_source(world.db, url=other, kind="mail")

    world.run(Site({}))

    titles = [t for [t] in world.db.execute("SELECT title FROM items ORDER BY title")]
    assert titles == ["Issue 22", "Issue 23"]
    # A new password keeps the addresses.
    [entry] = discover(Mail(server), other).entries
    server.password = "new-pass"
    [again] = discover(Mail(server), other.replace("app-pass", "new-pass")).entries
    assert (entry.guid, entry.url) == (again.guid, again.url)
    assert "reader" not in entry.url and "Other" not in entry.url


# The password

FOLDER_URL = "imaps://reader%40example.com@imap.example.com:993/News/Letters"
SECRETS = Secrets(b"a test secret of 32 characters..")


def add_folder(db, **columns) -> int:
    """A mail folder as Add stores it, its password apart from its address."""
    return add_source(
        db,
        url=FOLDER_URL,
        kind="mail",
        password_enc=SECRETS.encrypt("app-pass"),
        **columns,
    )


def test_a_folder_is_read_with_its_stored_password(monkeypatch, world):
    public(monkeypatch)
    server = Server()
    monkeypatch.setattr(mail.MAIL, "_connect", server)
    add_folder(world.db, etag="imap:7:2")
    world.state.secrets = SECRETS

    world.run(Site({}))

    assert items(world.db) == ["mid:issue-3@news.example.com"]


def test_a_source_says_when_its_mail_server_refuses_its_password(monkeypatch, world):
    public(monkeypatch)
    server = Server(password="revoked")
    monkeypatch.setattr(mail.MAIL, "_connect", server)
    source_id = add_folder(world.db)
    world.state.secrets = SECRETS

    def refused() -> bool:
        [shown] = load_sources(world.db, 1, source_id)
        return shown.login_refused

    assert not refused()
    world.run(Site({}))
    assert refused()

    server.password = "app-pass"
    world.db.execute("UPDATE sources SET next_fetch_at = ?", (db_time(NOW),))
    world.run(Site({}))
    assert not refused()


def test_after_a_changed_secret_the_folder_asks_for_its_address(monkeypatch, world):
    public(monkeypatch)
    server = Server()
    monkeypatch.setattr(mail.MAIL, "_connect", server)
    source_id = add_folder(world.db)
    world.state.secrets = Secrets(b"another secret of 32 characters.")

    world.run(Site({}))

    assert source(world.db, source_id)["last_error"] == (
        "Feedora's secret key changed: enter the folder's address again,"
        " with its password"
    )
    assert server.connected == []


def test_an_answer_read_with_a_replaced_password_is_dropped(monkeypatch, world):
    source_id = add_folder(world.db)
    world.state.secrets = SECRETS

    async def replaced_meanwhile(host: str, port: int) -> list[str]:
        world.db.execute(
            "UPDATE sources SET password_enc = ?", (SECRETS.encrypt("new"),)
        )
        raise BlockedAddress(host)

    monkeypatch.setattr(mail, "public_addresses", replaced_meanwhile)
    world.run(Site({}))

    assert source(world.db, source_id)["error_count"] == 0


def test_a_new_password_is_stored_and_ends_the_secret_notice(
    monkeypatch, app, run, call
):
    public(monkeypatch)
    monkeypatch.setattr(mail.MAIL, "_connect", Server(password="new-pass"))

    def notice(db):
        return secret_changed_at(db) is not None

    async def body(db, headers):
        other = Secrets(b"another secret of 32 characters.")
        source_id = add_source(
            db, url=FOLDER_URL, kind="mail", password_enc=other.encrypt("app-pass")
        )
        gone = add_source(
            db,
            url="imaps://you@mail.example.com:993/INBOX",
            kind="mail",
            password_enc=other.encrypt("lost"),
        )
        with transaction(db):
            store(db, CHANGED_KEY, db_time(NOW))
        path = f"/api/sources/{source_id}"
        url = URL.replace("app-pass", "new-pass")
        status, changed = await call(headers, "PATCH", path, {"url": url})
        assert status == 200, changed
        [token] = db.execute(
            "SELECT password_enc FROM sources WHERE id = ?", (source_id,)
        ).fetchone()
        waits = notice(db)
        await call(headers, "DELETE", f"/api/sources/{gone}")
        return changed["url"], app.state.secrets.decrypt(token), waits, notice(db)

    shown, password, waits, after = run(Web({}), body)
    assert shown == "imaps://***@imap.example.com:993/News/Letters"
    assert password == "new-pass"
    assert (waits, after) == (True, False)


# Add source


def test_a_mail_folder_is_previewed_added_and_listed_without_its_password(
    monkeypatch, app, run, call
):
    public(monkeypatch)
    server = Server()
    monkeypatch.setattr(mail.MAIL, "_connect", server)

    async def body(db, headers):
        preview = await call(headers, "POST", "/api/sources/preview", {"url": URL})
        added = await call(headers, "POST", "/api/sources", {"url": URL})
        again = await call(
            headers,
            "POST",
            "/api/sources/preview",
            {"url": URL.replace("app-pass", "new-pass")},
        )
        listed = await call(headers, "GET", "/api/sources")
        [stored] = db.execute("SELECT kind, url, password_enc FROM sources").fetchall()
        return preview, added, again, listed, stored

    preview, added, again, listed, stored = run(Web({}), body)
    status, shown = preview
    assert status == 200, shown
    assert shown["source"]["kind"] == "mail"
    assert shown["source"]["title"] == "Letters"
    assert [h["title"] for h in shown["source"]["headlines"]] == [
        "Issue 3",
        "Issue 2",
        "Issue 1",
    ]
    status, source = added
    assert status == 201, source
    assert (source["kind"], source["text_choice"]) == ("mail", False)
    assert source["url"] == "imaps://***@imap.example.com:993/News/Letters"
    # The password is encrypted, apart from the address.
    assert stored[:2] == ("mail", FOLDER_URL)
    assert app.state.secrets.decrypt(stored[2]) == "app-pass"
    # The same folder with another password is the same source.
    assert again[0] == 409
    assert again[1]["code"] == "source_exists"
    assert "app-pass" not in str(listed[1])


@pytest.mark.parametrize(
    ("server", "code"),
    [
        (Server(password="other"), "mail_login_refused"),
        (Server({"INBOX": (1, {})}), "mail_no_folder"),
    ],
)
def test_a_refused_login_or_a_missing_folder_has_its_own_code(
    monkeypatch, run, call, server, code
):
    public(monkeypatch)
    monkeypatch.setattr(mail.MAIL, "_connect", server)

    async def body(db, headers):
        return await call(headers, "POST", "/api/sources/preview", {"url": URL})

    status, problem = run(Web({}), body)

    assert status == 422
    assert problem["code"] == code
    assert "app-pass" not in str(problem)


def test_an_email_without_text_is_never_fetched_as_a_page(monkeypatch, run, call):
    public(monkeypatch)
    empty = raw(1, html=" ")
    server = Server({FOLDER: (7, {1: empty})})
    monkeypatch.setattr(mail.MAIL, "_connect", server)
    web = Web({})

    async def body(db, headers):
        await call(headers, "POST", "/api/sources", {"url": URL})
        for _ in range(50):
            await asyncio.sleep(0.05)
            row = db.execute("SELECT url, content_from FROM items").fetchone()
            if row is not None and row[1] is not None:
                return row
        return db.execute("SELECT url, content_from FROM items").fetchone()

    url, content_from = run(web, body)
    assert content_from == "none"
    assert url == "mid:issue-1@news.example.com"
    assert web.asked == []
