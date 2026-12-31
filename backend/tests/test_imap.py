# SPDX-License-Identifier: AGPL-3.0-only

"""Reading a mail folder over IMAP (architecture §7.2, Mail folders): the
address, and one read-only session against a fake server."""

import imaplib
import ssl
from datetime import UTC, datetime
from email.message import EmailMessage

import pytest

from feedora.sources import imap
from feedora.sources.imap import (
    FIRST,
    MAX_MESSAGE,
    PER_FETCH,
    Address,
    LoginRefused,
    NoFolder,
    address_of,
    folder_url,
    read_folder,
)
from feedora.sources.kinds import UnsupportedUrl

URL = "imaps://reader%40example.com:app-pass@imap.example.com/News%2FLetters"
HOST = "imap.example.com"
FOLDER = "News/Letters"
IP = "203.0.113.5"


def raw(
    number: int,
    html: str | None = None,
    plain: str | None = None,
    message_id: str | None = "default",
    **headers: str,
) -> bytes:
    message = EmailMessage()
    message["From"] = headers.pop("sender", "Weekly <weekly@news.example.com>")
    message["Subject"] = headers.pop("subject", f"Issue {number}")
    message["Date"] = headers.pop(
        "date", f"Fri, 0{number % 9 + 1} Nov 2026 08:00:00 +0000"
    )
    if message_id == "default":
        message_id = f"<issue-{number}@news.example.com>"
    if message_id is not None:
        message["Message-ID"] = message_id
    if plain is not None:
        message.set_content(plain)
    if html is not None:
        if plain is None:
            message.set_content(html, subtype="html")
        else:
            message.add_alternative(html, subtype="html")
    if plain is None and html is None:
        message.set_content(f"<p>Text of issue {number}</p>", subtype="html")
    # After the content, which clears the Content- headers.
    for name, value in headers.items():
        message[name.replace("_", "-")] = value
    return bytes(message)


class Server:
    """A mailbox: folders of (UIDVALIDITY, {UID: message}), and the sessions'
    commands."""

    def __init__(self, folders=None, password="app-pass") -> None:
        self.folders: dict[str, tuple[int, dict[int, bytes]]] = folders or {
            FOLDER: (7, {uid: raw(uid) for uid in range(1, 4)})
        }
        self.password = password
        self.commands: list[tuple] = []
        self.sizes: dict[int, int] = {}
        # What is answered in place of a message, by its UID.
        self.withheld: dict[int, tuple | Exception] = {}
        self.refuses_search = False
        self.connected: list[tuple[str, str, int]] = []
        self.logged_out = 0

    def __call__(self, host: str, ip: str, port: int) -> "Session":
        self.connected.append((host, ip, port))
        return Session(self)


class Session:
    def __init__(self, server: Server) -> None:
        self.server = server
        self.folder: tuple[int, dict[int, bytes]] | None = None

    def login(self, user: str, password: str):
        self.server.commands.append(("LOGIN", user))
        if password != self.server.password:
            raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")
        return "OK", [b"Logged in"]

    def select(self, mailbox: str, readonly: bool = False):
        self.server.commands.append(("EXAMINE" if readonly else "SELECT", mailbox))
        name = mailbox.strip('"')
        if name not in self.server.folders:
            return "NO", [b"Mailbox doesn't exist"]
        self.folder = self.server.folders[name]
        return "OK", [str(len(self.folder[1])).encode()]

    def response(self, code: str):
        assert code == "UIDVALIDITY" and self.folder is not None
        return code, [str(self.folder[0]).encode()]

    def uid(self, command: str, *args: str):
        self.server.commands.append((command, *args))
        assert self.folder is not None
        messages = self.folder[1]
        if command == "SEARCH":
            *named, new = args[1].split(",")
            low = int(new.split(":")[0])
            found = [u for u in sorted(messages) if u >= low or str(u) in named]
            # `n:*` with n past the last UID still matches the last message.
            if messages and max(messages) not in found:
                found.append(max(messages))
            if self.server.refuses_search:
                return "NO", [b"Try later"]
            return "OK", [" ".join(map(str, found)).encode()]
        uids, what = args
        if what == "(RFC822.SIZE)":
            return "OK", [
                f"{n} (UID {uid} RFC822.SIZE "
                f"{self.server.sizes.get(uid, len(messages[uid]))})".encode()
                for n, uid in enumerate(map(int, uids.split(",")), 1)
            ]
        assert what == f"(INTERNALDATE BODY.PEEK[]<0.{MAX_MESSAGE}>)", what
        uid = int(uids)
        if uid in self.server.withheld:
            answer = self.server.withheld[uid]
            if isinstance(answer, Exception):
                raise answer
            return answer
        head = (
            f'{uid} (UID {uid} INTERNALDATE "03-Dec-2026 10:00:00 +0000"'
            f" BODY[] {{{len(messages[uid])}}}"
        ).encode()
        return "OK", [(head, messages[uid]), b")"]

    def logout(self):
        self.server.logged_out += 1
        return "BYE", [b""]


