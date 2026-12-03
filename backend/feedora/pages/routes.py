"""`/api/pages`: save a web page as an article."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from feedora.ai.thread_sites import NoPost
from feedora.ai.threads import Reach
from feedora.auth.sessions import Session, require_session
from feedora.core.problems import Problem
from feedora.embeddings.loop import EMBED_JOB
from feedora.items.extraction import EXTRACT_JOB
from feedora.items.reader import ItemId
from feedora.pages.saving import NotAPage, Unreachable, delete_page, save_page
from feedora.sources.kinds import is_web, with_scheme
from feedora.sources.routes import Source, load_sources

router = APIRouter(prefix="/pages")
# As for sources: longer than any address, a bound on what is read.
MAX_URL_LENGTH = 4096


class ToSave(BaseModel):
    url: str = Field(max_length=MAX_URL_LENGTH)


class SavedPage(BaseModel):
    item_id: int
    # Already an article: it keeps its text and state.
    known: bool
    # The Saved pages source, with its unread count.
    source: Source


@router.post("")
async def save(
    body: ToSave,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> SavedPage:
    """Save the page at `url` in the Saved pages source, unread. Nothing is
    stored when the page can't be fetched or isn't a web page."""
    url = with_scheme(body.url.strip())
    if not is_web(url):
        raise Problem(422, "unsupported_url", "Paste the address of a web page.")
    state = request.app.state
    try:
        saved = await save_page(state.db.writer, Reach.of(state), url)
    except ValueError as error:  # an address url_key can't read
        raise Problem(
            422, "unsupported_url", "Paste the address of a web page."
        ) from error
    except NoPost as error:
        raise Problem(422, "no_post", str(error)) from error
    except Unreachable as error:
        raise Problem(502, "source_unreachable", str(error)) from error
    except NotAPage as error:
        raise Problem(422, "not_a_page", str(error)) from error
    if saved.known:
        # A hidden article shown again is processed as a new arrival.
        state.jobs.wake(EXTRACT_JOB)
    state.jobs.wake(EMBED_JOB)
    [source] = load_sources(state.db.writer, session.user_id, saved.source_id)
    return SavedPage(item_id=saved.item_id, known=saved.known, source=source)


@router.delete("/{item_id}", status_code=204)
async def delete(item_id: ItemId, request: Request) -> None:
    """Delete the saved page: the article goes with its text and state, unless
    another source has it too, where it stays."""
    if not delete_page(request.app.state.db.writer, item_id):
        raise Problem(404, "not_found", "This article isn't in Saved pages.")
