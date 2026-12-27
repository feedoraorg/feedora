# SPDX-License-Identifier: AGPL-3.0-only

"""Reading a folder of a mailbox over IMAP with TLS, read only (architecture
§7.2, Mail folders).

The address is the configuration, `imaps://user:password@host/Folder`
(RFC 5092). Each session logs in, opens the folder with `EXAMINE`, which
changes nothing, reads the new messages with `BODY.PEEK[]`, which marks none
read, and logs out. It runs on a worker thread (`imaplib` blocks). The caller
checks the host with the SSRF guard and gives the address checked, which the
session connects to, with TLS verified against the host name.
"""

import base64
import contextlib
import imaplib
import re
import socket
import ssl
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from typing import Any, Protocol
from urllib.parse import quote, unquote, urlsplit

import httpx2

from feedora.sources.kinds import UnsupportedUrl

SCHEME = "imaps"
PORT = 993
SUPPORTED = (
    "A mail folder's address is imaps://user:password@imap.example.com/Folder,"
    " with an app password; the folder is the inbox when none is given."
)
# Seconds each network operation may take.
TIMEOUT = 30.0
# The newest messages a first fetch, or Preview, reads.
FIRST = 20
# The new messages one fetch reads at most; the rest come at the next.
PER_FETCH = 50
# A message larger than this, in bytes, is skipped.
MAX_MESSAGE = 5 * 1024 * 1024


@dataclass(frozen=True)
class Address:
    host: str
    port: int
    user: str
    password: str
    folder: str


def address_of(url: str) -> Address:
    """The mail folder an address names, with its password. Raises
    UnsupportedUrl."""
    address = _parsed(url)
    if not address.password:
        raise UnsupportedUrl(
            "Put the mailbox's user name and app password in the address:"
            " imaps://user:password@imap.example.com/Folder."
        )
    return address


def _parsed(url: str) -> Address:
    """The parts of an address, the password empty when it has none."""
    try:
        parts = urlsplit(url)
        port = parts.port or PORT
    except ValueError as error:
        raise UnsupportedUrl(SUPPORTED) from error
    if parts.scheme.lower() == "imap":
        raise UnsupportedUrl(
            "Feedora reads mail over TLS only: use imaps:// and the server's"
            " TLS port, usually 993."
        )
    if parts.scheme.lower() != SCHEME or not parts.hostname:
        raise UnsupportedUrl(SUPPORTED)
    user, password = unquote(parts.username or ""), unquote(parts.password or "")
    if not user or parts.query or parts.fragment:
        raise UnsupportedUrl(SUPPORTED)
    # RFC 5092 allows `;UIDVALIDITY=…` and the like after the folder: a
    # folder is all Feedora reads.
    folder = unquote(parts.path.removeprefix("/")).rstrip("/")
    # A control character would end the command it is sent in.
    if ";" in parts.path or any(
        ord(c) < 0x20 or ord(c) == 0x7F for c in user + password + folder
    ):
        raise UnsupportedUrl(SUPPORTED)
    return Address(
        host=parts.hostname.lower(),
        port=port,
        user=user,
        password=password,
        folder=folder or "INBOX",
    )


def folder_url(url: str) -> str:
    """The folder's address without the password, one for every way to write
    it: what is stored, and what tells two sources apart. Raises
    UnsupportedUrl."""
    address = _parsed(url)
    user = quote(address.user, safe="")
    host = f"[{address.host}]" if ":" in address.host else address.host
    folder = "INBOX" if address.folder.upper() == "INBOX" else address.folder
    return f"{SCHEME}://{user}@{host}:{address.port}/{quote(folder)}"


def with_password(folder: str, password: str) -> str:
    """A `folder_url` with its password back in it, to read it."""
    return folder.replace("@", f":{quote(password, safe='')}@", 1)


@dataclass(frozen=True)
class Message:
    uid: int
    raw: bytes
    received: datetime | None
    """When the server stored it (`INTERNALDATE`)."""


@dataclass(frozen=True)
class Read:
    """What one session read."""

    validity: int
    last_uid: int
    """The highest UID counted as read, skipped ones included."""
    messages: tuple[Message, ...]


class MailError(Exception):
    """Raised on the worker thread; the message names no password."""


class LoginRefused(MailError):
    pass


class NoFolder(MailError):
    pass


class Pinned(imaplib.IMAP4_SSL):
    """`IMAP4_SSL` connected to an address the SSRF guard checked, the TLS
    certificate verified against the host name."""

    def __init__(self, host: str, address: str, port: int) -> None:
        self._address = address
        super().__init__(host, port, ssl_context=_tls(), timeout=TIMEOUT)

    def _create_socket(self, timeout: float | None) -> ssl.SSLSocket:
        sock = socket.create_connection((self._address, self.port), timeout)
        try:
            return self.ssl_context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