def read(server: Server, after: tuple[int, int] | None = None, url: str = URL):
    return read_folder(address_of(url), IP, after, connect=server)


# The address


def test_an_address_names_the_server_the_user_and_the_folder():
    assert address_of(URL) == Address(
        host=HOST,
        port=993,
        user="reader@example.com",
        password="app-pass",
        folder=FOLDER,
    )
    inbox = address_of("imaps://me:secret@IMAP.example.com:1993")
    assert (inbox.host, inbox.port, inbox.folder) == (HOST, 1993, "INBOX")


@pytest.mark.parametrize(
    ("url", "says"),
    [
        ("imap://me:secret@imap.example.com/INBOX", "over TLS only"),
        ("imaps://imap.example.com/INBOX", "app password"),
        ("imaps://me@imap.example.com/INBOX", "app password"),
        ("imaps://me:secret@imap.example.com/INBOX;UIDVALIDITY=3", "imaps://user"),
        ("imaps://me:secret@imap.example.com/INBOX?x=1", "imaps://user"),
        ("imaps://me:secret@imap.example.com:99999/INBOX", "imaps://user"),
        ("imaps://me%0D%0AX:secret@imap.example.com/INBOX", "imaps://user"),
        ("imaps://me:sec%0Aret@imap.example.com/INBOX", "imaps://user"),
    ],
)
def test_an_address_the_kind_cant_read_is_refused(url, says):
    with pytest.raises(UnsupportedUrl, match=says) as refused:
        address_of(url)

    assert "secret" not in str(refused.value)


def key(url: str) -> str:
    return folder_url(url)


def test_the_key_leaves_the_password_out_and_finds_one_folder_in_any_form():
    assert "app-pass" not in key(URL)
    assert key(URL.replace("app-pass", "new-pass")) == key(URL)
    assert key(URL.replace("imap.example", "IMAP.example")) == key(URL)
    assert key(URL.replace("/News", "/Other")) != key(URL)
    assert key("imaps://a:b@h.example.com") == key(
        "imaps://a:b@h.example.com:993/inbox"
    )


def test_a_folder_name_is_sent_in_modified_utf7_and_quoted():
    assert imap._mailbox("INBOX") == '"INBOX"'
    assert imap._mailbox("Lettres d'été & co") == '"Lettres d\'&AOk-t&AOk- &- co"'
    assert imap._mailbox('a"b\\c') == '"a\\"b\\\\c"'


# The session


def test_a_first_read_takes_the_newest_messages_without_changing_the_folder():
    server = Server({FOLDER: (7, {uid: raw(uid) for uid in range(1, 31)})})

    got = read(server)

    assert (got.validity, got.last_uid) == (7, 30)
    assert [m.uid for m in got.messages] == list(range(31 - FIRST, 31))
    assert server.connected == [(HOST, IP, 993)]
    assert ("LOGIN", '"reader@example.com"') in server.commands
    assert ("EXAMINE", '"News/Letters"') in server.commands
    assert not any(
        c[0] in ("SELECT", "STORE", "COPY", "MOVE", "EXPUNGE") for c in server.commands
    )
    fetched = [c[2] for c in server.commands if c[0] == "FETCH"]
    assert all("PEEK" in what or what == "(RFC822.SIZE)" for what in fetched)
    assert server.logged_out == 1


