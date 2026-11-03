"""Filter rules: global rules that hide, never delete, the articles they match.

Rules run once, when an article is first stored, from the feed's data and under
the scope of the source that brought it. A rule limited to source kinds or
source ids applies to a source of one of those kinds or ids; an empty scope
applies to all. The first enabled rule that matches, by id, hides the article.

- `max_age`: published more than `days` before it was first seen, such as a
  stickied post or a new feed's back catalog. An undated article never matches.
- `title_pattern`: the title holds one of `terms`, ignoring case. A term is a
  keyword matched as a whole word, such as `[hiring]` or `#sponsored`, or a
  regular expression written between slashes, such as `/^ask hn:/`. A repeat
  inside a repeat or around alternatives, as in `/(a+)+/` or `/(a|ab)*/`, is
  refused: Python's `re` has no time limit, and such a pattern can take hours
  on one title.
- `domain`: the article's link points to one of `domains`, or a subdomain of it.
"""

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from re import _constants, _parser  # ty: ignore[unresolved-import]
from typing import Annotated, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

from feedora.core.problems import Problem
from feedora.items.storage import Entry
from feedora.items.urls import url_key
from feedora.sources.kinds import Kind

RuleKind = Literal["max_age", "title_pattern", "domain"]
MAX_ENTRIES = 500
MAX_ENTRY_LENGTH = 300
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

    kinds: Annotated[list[Kind], Field(max_length=len(get_args(Kind)))]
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
                try:
                    term_pattern(term)
                except re.error as error:
                    raise Problem(422, "invalid_pattern", f"{term}: {error}") from error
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
        raise Problem(422, "invalid_domain", f"{text}: not a domain")
    return host


def term_pattern(term: str) -> re.Pattern[str]:
    """The pattern of a title term; raises re.error for a bad or refused
    regular expression."""
    if len(term) > 2 and term.startswith("/") and term.endswith("/"):
        source = term[1:-1]
        _refuse_nested_repeats(_parser.parse(source, re.IGNORECASE), False)
        return re.compile(source, re.IGNORECASE)
    # A keyword is a whole word: `ai` doesn't match "said". Its edges that are
    # punctuation, as in `[hiring]`, need no word boundary.
    start = r"(?<!\w)" if re.match(r"\w", term[0]) else ""
    end = r"(?!\w)" if re.match(r"\w", term[-1]) else ""
    return re.compile(start + re.escape(term) + end, re.IGNORECASE)


_REPEATS = (_constants.MAX_REPEAT, _constants.MIN_REPEAT, _constants.POSSESSIVE_REPEAT)


def _refuse_nested_repeats(pattern, in_repeat: bool) -> None:
    """Walks the parsed pattern (the standard library's own parser) and raises
    re.error for a repeat, or alternatives, inside a repeat: the shapes that
    backtrack exponentially."""
    for op, arg in pattern:
        if op in _REPEATS:
            if in_repeat:
                raise re.error("a repeat inside a repeat isn't allowed")
            _, high, body = arg
            _refuse_nested_repeats(body, high > 1)
        elif op is _constants.BRANCH:
            if in_repeat:
                raise re.error("alternatives inside a repeat aren't allowed")
            for branch in arg[1]:
                _refuse_nested_repeats(branch, in_repeat)
        elif op is _constants.SUBPATTERN:
            _refuse_nested_repeats(arg[3], in_repeat)
        elif op in (_constants.ASSERT, _constants.ASSERT_NOT):
            _refuse_nested_repeats(arg[1], in_repeat)
        elif op is _constants.ATOMIC_GROUP:
            _refuse_nested_repeats(arg, in_repeat)


@dataclass(frozen=True)
class Filters:
    """The enabled rules in one source's scope, by id, read once per fetch."""

    # Title terms are compiled once, here.
    rules: tuple[tuple[int, Params, tuple[re.Pattern[str], ...]], ...]

    def hiding_rule(
        self, key: str, entry: Entry, first_seen_at: datetime
    ) -> int | None:
        """The first rule that hides a new article, given its URL's key
        (items/urls.py), or None. Fits `store_entry`'s `hide`."""
        for rule_id, params, patterns in self.rules:
            if _matches(params, patterns, key, entry, first_seen_at):
                return rule_id
        return None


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
    patterns: tuple[re.Pattern[str], ...],
    key: str,
    entry: Entry,
    first_seen_at: datetime,
) -> bool:
    match params:
        case MaxAge(days=days):
            return entry.published_at is not None and (
                first_seen_at - entry.published_at > timedelta(days=days)
            )
        case TitlePattern():
            return any(pattern.search(entry.title) for pattern in patterns)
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
