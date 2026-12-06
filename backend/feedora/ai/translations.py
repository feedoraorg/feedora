"""`POST /api/items/{id}/translation`: the article's title and text in another
language, on the Text generation model, streamed as it is written and stored
when it ends (architecture §11.10). Translating into a language again
replaces that language's translation; one left before its end is not kept.

The text is translated whole, never shortened: its Markdown is split into
blocks at blank lines, and runs of blocks into batches of about
`BATCH_TOKENS`, each one call. Code blocks, and blocks of nothing but links
and images, are kept as written and not sent. A batch whose answer doesn't
keep exactly its link and image addresses is kept as written too, so a model
can't lose or rewrite one.

The stream sends `delta` events (`{"text"}`) as a batch is written, then a
`part` (`{"index", "text"}`, the first batch's with its `title`) with each
run of the text as it will be stored, which replaces what its deltas showed
(the runs are joined by line breaks);
then `done` (tokens, cost and the stored translation) or `error`. Over
`ASK_ABOVE_TOKENS`, the stream's only event is `confirm`, as for a summary.

A translation made on the reader's device (`device`) brings its runs, as
`GET …/translation/runs` gives them: each one that keeps its addresses is
kept, the others go to the provider, and nothing asks first."""

import logging
import re
import sqlite3
from collections.abc import AsyncGenerator, Iterator
from contextlib import aclosing
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict

from feedora import prompts
from feedora.ai.calls import call, mark_ai_action
from feedora.ai.client import Client, ProviderError, Target, Usage
from feedora.ai.language import output_language
from feedora.ai.models import read_target
from feedora.ai.summaries import ask, asks, sized
from feedora.ai.tasks import TRANSLATION, Language, LimitTooSmall, estimate_tokens
from feedora.auth.sessions import Session, require_session
from feedora.core.db import db_time, transaction
from feedora.core.problems import Problem
from feedora.core.settings import OutputLanguage
from feedora.core.sse import EventStream, event
from feedora.items.listing import MAX_ID
from feedora.items.storage import decompress

log = logging.getLogger(__name__)

router = APIRouter()

BATCH_TOKENS = 1_500
"""The most estimated tokens of text in one call, unless one block is bigger:
about 900 words of English, a first screen written within seconds, and an
answer far under any model's output limit."""

# A fence line, opening or closing a code block: 3 backticks or more without
# one after them (else an inline code span), or 3 tildes or more.
_FENCE = re.compile(r" {0,3}(`{3,}(?=[^`]*$)|~{3,})")
# A list item's marker.
_ITEM = re.compile(r"\s*(?:[-*+]|\d{1,9}[.)])(?:\s|$)")
# Every address a link or an image of the text can have, as GFM renders them:
# an inline target, a reference definition's, an autolink, a bare address
# or email. The check compares them, so a model can't add or change one.
_ADDRESS = re.compile(
    r"\]\(\s*<?([^)\s>]*)"
    r"|^ {0,3}\[[^\]]+\]:[ \t]*<?([^\s>]+)"
    r"|((?:(?:https?|ftp|mailto|tel|data|javascript|file):|www\.)[^\s<>()\[\]]+)"
    r"|([\w.+-]+@[\w-]+(?:\.[\w-]+)+)",
    re.IGNORECASE | re.MULTILINE,
)
_LINKS = re.compile(r"!?\[[^\]]*\]\([^)]*\)|<[a-z][a-z0-9+.-]*:[^>\s]*>", re.I)
# A heading line of the title's level.
_TITLE = re.compile(r"^# ", re.MULTILINE)


class DeviceTranslation(BaseModel):
    """A translation made by the browser's own translator."""

    model_config = ConfigDict(extra="forbid")

    # The article's text hash the runs were given with.
    text_hash: str | None
    title: str
    # One per run of `GET …/translation/runs`: the run translated, or null
    # for a kept run or one the device didn't translate.
    runs: list[str | None]


