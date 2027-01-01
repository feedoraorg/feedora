# SPDX-License-Identifier: AGPL-3.0-only

"""Filter rules: global rules that hide, never delete, the articles they match.

Rules run once, when an article is first stored, from the feed's data and under
the scope of the source that brought it. A rule limited to source kinds or
source ids applies to a source of one of those kinds or ids; an empty scope
applies to all. The first enabled rule that matches, by id, hides the article.

- `max_age`: published more than `days` before it was first seen, such as a
  stickied post or a new feed's back catalog. An undated article never matches.
- `title_pattern`: the title holds one of `terms`, ignoring case. A term is a
  keyword matched as a whole word, such as `[hiring]` or `#sponsored`, or a
  regular expression written between slashes, such as `/^ask hn:/`. Terms run
  on the `regex` package with a time limit per title: a pattern such as
  `/(a|aa)+$/` can backtrack for hours, and `re` can't be stopped once it
  starts. A term that runs out of time matches nothing for the rest of the
  fetch, and is logged once. `regex` writes out counted repeats when it
  compiles, so their product in a term is capped.
- `domain`: the article's link points to one of `domains`, or a subdomain of it.
"""

import json
import logging
import re
import sqlite3
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Annotated, Literal, Protocol, get_args

import regex
from pydantic import BaseModel, ConfigDict, Field

from feedora.core.problems import Problem
from feedora.items.search_index import UNSPACED
from feedora.items.storage import Entry
from feedora.items.urls import url_key
from feedora.sources.kinds import FetchedKind

log = logging.getLogger(__name__)

RuleKind = Literal["max_age", "title_pattern", "domain"]
MAX_ENTRIES = 500
MAX_ENTRY_LENGTH = 300
# Seconds a title term may take on one title.
MATCH_TIMEOUT = 0.1
# The product of a regex's repeat counts: `(?:a{1000}){1000}` takes 276 MB to
# compile.
MAX_REPEATS = 1000
_COUNT = re.compile(r"\{(\d*)(?:,(\d*))?\}")
# A regular expression with flags after its closing slash, as JavaScript writes
# them. Flag letters only, so a keyword such as `/r/programming` stays one.
_FLAGGED = re.compile(r"/.+/[gimsuy]{1,4}")


class Pattern(Protocol):
    """What this module uses of a `regex` pattern; the package has no types."""

    def search(self, string: str, *, timeout: float) -> object | None: ...


# A host name, IDNA-encoded, or an IP address.
_HOST = re.compile(r"[a-z0-9_-]+(\.[a-z0-9_-]+)*|\[[0-9a-f:.]+\]")

Entries = Annotated[
    list[Annotated[str, Field(min_length=1, max_length=MAX_ENTRY_LENGTH)]],
    Field(max_length=MAX_ENTRIES),
]


class MaxAge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: int = Field(ge=1, le=3650)


