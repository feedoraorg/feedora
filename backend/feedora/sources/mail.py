# SPDX-License-Identifier: AGPL-3.0-only

"""Mail folders: each email in a folder of a mailbox is an article
(architecture §7.2, Mail folders). The folder is read by `imap`; what was read
is the source's validator, kept in its `etag` column as
`imap:<UIDVALIDITY>:<last UID>`, so the fetch loop treats a folder with no new
message as a 304. The messages are parsed on the parsing thread. The password
is stored apart from the address, encrypted, and put back only for a fetch.
"""

import asyncio
import email
import email.policy
import imaplib
import logging
import re
import sqlite3
import ssl
from collections.abc import Mapping
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from urllib.parse import quote

import httpx2
from cryptography.fernet import InvalidToken
from lxml import html as lxml_html

from feedora.core.db import transaction
from feedora.core.http import (
    BlockedAddress,
    Fetched,
    Fetcher,
    FetchError,
    public_addresses,
)
from feedora.core.secrets import Secrets
from feedora.core.threads import on_parsing_thread
from feedora.items.storage import Entry, primary_subtag
from feedora.items.urls import MAIL_SCHEME
from feedora.sources.imap import (
    FIRST,
    Address,
    Connect,
    LoginRefused,
    MailError,
    Message,
    NoFolder,
    Pinned,
    Read,
    address_of,
    folder_url,
    read_folder,
    with_password,
)
from feedora.sources.kinds import (
    Feed,
    FeedLink,
    Kind,
    MailLoginRefused,
    MailNoFolder,
    Polled,
    SourceKind,
    SourceUnreachable,
    UnsupportedUrl,
)
from feedora.sources.text import description_html

# An image this size or less, in either dimension, is a tracking pixel.
PIXEL = 2
log = logging.getLogger(__name__)
_STATE = re.compile(r"imap:([0-9]+):([0-9]+)")


def messages_feed(url: str, address: Address, read: Read) -> Feed:
    """The folder as a feed, on the parsing thread, newest first as a feed
    lists them."""
    entries = []
    for message in reversed(read.messages):
        try:
            entry = message_entry(message, read.validity, address.host)
        except Exception as error:
            # One message the parser chokes on must not hold the folder back:
            # its UID counts as read like the others'.
            log.warning(
                "Mail message skipped",
                exc_info=error,
                extra={"fields": {"uid": message.uid}},
            )
            continue
        if entry is not None:
            entries.append(entry)
    return Feed(url=url, title=_title(address), entries=tuple(entries))


def _title(address: Address) -> str:
    if address.folder.upper() == "INBOX":
        return f"{address.user} inbox"
    return re.split(r"[/.]", address.folder)[-1] or address.folder


def message_entry(message: Message, validity: int, host: str) -> Entry | None:
    """A message as an article: its subject, sender, date and text."""
    try:
        parsed = email.message_from_bytes(message.raw, policy=email.policy.default)
    except Exception:  # A message the parser can't take is skipped.
        return None
    assert isinstance(parsed, EmailMessage)
    message_id = _header(parsed, "Message-ID").strip().strip("<>").strip()
    if message_id and not any(c.isspace() for c in message_id):
        guid = message_id
        url = f"{MAIL_SCHEME}{quote(message_id, safe='@!$&()*+,;=:.-_~')}"
    else:
        guid = f"uid:{validity}:{message.uid}"
        url = f"{MAIL_SCHEME}{validity}.{message.uid}@{host}"
    name, sender = parseaddr(_header(parsed, "From"))
    author = name.strip() or sender.strip() or None
    title = " ".join(_header(parsed, "Subject").split()) or author or "(no subject)"
    return Entry(
        guid=guid,
        url=url,
        title=title,
        author=author,
        published_at=_date(_header(parsed, "Date")) or message.received,
        content=_content(parsed),
        lang=primary_subtag(_header(parsed, "Content-Language").split(",")[0]),
    )


def _header(message: EmailMessage, name: str) -> str:
    try:
        value = message.get(name)
    except Exception:  # A header the parser can't decode.
        return ""
    return str(value) if value is not None else ""


def _date(value: str) -> datetime | None:
    """In UTC; None for a date it can't hold, at either end of the calendar."""
    try:
        at = parsedate_to_datetime(value)
        return at.astimezone(UTC) if at.tzinfo else at.replace(tzinfo=UTC)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None