class Asked(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The target, as the AI output language setting takes one; that setting's
    # language when left out.
    language: OutputLanguage | None = None
    # The reader agreed to the size a `confirm` event gave.
    confirmed: bool = False
    device: DeviceTranslation | None = None


class RunOut(BaseModel):
    text: str
    # Translated, else kept as written.
    translated: bool


class TranslationRuns(BaseModel):
    """What a device translates: the title and the translated runs."""

    title: str
    text_hash: str | None
    runs: list[RunOut]


class ArticleTranslation(BaseModel):
    # The target language's tag.
    lang: str
    title: str
    # Markdown, as the article's text.
    text: str
    model: str
    created_at: datetime
    # The article's text changed since.
    text_changed: bool


class TranslationDone(BaseModel):
    """The `done` event's data: totals over the batches."""

    tokens_in: int
    tokens_out: int
    # USD; null when a batch's is unknown.
    cost: float | None
    translation: ArticleTranslation


@dataclass(frozen=True)
class Run:
    """A run of the text, in order: a batch to translate, or what is kept."""

    source: str
    translated: bool


def blocks(markdown: str) -> Iterator[tuple[str, bool]]:
    """The text as blocks and the runs of blank lines between them, in order,
    each with whether it is translated: joined by line breaks, they are the
    text again. A fenced code block is one block, blank lines and all; a fence
    left open runs to the end."""
    lines = markdown.split("\n")
    i = 0
    while i < len(lines):
        if not lines[i].strip():
            start = i
            while i < len(lines) and not lines[i].strip():
                i += 1
            yield "\n".join(lines[start:i]), False
            continue
        start = i
        fence = _FENCE.match(lines[i])
        if fence:
            mark = fence[1]
            i += 1
            while i < len(lines) and not _closes(lines[i], mark):
                i += 1
            i = min(i + 1, len(lines))
            yield "\n".join(lines[start:i]), False
            continue
        while i < len(lines) and lines[i].strip() and not _FENCE.match(lines[i]):
            i += 1
        block = lines[start:i]
        text = "\n".join(block)
        yield (
            text,
            bool(_LINKS.sub("", text).strip(" \t\n*_>-|#")) and not _indented(block),
        )


def _indented(block: list[str]) -> bool:
    """An indented code block: every line 4 spaces or a tab in, and no list
    item, whose continuation lines are indented too."""
    return not _ITEM.match(block[0]) and all(
        line.startswith(("    ", "\t")) for line in block
    )


def _closes(line: str, mark: str) -> bool:
    stripped = line.strip()
    return (
        len(line) - len(line.lstrip(" ")) <= 3
        and stripped.startswith(mark[0] * len(mark))
        and not stripped.strip(mark[0])
    )


def runs(markdown: str) -> list[Run]:
    """The text as runs, joined by line breaks as its blocks are: batches of
    blocks to translate, up to `BATCH_TOKENS` each unless one block is bigger,
    and what is kept between them. A batch holds the blank lines between its
    blocks, never those around it."""
    found: list[tuple[bool, list[str]]] = []
    blank: list[str] = []

    def keep(pieces: list[str]) -> None:
        if found and not found[-1][0]:
            found[-1][1].extend(pieces)
        else:
            found.append((False, list(pieces)))

    for piece, translated in blocks(markdown):
        if not piece.strip():
            blank.append(piece)
            continue
        if translated and found and found[-1][0]:
            joined = "\n".join([*found[-1][1], *blank, piece])
            if estimate_tokens(joined) <= BATCH_TOKENS:
                found[-1][1].extend([*blank, piece])
                blank.clear()
                continue
        if blank:
            keep(blank)
        if translated:
            found.append((True, [piece]))
        else:
            keep([piece])
        blank.clear()
    if blank:
        keep(blank)
    return [Run("\n".join(pieces), translated) for translated, pieces in found]


@dataclass(frozen=True)
class Plan:
    item_id: int
    title: str
    runs: list[Run]
    prompts: list[str | None]
    """Each run's prompt; none for what is kept."""
    language: Language
    prompt_hash: str
    text_hash: str | None
    device: list[str | None] | None = None
    """Each run as the device translated it, for a device translation."""


DEVICE = "device"
"""The model a translation made wholly on the device is stored with."""


def _article(db: sqlite3.Connection, item_id: int) -> tuple[str, str, str | None]:
    """The article's title, text and text hash; a problem without text."""
    row = db.execute(
        "SELECT i.title, t.content_md_z, i.text_hash"
        " FROM items i LEFT JOIN item_texts t ON t.item_id = i.id WHERE i.id = ?",
        (item_id,),
    ).fetchone()
    if row is None:
        raise Problem(404, "not_found", "This article doesn't exist.")
    title, text_z, text_hash = row
    text = decompress(text_z) if text_z is not None else ""
    if not text.strip():
        raise Problem(409, "no_text", "This article has no text to translate.")
    return " ".join(title.split()), text, text_hash


@router.get("/items/{item_id}/translation/runs")
async def translation_runs(
    item_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    request: Request,
    _: Annotated[Session, Depends(require_session)],
) -> TranslationRuns:
    title, text, text_hash = _article(request.app.state.db.reader, item_id)
    return TranslationRuns(
        title=title,
        text_hash=text_hash,
        runs=[RunOut(text=run.source, translated=run.translated) for run in runs(text)],
    )


@router.post(
    "/items/{item_id}/translation",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def translate(
    item_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    request: Request,
    session: Annotated[Session, Depends(require_session)],
    asked: Annotated[Asked | None, Body()] = None,
) -> EventStream:
    state = request.app.state
    db = state.db.writer
    title, text, text_hash = _article(db, item_id)
    picked = asked.language if asked else None
    language = (
        Language(picked.tag, picked.name)
        if picked
        else output_language(db, session.user_id)
    )
    if asked and asked.device:
        article = (title, text, text_hash)
        return _from_device(request, session, item_id, article, language, asked.device)
    target, setting = read_target(db, state.secrets, TRANSLATION.model)
    plan = planned(
        item_id, title, text, language, setting.extra_instructions, text_hash
    )
    tokens = 0
    for run, prompt in zip(plan.runs, plan.prompts, strict=True):
        if prompt is None:
            continue
        size = estimate_tokens(prompt)
        # The first batch's answer has the title too.
        answer = TRANSLATION.output_room(f"# {title}\n\n{run.source}")
        if size + answer > setting.max_input_tokens:
            raise LimitTooSmall("text")
        tokens += size
    size = sized(setting, tokens)
    if not (asked and asked.confirmed) and asks(size):
        return EventStream(ask(size))
    if mark_ai_action(db, session.user_id, item_id):
        state.retrain.soon(session.user_id)
    return EventStream(stream_translation(state.ai_client, db, target, plan))


def _from_device(
    request: Request,
    session: Session,
    item_id: int,
    article: tuple[str, str, str | None],
    language: Language,
    device: DeviceTranslation,
) -> EventStream:
    """Keeps each device run that keeps its source's addresses; the others
    go to the provider, without the title, or stay as written when no Text
    generation model is set up. The title is the device's, else as written."""
    state = request.app.state
    db = state.db.writer
    title, text, text_hash = article
    found = runs(text)
    if device.text_hash != text_hash or len(device.runs) != len(found):
        raise Problem(
            409, "text_changed", "The article's text changed: translate it again."
        )
    done: list[str | None] = [
        run.source
        if not run.translated
        else _indented_as(run.source, answer)
        if answer is not None and _keeps(run.source, answer)
        else None
        for run, answer in zip(found, device.runs, strict=True)
    ]
    target, extra, limit = None, "", 0
    if None in done:
        try:
            target, setting = read_target(db, state.secrets, TRANSLATION.model)
        except Problem as error:
            if error.code != "ai_not_configured":
                raise
        else:
            extra, limit = setting.extra_instructions, setting.max_input_tokens
    prompts_: list[str | None] = []
    for index, run in enumerate(found):
        if done[index] is None and target is None:
            done[index] = run.source
        prompts_.append(
            None
            if done[index] is not None
            else TRANSLATION.prompt(
                text=run.source,
                first=False,
                language=language,
                extra_instructions=extra,
            ).text
        )
    for run, prompt in zip(found, prompts_, strict=True):
        if (
            prompt is not None
            and estimate_tokens(prompt) + TRANSLATION.output_room(run.source) > limit
        ):
            raise LimitTooSmall("text")
    plan = Plan(
        item_id=item_id,
        title=" ".join(device.title.split()) or title,
        runs=found,
        prompts=prompts_,
        language=language,
        prompt_hash=prompts.prompt_hash(TRANSLATION.template, extra),
        text_hash=text_hash,
        device=done,
    )
    if mark_ai_action(db, session.user_id, item_id):
        state.retrain.soon(session.user_id)
    return EventStream(stream_translation(state.ai_client, db, target, plan))


def planned(
    item_id: int,
    title: str,
    text: str,
    language: Language,
    extra_instructions: str,
    text_hash: str | None,
) -> Plan:
    """The runs and their prompts; the title goes first in the first batch,
    alone when the text has nothing to translate."""
    found = runs(text)
    title = " ".join(title.split())
    if not any(run.translated for run in found):
        if not title:
            raise Problem(409, "no_text", "This article has no text to translate.")
        found.insert(0, Run("", True))
    prompts_: list[str | None] = []
    first = True
    for run in found:
        if not run.translated:
            prompts_.append(None)
            continue
        source = f"# {title}\n\n{run.source}".rstrip() if first else run.source
        prompts_.append(
            TRANSLATION.prompt(
                text=source,
                first=first,
                language=language,
                extra_instructions=extra_instructions,
            ).text
        )
        first = False
    return Plan(
        item_id=item_id,
        title=title,
        runs=found,
        prompts=prompts_,
        language=language,
        prompt_hash=prompts.prompt_hash(TRANSLATION.template, extra_instructions),
        text_hash=text_hash,
    )


def checked(source: str, answer: str, first: bool) -> tuple[str | None, str]:
    """The batch's title (first batch only) and text: the answer, or the
    source when the answer doesn't keep exactly the source's addresses, or,
    in the first batch, doesn't start with the title as a `# ` heading and
    hold one more such heading than the source. A source that starts
    indented starts so in the answer too."""
    title = None
    if first:
        head, _, rest = answer.partition("\n")
        headings = len(_TITLE.findall(answer)) == len(_TITLE.findall(source)) + 1
        if not (head.startswith("# ") and headings):
            return None, source
        title, answer = head[2:].strip() or None, rest.lstrip("\n")
    if not _keeps(source, answer):
        return title, source
    return title, _indented_as(source, answer)


def _keeps(source: str, answer: str) -> bool:
    """Whether `answer` keeps exactly the source's addresses, and has text
    when the source has."""
    return _addresses(answer) == _addresses(source) and bool(
        answer.strip() or not source.strip()
    )


def _indented_as(source: str, answer: str) -> str:
    """`answer`, starting indented as `source` starts."""
    indent = source[: len(source) - len(source.lstrip(" \t"))]
    return indent + answer.lstrip(" \t")


def _addresses(text: str) -> list[str]:
    return sorted("".join(groups) for groups in _ADDRESS.findall(text))


async def stream_translation(
    client: Client, db: sqlite3.Connection, target: Target | None, plan: Plan
) -> AsyncGenerator[str]:
    """Each batch, one call after the other; stored when the last one ends.
    A device translation's title comes with its first run."""
    texts: list[str] = []
    title = plan.title
    tokens_in = tokens_out = 0
    cost: float | None = 0.0
    model = None
    first = plan.device is None
    try:
        for index, (run, prompt) in enumerate(
            zip(plan.runs, plan.prompts, strict=True)
        ):
            if prompt is None:
                text = plan.device[index] if plan.device else None
                texts.append(run.source if text is None else text)
                kept: dict[str, object] = {"index": index, "text": texts[-1]}
                if plan.device is not None and index == 0:
                    kept["title"] = title
                yield event("part", kept)
                continue
            assert target is not None
            usage, pieces = Usage(), []
            messages = [{"role": "user", "content": prompt}]
            async with aclosing(
                call(
                    client,
                    db,
                    TRANSLATION,
                    target,
                    messages,
                    usage=usage,
                    item_id=plan.item_id,
                )
            ) as deltas:
                async for delta in deltas:
                    pieces.append(delta)
                    yield event("delta", {"text": delta})
            answer = TRANSLATION.parse("".join(pieces))
            if not answer:
                raise ProviderError("ai_bad_response", "The model wrote nothing.")
            named, text = checked(run.source, answer, first)
            tokens_in += usage.tokens_in
            tokens_out += usage.tokens_out
            cost = None if cost is None or usage.cost is None else cost + usage.cost
            model = usage.model
            data: dict[str, object] = {"index": index, "text": text}
            if first:
                title = named or plan.title
            if first or (plan.device is not None and index == 0):
                data["title"] = title
            first = False
            if run.source:
                texts.append(text)
            yield event("part", data)
    except Problem as error:
        yield event("error", error.fields())
        return
    try:
        stored = store(db, plan, title, "\n".join(texts), model)
    except sqlite3.Error as error:
        log.error(
            "Translation not stored",
            extra={"fields": {"item_id": plan.item_id, "error": error}},
        )
        yield event("error", {"code": "internal_error", "detail": "Not saved."})
        return
    done = TranslationDone(
        tokens_in=tokens_in, tokens_out=tokens_out, cost=cost, translation=stored
    )
    yield event("done", done.model_dump(mode="json"))


def store(
    db: sqlite3.Connection, plan: Plan, title: str, text: str, model: str | None
) -> ArticleTranslation:
    """Stores the translation; with no `model`, no prompt was sent: it was
    made on the device alone."""
    prompt_hash = plan.prompt_hash if model else ""
    model = model or DEVICE
    created_at = datetime.now(UTC).replace(microsecond=0)
    with transaction(db):
        db.execute(
            "INSERT OR REPLACE INTO translations (item_id, lang, title, text,"
            " model, prompt_hash, text_hash, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                plan.item_id,
                plan.language.tag,
                title,
                text,
                model,
                prompt_hash,
                plan.text_hash,
                db_time(created_at),
            ),
        )
    return ArticleTranslation(
        lang=plan.language.tag,
        title=title,
        text=text,
        model=model,
        created_at=created_at,
        text_changed=False,
    )


def article_translations(
    db: sqlite3.Connection, item_id: int, text_hash: str | None
) -> list[ArticleTranslation]:
    """The article's translations, newest first, flagged against its current
    text hash."""
    rows = db.execute(
        "SELECT lang, title, text, model, created_at, text_hash FROM translations"
        " WHERE item_id = ? ORDER BY created_at DESC, lang",
        (item_id,),
    )
    return [
        ArticleTranslation(
            lang=lang,
            title=title,
            text=text,
            model=model,
            created_at=datetime.fromisoformat(created_at),
            text_changed=made_from != text_hash,
        )
        for lang, title, text, model, created_at, made_from in rows
    ]