class TitlePattern(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Keywords, and regular expressions between slashes.
    terms: Entries


class Domains(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Stored lowercase, IDNA-encoded and without `www.`; a pasted URL keeps
    # only its host.
    domains: Entries


Params = MaxAge | TitlePattern | Domains
PARAMS: dict[RuleKind, type[Params]] = {
    "max_age": MaxAge,
    "title_pattern": TitlePattern,
    "domain": Domains,
}


class Scope(BaseModel):
    """The sources a rule applies to: those of `kinds` and those of `sources`.
    Both empty: every source."""

    model_config = ConfigDict(extra="forbid")

    kinds: Annotated[list[FetchedKind], Field(max_length=len(get_args(FetchedKind)))]
    sources: Annotated[list[Annotated[int, Field(ge=1)]], Field(max_length=1000)]

    def covers(self, source_id: int, kind: str) -> bool:
        if not self.kinds and not self.sources:
            return True
        # An id left by a deleted source still limits the rule: it never
        # becomes a rule for every source. Deleting a source must remove its id
        # from the scopes, since SQLite may give the id to the next source.
        return kind in self.kinds or source_id in self.sources


def checked(params: Params) -> Params:
    """The parameters as stored: terms that compile, domains normalized, each
    once. Raises a 422 Problem naming the entry that isn't valid."""
    match params:
        case TitlePattern(terms=terms):
            terms = _unique(t for t in (term.strip() for term in terms) if t)
            for term in terms:
                # `/…/i` would be a keyword that never matches: say so.
                if _FLAGGED.fullmatch(term):
                    raise Problem(
                        422,
                        "pattern_flags",
                        f"{term}: write it without flags after the last /;"
                        " matching already ignores case",
                        said=term,
                    )
                try:
                    term_pattern(term)
                except regex.error as error:
                    raise Problem(
                        422,
                        "invalid_pattern",
                        f"{term}: {error}",
                        said=f"{term}: {error}",
                    ) from error
            return TitlePattern(terms=terms)
        case Domains(domains=domains):
            return Domains(domains=_unique(map(domain_of, domains)))
    return params


def domain_of(text: str) -> str:
    """The domain a blocked-domain entry stands for: `www.YouTube.com`,
    `youtube.com/` and `https://youtube.com/watch?v=1` are all `youtube.com`."""
    value = text.strip().removeprefix("*.").removeprefix(".")
    try:
        host = _host(url_key(value if "://" in value else f"https://{value}"))
    except ValueError:
        host = ""
    if not _HOST.fullmatch(host):
        raise Problem(422, "invalid_domain", f"{text}: not a domain", said=text)
    return host


def term_pattern(term: str) -> Pattern:
    """The pattern of a title term; raises regex.error for a bad regular
    expression."""
    if len(term) > 2 and term.startswith("/") and term.endswith("/"):
        source = term[1:-1]
        product = 1
        for low, high in _COUNT.findall(source):
            product *= max(int(low or 0), int(high or 0), 1)
        if product > MAX_REPEATS:
            raise regex.error(f"repeat counts multiply to more than {MAX_REPEATS}")
        return regex.compile(source, regex.IGNORECASE)
    # A keyword is a whole word: `ai` doesn't match "said". Its edges that are
    # punctuation, as in `[hiring]`, or in a script without spaces need no word
    # boundary.
    term = unicodedata.normalize("NFC", term)
    letter = rf"[^\W{UNSPACED}]"
    start = f"(?<!{letter})" if re.match(letter, term[0]) else ""
    end = f"(?!{letter})" if re.match(letter, term[-1]) else ""
    return regex.compile(start + regex.escape(term) + end, regex.IGNORECASE)


@dataclass(frozen=True)
class Filters:
    """The enabled rules in one source's scope, by id, read once per fetch."""

    # Title terms are compiled once, here.
    rules: tuple[tuple[int, Params, tuple[Pattern, ...]], ...]
    # The (rule id, term) pairs that ran out of time in this fetch.
    timed_out: set[tuple[int, str]] = field(default_factory=set)

    def hiding_rule(
        self, key: str, entry: Entry, first_seen_at: datetime
    ) -> int | None:
        """The first rule that hides a new article, given its URL's key
        (items/urls.py), or None. Fits `store_entry`'s `hide`."""
        for rule_id, params, patterns in self.rules:
            if isinstance(params, TitlePattern):
                if self._title_matches(rule_id, params.terms, patterns, entry.title):
                    return rule_id
            elif _matches(params, key, entry, first_seen_at):
                return rule_id
        return None

    def _title_matches(
        self, rule_id: int, terms: list[str], patterns: tuple[Pattern, ...], title: str
    ) -> bool:
        # An accent is stored as a mark of its own in some feeds' titles.
        title = unicodedata.normalize("NFC", title)
        for term, pattern in zip(terms, patterns, strict=True):
            if (rule_id, term) in self.timed_out:
                continue
            try:
                if pattern.search(title, timeout=MATCH_TIMEOUT) is not None:
                    return True
            except TimeoutError:
                self.timed_out.add((rule_id, term))
                log.warning(
                    "A filter regex ran out of time",
                    extra={"fields": {"rule": rule_id, "term": term}},
                )
        return False


def source_filters(db: sqlite3.Connection, source_id: int) -> Filters:
    row = db.execute("SELECT kind FROM sources WHERE id = ?", (source_id,)).fetchone()
    rules = []
    if row:
        [kind] = row
        rows = db.execute(
            "SELECT id, kind, params_json, scope_json FROM filter_rules"
            " WHERE enabled ORDER BY id"
        )
        for rule_id, rule_kind, params_json, scope_json in rows:
            scope = Scope.model_validate_json(scope_json)
            if scope.covers(source_id, kind):
                params = PARAMS[rule_kind].model_validate_json(params_json)
                patterns = ()
                if isinstance(params, TitlePattern):
                    patterns = tuple(map(term_pattern, params.terms))
                rules.append((rule_id, params, patterns))
    return Filters(tuple(rules))


def _matches(
    params: Params,
    key: str,
    entry: Entry,
    first_seen_at: datetime,
) -> bool:
    match params:
        case MaxAge(days=days):
            return entry.published_at is not None and (
                first_seen_at - entry.published_at > timedelta(days=days)
            )
        case Domains(domains=domains):
            host = _host(key)
            return any(host == d or host.endswith(f".{d}") for d in domains)
    return False


def _host(key: str) -> str:
    """The host of a URL's key, which has it lowercase and without `www.`."""
    authority = re.split(r"[/?]", key.removeprefix("https://"), maxsplit=1)[0]
    return re.sub(r":[0-9]+$", "", authority)


def _unique(values) -> list[str]:
    return list(dict.fromkeys(values))


def stored(params: Params) -> str:
    return json.dumps(params.model_dump(), separators=(",", ":"))