def _content(message: EmailMessage) -> str | None:
    body = message.get_body(("html", "plain"))
    if body is None:
        return None
    try:
        text = body.get_content()
    except Exception:  # An unknown charset or a broken encoding.
        payload = body.get_payload(decode=True)
        if not isinstance(payload, bytes):
            return None
        text = payload.decode("utf-8", "replace")
    if not isinstance(text, str) or not text.strip():
        return None
    if body.get_content_subtype() == "html":
        return clean_html(text)
    return description_html(text)


def clean_html(text: str) -> str:
    """An email's HTML without what it holds for the sender's eyes only: its
    tracking pixels, images it hides, and `cid:` images, its attachments,
    which no server serves."""
    try:
        tree = lxml_html.document_fromstring(text)
    except Exception:  # lxml refuses an empty or unreadable document.
        return text
    for image in list(tree.iter("img")):
        if _hidden(image):
            image.drop_tree()
    for element in list(tree.iter("style", "script", "head")):
        element.drop_tree()
    # Innermost first: a table inside a cell is decided before the cell's own.
    for table in reversed(list(tree.iter("table"))):
        if _layout(table):
            _unwrap(table)
    body = tree.find("body")
    root = body if body is not None else tree
    inner = "".join(lxml_html.tostring(child, encoding="unicode") for child in root)
    return (root.text or "") + inner


# What a newsletter puts in the cells of a table that only lays it out.
_BLOCKS = frozenset(
    {"p", "div", "blockquote", "pre", "ul", "ol", "table", "img"}
    | {f"h{level}" for level in range(1, 7)}
)
# The blocks a paragraph can't hold: a picture can be in one.
_TEXT_BLOCKS = _BLOCKS - {"img"}


def _own(table: lxml_html.HtmlElement, tag: str) -> list[lxml_html.HtmlElement]:
    """The table's rows or cells, not those of a table inside it."""
    return [
        element
        for element in table.iter(*tag.split())
        if next(element.iterancestors("table"), None) is table
    ]


def _layout(table: lxml_html.HtmlElement) -> bool:
    """A table that lays a newsletter out, not one of data: it says so, a
    cell holds a block, or no row has two cells."""
    if (table.get("role") or "").strip().lower() == "presentation":
        return True
    if any(_holds_blocks(cell) for cell in _own(table, "td th")):
        return True
    return all(len(list(row.iterchildren("td", "th"))) < 2 for row in _own(table, "tr"))


def _holds_blocks(
    cell: lxml_html.HtmlElement, blocks: frozenset[str] = _BLOCKS
) -> bool:
    return any(
        isinstance(child.tag, str) and child.tag in blocks
        for child in cell.iterdescendants()
    )


def _unwrap(table: lxml_html.HtmlElement) -> None:
    """The table's content kept in order: a cell of blocks a `div`, one of
    text and pictures a paragraph (extraction leaves out text loose in a
    `div`)."""
    for cell in _own(table, "td th"):
        cell.tag = "div" if _holds_blocks(cell, _TEXT_BLOCKS) else "p"
        cell.attrib.clear()
    for element in _own(table, "tr thead tbody tfoot caption"):
        element.drop_tag()
    table.drop_tag()


_DIMENSION = re.compile(r"(?:^|;)\s*(width|height)\s*:\s*([0-9.]+)\s*px", re.I)
_DISPLAY_NONE = re.compile(r"(?:^|;)\s*display\s*:\s*none", re.I)


def _hidden(image: lxml_html.HtmlElement) -> bool:
    if (image.get("src") or "").strip().lower().startswith("cid:"):
        return True
    style = image.get("style") or ""
    if _DISPLAY_NONE.search(style):
        return True
    sizes = [image.get("width"), image.get("height")]
    sizes += [value for _, value in _DIMENSION.findall(style)]
    for size in sizes:
        try:
            if (
                size is not None
                and float(str(size).strip().removesuffix("px")) <= PIXEL
            ):
                return True
        except ValueError:
            continue
    return False


def _state(headers: Mapping[str, str] | None) -> tuple[int, int] | None:
    match = _STATE.fullmatch((headers or {}).get("If-None-Match", ""))
    return (int(match[1]), int(match[2])) if match else None


