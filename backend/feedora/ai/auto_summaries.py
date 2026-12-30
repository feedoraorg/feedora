# SPDX-License-Identifier: AGPL-3.0-only

"""The auto-summary loop (architecture §11.6): a summary for each article of
the sources with Summarize new articles automatically on, written in the
background on the text model, best score first.

It runs once a scored fetch cycle ends (the embed loop wakes it), when a
source's switch is turned on and when the text model or its provider changes.
An article is eligible when one of its sources has the switch on, it is unread,
listed in the last 7 days, not hidden, and its story has no summary in the
output language yet; one per story, the member with the most text, if that is
at least MIN_CHARS long. An article Summarize would ask about first
(ASK_ABOVE_TOKENS) is left out: nobody is there to agree. One summary per pass.

At most the daily limit's calls go in any 24 hours, across all sources. A call
that waited for its turn behind others goes only if its article is still
eligible. A permanent provider error (a bad key, a spending limit, an unknown
model, a refused request) pauses the loop until the text model or its
provider changes, or until Resume on the System page. A rate limit waits for
the provider; another failure is the pass's error, tried again later, except an
answer cut short or unreadable, or a prompt the provider finds too long, which
leaves that article out until Feedora restarts, the text model or its provider
changes or Resume; three in a row pause the loop like a permanent error, since
the setting is then the likely cause. A rate limit without Retry-After waits a
minute, and the client's own backoff holds background calls meanwhile. The calls
go behind the reader's own and are never a ranking signal.

An article has one summary, so this assumes one user, or users sharing an
output language: Feedora has a single user until multi-user lands.
"""

import logging
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from starlette.datastructures import State

from feedora.ai.calls import whole_answer
from feedora.ai.client import ProviderError, Usage
from feedora.ai.language import output_language
from feedora.ai.limits import Priority
from feedora.ai.summaries import (
    Written,
    article_prompt,
    asks,
    sized,
    store_summary,
)
from feedora.ai.tasks.answers import answer_text
from feedora.ai.tasks.articles import SUMMARY
from feedora.core.db import db_time
from feedora.core.jobs import RETRY_AFTER_ERROR_SECONDS, ExplainedError, Pass
from feedora.core.problems import Problem
from feedora.core.settings import automatic_summaries_per_day
from feedora.items.markdown import plain_text
from feedora.items.storage import decompress
from feedora.ranking.scores import STORY_SCORE

log = logging.getLogger(__name__)

RECENT_DAYS = 7
# The text an article needs, in characters of its plain text.
MIN_CHARS = 1_500
# Until the text model or its provider changes.
PERMANENT = frozenset(
    {
        "ai_bad_key",
        "ai_spending_limit",
        "ai_unknown_model",
        "ai_too_long",
        "ai_refused",
        "ai_limit_too_small",
        "provider_needs_key",
    }
)
# This article's answer can't be used, or its text takes more tokens than
# estimated (a table of numbers): left out until Feedora restarts or the setting
# changes.
FAILS_THE_ARTICLE = frozenset({"ai_incomplete", "ai_bad_response", "ai_too_long"})
# Unusable answers in a row that pause the loop: when every answer is cut or
# empty, the setting is the cause (a low max_tokens, a model that writes no
# text), and each try is paid.
UNUSABLE_IN_A_ROW = 3
UNUSABLE = "ai_unusable_answers"
# A failed pass is tried again after 1 minute, then twice as long each time, up
# to an hour.
MAX_RETRY_AFTER_ERROR = 3600.0
# The period of the daily limit (the setting automatic_summaries_per_day): a
# first run, or one after Delete AI outputs, spreads over days instead of a
# burst of paid calls.
LIMIT_PERIOD = timedelta(hours=24)
# The rules, in the order an article is checked, as the skip counts name them.
RULES = ("read", "failed", "summarized", "same_story", "too_short", "too_long")


@dataclass(frozen=True)
class Paused:
    code: str
    detail: str
    # The text model and its provider when it paused.
    setting: tuple