@cache
def _tls() -> ssl.SSLContext:
    """The trusted certificates, in a context of its own: the HTTP clients'
    one is given HTTP's ALPN protocols, which a mail server may refuse."""
    context = httpx2.create_ssl_context()
    context.set_alpn_protocols(["imap"])
    return context


class Session(Protocol):
    """The commands of `imaplib.IMAP4` a session uses."""

    def login(self, user: str, password: str) -> tuple[str, list[Any]]: ...
    def select(self, mailbox: str, readonly: bool = ...) -> tuple[str, list[Any]]: ...
    def response(self, code: str) -> tuple[str, list[Any]]: ...
    def uid(self, command: str, *args: str) -> tuple[str, list[Any]]: ...
    def logout(self) -> tuple[str, list[Any]]: ...


Connect = Callable[[str, str, int], Session]


def read_folder(
    address: Address,
    ip: str,
    after: tuple[int, int] | None,
    first: int = FIRST,
    connect: Connect = Pinned,
) -> Read:
    """One session, on a worker thread: the messages after `after`
    (UIDVALIDITY, last UID read), or the `first` newest when it is None or
    the folder was renumbered. Raises MailError, OSError or imaplib's errors."""
    client = connect(address.host, ip, address.port)
    try:
        try:
            # imaplib quotes the password, not the user name.
            client.login(_quoted(address.user), address.password)
        except (imaplib.IMAP4.error, UnicodeError) as error:
            # A server takes ASCII here: anything else is a login it refuses.
            raise LoginRefused from error
        status, _ = client.select(_mailbox(address.folder), readonly=True)
        if status != "OK":
            raise NoFolder
        validity = _validity(client)
        if after is not None and after[0] == validity:
            last = after[1]
            uids = [uid for uid in _search(client, f"{last + 1}:*") if uid > last]
            uids = uids[:PER_FETCH]
        else:
            last = 0
            uids = _search(client, "1:*")[-first:]
        messages = []
        sizes = _sizes(client, uids)
        for uid in uids:
            if sizes.get(uid, 0) <= MAX_MESSAGE and (got := _message(client, uid)):
                messages.append(got)
        last = max([last, *uids])
        return Read(validity=validity, last_uid=last, messages=tuple(messages))
    finally:
        with contextlib.suppress(imaplib.IMAP4.error, OSError):
            client.logout()


def _mailbox(folder: str) -> str:
    """A folder name as IMAP takes it: modified UTF-7 (RFC 3501 §5.1.3),
    quoted."""
    return _quoted(_utf7(folder))


def _quoted(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _utf7(text: str) -> str:
    out, run = [], []

    def flush() -> None:
        if run:
            data = "".join(run).encode("utf-16-be")
            b64 = base64.b64encode(data).decode("ascii")
            out.append("&" + b64.rstrip("=").replace("/", ",") + "-")
            run.clear()

    for char in text:
        if 0x20 <= ord(char) <= 0x7E:
            flush()
            out.append("&-" if char == "&" else char)
        else:
            run.append(char)
    flush()
    return "".join(out)


def _validity(client: Session) -> int:
    _, data = client.response("UIDVALIDITY")
    try:
        return int(data[0])
    except (TypeError, ValueError, IndexError):
        # A server must send it; one that doesn't is read from the start.
        return 0


def _search(client: Session, uids: str) -> list[int]:
    status, data = client.uid("SEARCH", "UID", uids)
    if status != "OK" or not data or not data[0]:
        return []
    return sorted(int(uid) for uid in data[0].split() if uid.isdigit())


_SIZE = re.compile(
    rb"UID ([0-9]+)[^)]*?RFC822\.SIZE ([0-9]+)|"
    rb"RFC822\.SIZE ([0-9]+)[^)]*?UID ([0-9]+)"
)


def _sizes(client: Session, uids: Sequence[int]) -> dict[int, int]:
    if not uids:
        return {}
    status, data = client.uid("FETCH", ",".join(map(str, uids)), "(RFC822.SIZE)")
    sizes: dict[int, int] = {}
    for line in data if status == "OK" else []:
        if isinstance(line, bytes) and (match := _SIZE.search(line)):
            if match[1]:
                sizes[int(match[1])] = int(match[2])
            else:
                sizes[int(match[4])] = int(match[3])
    return sizes


def _message(client: Session, uid: int) -> Message | None:
    # The cap is asked too, for a server that gave no size.
    status, data = client.uid(
        "FETCH", str(uid), f"(INTERNALDATE BODY.PEEK[]<0.{MAX_MESSAGE}>)"
    )
    if status != "OK":
        return None
    for part in data:
        if isinstance(part, tuple) and len(part) == 2:
            # A local time tuple, which mktime turns back into a timestamp.
            received = imaplib.Internaldate2tuple(part[0])
            at = (
                datetime.fromtimestamp(time.mktime(received), UTC)
                if received is not None
                else None
            )
            return Message(uid=uid, raw=part[1], received=at)
    return None