class Mail:
    name: Kind = "mail"
    default_icon = "mail"
    site_icons = False
    home: str | None = None
    # An email's text is its own: no page is fetched for it.
    posts_own_text = True
    text_choice = False
    site = "mail"
    enabled = True

    def __init__(self, connect: Connect = Pinned) -> None:
        self._connect = connect

    def accepts(self, url: str) -> bool:
        return url[:6].lower() in ("imaps:", "imap:/")

    async def _read(
        self, url: str, after: tuple[int, int] | None
    ) -> tuple[Address, Read]:
        address = address_of(url)
        try:
            ips = await public_addresses(address.host, address.port)
        except BlockedAddress as error:
            raise SourceUnreachable(str(error)) from error
        except FetchError as error:
            raise SourceUnreachable(str(error)) from error
        try:
            read = await asyncio.to_thread(
                read_folder, address, ips[0], after, FIRST, self._connect
            )
        except LoginRefused as error:
            raise MailLoginRefused(
                "The mail server refused the user name or password"
            ) from error
        except NoFolder as error:
            raise MailNoFolder(f"No folder {address.folder} in this mailbox") from error
        except ssl.SSLError as error:
            raise SourceUnreachable(
                f"{address.host} gave no valid TLS certificate"
            ) from error
        except (OSError, imaplib.IMAP4.error, MailError) as error:
            raise SourceUnreachable(
                f"{address.host} didn't answer as a mail server"
            ) from error
        return address, read

    async def discover(self, fetcher: Fetcher, url: str) -> Feed | list[FeedLink]:
        address, read = await self._read(url, None)
        return await on_parsing_thread(messages_feed, url, address, read)

    async def fetch(
        self,
        fetcher: Fetcher,
        url: str,
        headers: Mapping[str, str] | None = None,
        as_browser: bool = False,
    ) -> Polled:
        after = _state(headers)
        address, read = await self._read(url, after)
        state = f"imap:{read.validity}:{read.last_uid}"
        if after == (read.validity, read.last_uid):
            fetched = Fetched(url, 304, httpx2.Headers({"ETag": state}), b"")
            return Polled(fetched=fetched, feed=None)
        fetched = Fetched(url, 200, httpx2.Headers({"ETag": state}), b"")
        feed = await on_parsing_thread(messages_feed, url, address, read)
        return Polled(fetched=fetched, feed=feed)

    def source_key(self, url: str) -> str:
        return folder_url(url)


MAIL = Mail()


def stored_address(
    kind: SourceKind, url: str, secrets: Secrets
) -> tuple[str, bytes | None]:
    """What `sources.url` and `password_enc` hold for a source: a mail folder's
    password is encrypted and out of its address, any other URL is as it is."""
    if kind.name != MAIL.name:
        return url, None
    return folder_url(url), secrets.encrypt(address_of(url).password)


def full_address(url: str, password_enc: bytes | None, secrets: Secrets) -> str:
    """The URL to fetch for a stored source. Raises MailLoginRefused when the
    password was encrypted with a secret since replaced."""
    if password_enc is None:
        return url
    try:
        return with_password(url, secrets.decrypt(password_enc))
    except InvalidToken as error:
        raise MailLoginRefused(
            "Feedora's secret key changed: enter the folder's address again,"
            " with its password"
        ) from error


def encrypt_passwords(db: sqlite3.Connection, secrets: Secrets) -> None:
    """Startup: moves the password of each mail folder added before migration
    0083 out of its address, leaving no trace of it in the database's file."""
    rows = db.execute(
        "SELECT id, url FROM sources WHERE kind = ? AND password_enc IS NULL",
        (MAIL.name,),
    ).fetchall()
    if not rows:
        return
    with transaction(db):
        for source_id, url in rows:
            try:
                folder, password_enc = stored_address(MAIL, url, secrets)
            except UnsupportedUrl:  # No password in it, which only a hand edit makes.
                continue
            db.execute(
                "UPDATE sources SET url = ?, source_key = ?, password_enc = ?"
                " WHERE id = ?",
                (folder, folder, password_enc, source_id),
            )
    # The old rows' bytes stay in their pages, and in those that migrations
    # freed as they rebuilt the table. Rebuilding the file leaves them out.
    try:
        db.execute("VACUUM")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.Error as error:  # such as a full disk
        log.warning(
            "The database file may still hold mail passwords:"
            " free some space, then use Compact database on the System page",
            extra={"fields": {"error": error}},
        )