class Backoff:
    """A loop's wait after a failed pass, twice as long each time: kept beside
    the job's own, which a wake cuts short. Another setting ends it."""

    def __init__(self, first: float, longest: float) -> None:
        self._first, self._longest = first, longest
        self.clear()

    def clear(self) -> None:
        self._failures = 0
        self._until: datetime | None = None
        self._setting: tuple | None = None

    def failed(self, setting: tuple, now: datetime) -> None:
        delay = self._first * 2 ** min(self._failures, 32)
        self._failures += 1
        self._until = now + timedelta(seconds=min(delay, self._longest))
        self._setting = setting

    def left(self, setting: tuple, now: datetime) -> float | None:
        """The seconds still to wait, None when over."""
        if self._until is None or self._setting != setting or now >= self._until:
            return None
        return (self._until - now).total_seconds()


class _Stale(Exception):
    """The article is no longer to be summarized, or not as it was asked."""


class AutoSummaryLoop:
    """The pass of the `auto-summary` job, on the app's writer connection. Its
    `paused`, `limited_until` (when the daily limit lets the next call go) and
    `skipped` (articles of the last pass left out, per rule) are for the System
    page."""

    def __init__(self, state: State) -> None:
        self._state = state
        self.paused: Paused | None = None
        self.limited_until: datetime | None = None
        self.skipped: dict[str, int] = dict.fromkeys(RULES, 0)
        self._failed: set[int] = set()
        # The articles whose prompt is too long to send without asking, with
        # their text, as another text may not be.
        self._too_long: set[tuple[int, str | None]] = set()
        # Unusable answers since the last stored summary.
        self._unusable = 0
        self._backoff = Backoff(RETRY_AFTER_ERROR_SECONDS, MAX_RETRY_AFTER_ERROR)
        # The text model and its provider of the last pass.
        self._setting: tuple | None = None
        # The text lengths of the last pass's candidates, by article and text.
        self._counted: dict[tuple[int, str | None], int] = {}

    @property
    def _db(self) -> sqlite3.Connection:
        return self._state.db.writer

    async def run_pass(self) -> Pass:
        db = self._db
        # Set again below, once the loop would call.
        self.limited_until = None
        setting = text_setting(db)
        if setting is None:
            # No text model: woken once it is set up.
            return Pass()
        if setting != self._setting:
            # The new setting may answer the articles the old one failed on.
            self._setting = setting
            self._failed.clear()
            self._too_long.clear()
            self._unusable = 0
        if self.paused is not None:
            if self.paused.setting == setting:
                return Pass()
            self.paused = None
        found = self._eligible()
        if not found:
            return Pass()
        self.limited_until = self._limit_until()
        if self.limited_until is not None:
            wait = (self.limited_until - datetime.now(UTC)).total_seconds()
            return Pass(backlog=len(found), next_check=max(wait, 1.0))
        wait = self._backoff.left(setting, datetime.now(UTC))
        if wait is not None:
            # A fetch cycle woke it sooner than the job's own wait.
            return Pass(backlog=len(found), next_check=wait, ran=False)
        user_id, item_id = found[0]
        try:
            if not await self._summarize(user_id, item_id, setting):
                return Pass(backlog=len(found) - 1, next_check=0)
        except _Stale:
            return Pass(backlog=len(found) - 1, next_check=0)
        except ProviderError as error:
            if error.code == "ai_rate_limited":
                return Pass(backlog=len(found), next_check=error.retry_after or 60)
            return self._failure(error, item_id, setting, len(found))
        except Problem as error:
            return self._failure(error, item_id, setting, len(found))
        except Exception:
            self._backoff.failed(setting, datetime.now(UTC))
            raise
        self._unusable = 0
        self._backoff.clear()
        return Pass(backlog=len(found) - 1, next_check=0)

    def resume(self) -> None:
        """Resume on the System page: a pause ends and the articles left out
        are tried again, as the user may have fixed the cause, such as topping
        up their credit."""
        self.paused = None
        self._failed.clear()
        self._unusable = 0
        self._backoff.clear()

    def _limit_until(self) -> datetime | None:
        """When the next automatic call may go, if as many calls as the daily
        limit went in the last 24 hours: 24 hours after the oldest of them."""
        limit = automatic_summaries_per_day(self._db)
        if limit == 0:
            # No limit.
            return None
        since = db_time(datetime.now(UTC) - LIMIT_PERIOD)
        row = self._db.execute(
            "SELECT created_at FROM llm_usage WHERE automatic AND task = ?"
            " AND created_at > ? ORDER BY created_at DESC LIMIT 1 OFFSET ?",
            (SUMMARY.name, since, limit - 1),
        ).fetchone()
        if row is None:
            return None
        return datetime.fromisoformat(row[0]) + LIMIT_PERIOD

    def _failure(
        self, error: Problem, item_id: int, setting: tuple, backlog: int
    ) -> Pass:
        if error.code in PERMANENT - FAILS_THE_ARTICLE:
            self.paused = Paused(error.code, error.detail, setting)
            log.warning(
                "Automatic summaries paused",
                extra={"fields": {"code": error.code}},
            )
            return Pass(backlog=backlog)
        if error.code in FAILS_THE_ARTICLE:
            self._failed.add(item_id)
            self.skipped["failed"] += 1
            self._unusable += 1
            log.warning(
                "Article not summarized",
                extra={"fields": {"item": item_id, "code": error.code}},
            )
            if self._unusable >= UNUSABLE_IN_A_ROW:
                code, detail = error.code, error.detail
                if code != "ai_too_long":
                    code = UNUSABLE
                    detail = (
                        f"The last {UNUSABLE_IN_A_ROW} answers were cut short or empty."
                    )
                self.paused = Paused(code, detail, setting)
                log.warning(
                    "Automatic summaries paused", extra={"fields": {"code": code}}
                )
                return Pass(backlog=backlog - 1)
            return Pass(backlog=backlog - 1, next_check=0)
        self._backoff.failed(setting, datetime.now(UTC))
        raise error

    async def _summarize(self, user_id: int, item_id: int, current: tuple) -> bool:
        """False when the article is too long to send without asking. `current`
        is the text model's setting."""
        db, state = self._db, self._state
        target, setting, written = article_prompt(db, state.secrets, user_id, item_id)
        if asks(sized(setting, written.prompt.tokens)):
            self._too_long.add((item_id, written.text_hash))
            return False
        usage = Usage()
        answer = await whole_answer(
            state.ai_client,
            db,
            SUMMARY,
            target,
            [{"role": "user", "content": written.prompt.text}],
            usage=usage,
            item_id=item_id,
            priority=Priority.BACKGROUND,
            automatic=True,
            check=lambda: self._check(user_id, written, current),
        )
        text = answer_text(answer)
        if not text:
            raise ProviderError("ai_bad_response", "The model wrote nothing.")
        if self._still_wanted(user_id, written):
            store_summary(db, usage, written, text)
        if usage.unrecorded:
            # Not in the count of the daily limit: go on slowly.
            raise ExplainedError("The usage of a summary can't be recorded.")
        return True

    def _still_wanted(self, user_id: int, written: Written) -> bool:
        """Whether the summary written has none to take the place of: one the
        user asked for meanwhile stays."""
        if output_language(self._db, user_id).tag != written.language.tag:
            return False
        row = self._db.execute(
            "SELECT 1 FROM summaries"
            " WHERE item_id = ? AND kind = 'article' AND lang = ?",
            (written.item_id, written.language.tag),
        ).fetchone()
        return row is None

    def _check(self, user_id: int, written: Written, setting: tuple) -> None:
        """Raises `_Stale` when the call, its turn come, is no longer due."""
        db = self._db
        lang = output_language(db, user_id).tag
        row = self._candidates(user_id, lang, written.item_id).fetchone()
        if row is None:
            raise _Stale
        _, _, _, read, text_hash, _, summarized = row
        if (
            read
            or summarized
            or text_hash != written.text_hash
            or lang != written.language.tag
            or text_setting(db) != setting
            or self._limit_until() is not None
        ):
            raise _Stale

    def _candidates(
        self, user_id: int, lang: str, item_id: int | None = None
    ) -> sqlite3.Cursor:
        """The recent articles of the sources with the switch on, with what the
        other rules need; only `item_id`, when given."""
        since = db_time(datetime.now(UTC) - timedelta(days=RECENT_DAYS))
        return self._db.execute(
            "SELECT i.id, coalesce(i.cluster_id, i.id), i.first_seen_at,"
            " s.read_at IS NOT NULL, i.text_hash,"
            f" {STORY_SCORE.format(item='i')} AS story_score,"
            # On the cluster index: an article not in a story yet has none.
            " EXISTS (SELECT 1 FROM summaries m WHERE m.item_id = i.id"
            "  AND m.kind = 'article' AND m.lang = :lang)"
            " OR EXISTS (SELECT 1 FROM items o JOIN summaries m"
            "  ON m.item_id = o.id AND m.kind = 'article' AND m.lang = :lang"
            "  WHERE o.cluster_id = i.cluster_id)"
            " FROM items i LEFT JOIN item_state s"
            " ON s.item_id = i.id AND s.user_id = :user"
            " WHERE i.hidden_at IS NULL AND i.listed_at >= :since"
            " AND EXISTS (SELECT 1 FROM item_sources a"
            "  JOIN sources so ON so.id = a.source_id"
            "  WHERE a.item_id = i.id AND so.auto_summaries)"
            + ("" if item_id is None else " AND i.id = :item"),
            {"user": user_id, "lang": lang, "since": since, "item": item_id},
        )

    def _eligible(self) -> list[tuple[int, int]]:
        """The (user, article) pairs to summarize, best first, and the counts
        of the articles left out by each rule."""
        db = self._db
        skipped: Counter[str] = Counter()
        # Score (-1 without one: after those with one), seen, item, user.
        found: list[tuple[float, str, int, int]] = []
        failed: set[int] = set()
        counted: dict[tuple[int, str | None], int] = {}
        for [user_id] in db.execute("SELECT id FROM users ORDER BY id").fetchall():
            lang = output_language(db, user_id).tag
            rows = self._candidates(user_id, lang)
            # Each story's member with the most text, among those left.
            best: dict[int, tuple[int, int, str, float]] = {}
            for item_id, story, seen, read, text_hash, score, summarized in rows:
                if read:
                    skipped["read"] += 1
                elif item_id in self._failed:
                    # Once per article, whichever users it is left out for.
                    if item_id not in failed:
                        failed.add(item_id)
                        skipped["failed"] += 1
                elif summarized:
                    skipped["summarized"] += 1
                elif (item_id, text_hash) in self._too_long:
                    skipped["too_long"] += 1
                else:
                    chars = self._chars(item_id, text_hash, counted)
                    other = best.get(story)
                    if other is not None:
                        skipped["same_story"] += 1
                        # Equal ones: the first article.
                        if (other[1], -other[0]) >= (chars, -item_id):
                            continue
                    best[story] = (
                        item_id,
                        chars,
                        seen,
                        -1.0 if score is None else score,
                    )
            for item_id, chars, seen, score in best.values():
                if chars < MIN_CHARS:
                    skipped["too_short"] += 1
                else:
                    found.append((score, seen, item_id, user_id))
        self.skipped = {rule: skipped[rule] for rule in RULES}
        self._counted = counted
        # Best score first, then newest first, then by id.
        found.sort(key=lambda row: row[2])
        found.sort(key=lambda row: row[:2], reverse=True)
        return [(user_id, item_id) for *_, item_id, user_id in found]

    def _chars(
        self, item_id: int, text_hash: str | None, counted: dict[tuple, int]
    ) -> int:
        """The length of the article's plain text, kept from the last pass
        while its text is the same."""
        key = (item_id, text_hash)
        if key not in counted:
            chars = self._counted.get(key)
            if chars is None:
                [text_z] = self._db.execute(
                    "SELECT t.content_md_z"
                    " FROM items i LEFT JOIN item_texts t ON t.item_id = i.id"
                    " WHERE i.id = ?",
                    (item_id,),
                ).fetchone()
                chars = len(plain_text(decompress(text_z))) if text_z else 0
            counted[key] = chars
        return counted[key]


def text_setting(db: sqlite3.Connection) -> tuple | None:
    """The text model and its provider as they are now: a change resumes a
    paused loop. None without a text model."""
    row = db.execute(
        "SELECT m.provider_id, m.model, m.max_input_tokens, m.extra_instructions,"
        " m.extra_json, m.routing, p.base_url, p.api_key_enc FROM ai_models m"
        " JOIN providers p ON p.id = m.provider_id"
        " WHERE m.kind = 'text' AND m.model IS NOT NULL"
    ).fetchone()
    return tuple(row) if row else None
