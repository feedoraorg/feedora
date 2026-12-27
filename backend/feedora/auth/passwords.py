# SPDX-License-Identifier: AGPL-3.0-only

"""Password rules and hashing.

Passwords are NFKC-normalized before the rules and the hash, so the same
password typed on another keyboard or device still matches.
"""

import base64
import hashlib
import hmac
import secrets
import unicodedata
from enum import StrEnum

from feedora.auth.accounts import username_key

MIN_LENGTH = 8
MAX_LENGTH = 256
# One of OWASP's equivalent scrypt settings: 32 MiB of memory per hash. Stored in
# each hash, so new settings apply to new passwords and old hashes still verify.
SCRYPT_LOG2_N = 15
SCRYPT_R = 8
SCRYPT_P = 3
SALT_BYTES = 16
KEY_BYTES = 32
_PREFIX = "$scrypt$"


class PasswordRule(StrEnum):
    LENGTH = "length"
    LOWERCASE = "lowercase"
    UPPERCASE = "uppercase"
    DIGIT = "digit"
    NOT_USERNAME = "not_username"


# For the English `detail` of a refusal; the frontend shows its own strings.
RULE_TEXT = {
    PasswordRule.LENGTH: f"{MIN_LENGTH} to {MAX_LENGTH} characters",
    PasswordRule.LOWERCASE: "a lowercase letter",
    PasswordRule.UPPERCASE: "an uppercase letter",
    PasswordRule.DIGIT: "a digit",
    PasswordRule.NOT_USERNAME: "to differ from the username",
}


def broken_rules(password: str, username: str) -> list[PasswordRule]:
    """The rules `password` breaks, none if it is accepted. The one check for
    setup, password change and `feedora reset-password`."""
    password = _normalize(password)
    categories = {unicodedata.category(c) for c in password}
    broken = []
    if not MIN_LENGTH <= len(password) <= MAX_LENGTH:
        broken.append(PasswordRule.LENGTH)
    if "Ll" not in categories:
        broken.append(PasswordRule.LOWERCASE)
    if "Lu" not in categories:
        broken.append(PasswordRule.UPPERCASE)
    if "Nd" not in categories:
        broken.append(PasswordRule.DIGIT)
    if password.casefold() == username_key(username):
        broken.append(PasswordRule.NOT_USERNAME)
    return broken


def hash_password(password: str) -> str:
    """`$scrypt$ln=15,r=8,p=3$<salt>$<key>`, base64 without padding. Takes about
    0.1 s of CPU: call it in a thread."""
    salt = secrets.token_bytes(SALT_BYTES)
    key = _scrypt(password, salt, SCRYPT_LOG2_N, SCRYPT_R, SCRYPT_P)
    parameters = f"ln={SCRYPT_LOG2_N},r={SCRYPT_R},p={SCRYPT_P}"
    return f"{_PREFIX}{parameters}${_b64(salt)}${_b64(key)}"


def verify_password(password: str, password_hash: str) -> bool:
    """Whether `password` matches a hash made by `hash_password`. Call it in a
    thread, like `hash_password`. Raises ValueError on a malformed hash."""
    if not password_hash.startswith(_PREFIX):
        raise ValueError("Malformed password hash: not scrypt")
    try:
        parameters, salt, key = password_hash.removeprefix(_PREFIX).split("$")
        values = dict(item.split("=") for item in parameters.split(","))
        log2_n, r, p = (int(values[name]) for name in ("ln", "r", "p"))
        expected = _unb64(key)
        actual = _scrypt(password, _unb64(salt), log2_n, r, p, len(expected))
    # binascii.Error is a ValueError; hashlib raises ValueError on bad parameters.
    except (ValueError, KeyError) as e:
        raise ValueError(f"Malformed password hash: {e}") from None
    return hmac.compare_digest(actual, expected)


def _scrypt(
    password: str, salt: bytes, log2_n: int, r: int, p: int, length: int = KEY_BYTES
) -> bytes:
    n = 2**log2_n
    return hashlib.scrypt(
        _normalize(password).encode(),
        salt=salt,
        n=n,
        r=r,
        p=p,
        # scrypt needs 128 * r * n bytes, and OpenSSL counts a little more.
        maxmem=2 * 128 * r * n,
        dklen=length,
    )


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text + "=" * (-len(text) % 4), validate=True)
