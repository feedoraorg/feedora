# SPDX-License-Identifier: AGPL-3.0-only

import base64
import hashlib

import pytest

from feedora.auth.passwords import (
    MAX_LENGTH,
    PasswordRule,
    broken_rules,
    hash_password,
    verify_password,
)

R = PasswordRule


@pytest.mark.parametrize(
    ("password", "username", "broken"),
    [
        ("Feedora1", "reader", []),
        ("Fe1" + "x" * (MAX_LENGTH - 3), "reader", []),
        ("Feedor1", "reader", [R.LENGTH]),
        ("Fe1" + "x" * (MAX_LENGTH - 2), "reader", [R.LENGTH]),
        ("", "reader", [R.LENGTH, R.LOWERCASE, R.UPPERCASE, R.DIGIT]),
        ("FEEDORA1", "reader", [R.LOWERCASE]),
        ("feedora1", "reader", [R.UPPERCASE]),
        ("Feedoraa", "reader", [R.DIGIT]),
        # Letters and digits of any script count.
        ("Éléphant٣", "reader", []),
        ("ωMEGA2026", "reader", []),
        ("ΩMEGA2026", "reader", [R.LOWERCASE]),
        # Not the username, ignoring case and the username's surrounding spaces.
        ("Reader123", "rEADER123", [R.NOT_USERNAME]),
        ("Reader123", "  reader123 ", [R.NOT_USERNAME]),
        ("Straße12", "STRASSE12", [R.NOT_USERNAME]),
        # Counted after NFKC: fullwidth letters become ASCII, the ligature two letters.
        ("\uff32eader\uff11\uff12", "reader12", [R.NOT_USERNAME]),
        ("ﬀAbcde1", "reader", []),
        ("Abcde1", "reader", [R.LENGTH]),
        # A string that NFKC lengthens past the limit.
        ("Ab1" + "ﷺ" * 15, "reader", [R.LENGTH]),
    ],
)
def test_password_rules(password, username, broken):
    assert broken_rules(password, username) == broken


def test_the_hash_stores_its_parameters_and_verifies_only_its_password():
    password_hash = hash_password("Feedora1")
    assert password_hash.startswith("$scrypt$ln=15,r=8,p=3$")
    assert verify_password("Feedora1", password_hash)
    assert not verify_password("Feedora2", password_hash)
    # Salted: the same password hashes differently each time.
    assert hash_password("Feedora1") != password_hash


def test_a_hash_verifies_with_the_parameters_it_stores():
    # Made with ln=10,r=8,p=1 rather than the current settings.
    old = "$scrypt$ln=10,r=8,p=1$AAAAAAAAAAAAAAAAAAAAAA$" + _key("Feedora1", 10, 8, 1)
    assert verify_password("Feedora1", old)
    assert not verify_password("Feedora2", old)


def test_the_password_is_hashed_after_nfkc():
    assert verify_password("\uff26eedora\uff11", hash_password("Feedora1"))


@pytest.mark.parametrize(
    "password_hash",
    [
        "",
        "$bcrypt$ln=10,r=8,p=1$AAAAAAAAAAAAAAAAAAAAAA$AAAA",
        "$scrypt$ln=10,r=8$AAAAAAAAAAAAAAAAAAAAAA$AAAA",
        "$scrypt$ln=0,r=8,p=1$AAAAAAAAAAAAAAAAAAAAAA$AAAA",
        "$scrypt$ln=10,r=8,p=1$AAAAAAAAAAAAAAAAAAAAAA$!!!!",
        "$scrypt$ln=10,r=8,p=1$AAAAAAAAAAAAAAAAAAAAAA",
    ],
)
def test_a_malformed_hash_raises_a_value_error(password_hash):
    with pytest.raises(ValueError, match="Malformed password hash"):
        verify_password("Feedora1", password_hash)


def _key(password, log2_n, r, p):
    key = hashlib.scrypt(
        password.encode(), salt=bytes(16), n=2**log2_n, r=r, p=p, dklen=32
    )
    return base64.b64encode(key).decode().rstrip("=")