def test_a_read_takes_only_the_new_messages():
    server = Server()

    got = read(server, (7, 2))
    # `n:*` past the last UID still matches the last message: not read again.
    none_new = read(server, (7, 3))

    assert [m.uid for m in got.messages] == [3]
    assert (none_new.last_uid, none_new.messages) == (3, ())


def test_a_read_takes_fifty_new_messages_and_leaves_the_rest_for_the_next():
    server = Server({FOLDER: (7, {uid: raw(uid) for uid in range(1, 81)})})

    got = read(server, (7, 10))

    assert len(got.messages) == PER_FETCH
    assert got.last_uid == 10 + PER_FETCH


def test_a_read_takes_no_more_than_fits_and_leaves_the_rest_for_the_next():
    server = Server({FOLDER: (7, {uid: raw(uid) for uid in range(1, 21)})})
    server.sizes = dict.fromkeys(range(1, 21), 4 * 1024 * 1024)
    # Skipped for its own size, it takes no room.
    server.sizes[12] = MAX_MESSAGE + 1

    got = read_folder(address_of(URL), IP, (7, 10), connect=server, missed=[3])

    # Six of 4 MB fit in 25 MB. The one missed before waits for its turn.
    assert [m.uid for m in got.messages] == [11, 13, 14, 15, 16, 17]
    assert (got.last_uid, got.missed) == (17, (3,))

    rest = read_folder(
        address_of(URL), IP, (7, got.last_uid), connect=server, missed=got.missed
    )

    assert [m.uid for m in rest.messages] == [3, 18, 19, 20]
    assert (rest.last_uid, rest.missed) == (20, ())


def test_a_renumbered_folder_is_read_again_from_its_newest():
    server = Server({FOLDER: (8, {uid: raw(uid) for uid in range(1, 31)})})

    got = read(server, (7, 500))

    assert (got.validity, got.last_uid) == (8, 30)
    assert len(got.messages) == FIRST


def test_a_message_too_large_is_skipped_and_counted_as_read():
    server = Server()
    server.sizes[2] = MAX_MESSAGE + 1

    got = read(server)

    assert [m.uid for m in got.messages] == [1, 3]
    assert got.last_uid == 3
    assert not any(c[:2] == ("FETCH", "2") for c in server.commands)


def test_a_message_keeps_its_bytes_and_its_internal_date_in_utc():
    server = Server()

    got = read(server)

    assert got.messages[0].raw == server.folders[FOLDER][1][1]
    assert got.messages[0].received == datetime(2026, 12, 3, 10, tzinfo=UTC)


@pytest.mark.parametrize(
    ("server", "error"),
    [(Server(password="other"), LoginRefused), (Server({"INBOX": (1, {})}), NoFolder)],
)
def test_a_refused_login_or_folder_is_told_and_the_session_closed(server, error):
    with pytest.raises(error):
        read(server)

    assert server.logged_out == 1


def test_the_session_connects_to_the_checked_address_with_tls_for_the_host(
    monkeypatch,
):
    connected = {}

    def create_connection(address, timeout):
        connected["address"] = address
        raise ConnectionRefusedError

    monkeypatch.setattr(imap.socket, "create_connection", create_connection)

    with pytest.raises(ConnectionRefusedError):
        imap.Pinned(HOST, IP, 993)

    assert connected["address"] == (IP, 993)
    assert imap._tls().verify_mode == ssl.CERT_REQUIRED
    assert imap._tls().check_hostname
    assert imaplib.IMAP4_SSL in imap.Pinned.__mro__
