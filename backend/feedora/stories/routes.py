"""A story's members, and "Not the same story" to split a wrong match."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from feedora.auth.sessions import Session, require_session
from feedora.core.db import transaction
from feedora.items.reader import ItemId
from feedora.items.state import check_item
from feedora.stories.matching import leave_story
from feedora.stories.members import StoryMember, story_members

router = APIRouter()


class Story(BaseModel):
    # The story's other visible articles, the most similar first; empty for an
    # article alone in its story.
    members: list[StoryMember]


class LeftStory(BaseModel):
    # False when it was read only because its story was opened.
    read: bool


@router.get("/items/{item_id}/story")
async def get_story(
    item_id: ItemId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> Story:
    """The other articles of the article's story, with their sources."""
    db = request.app.state.db.reader
    check_item(db, item_id)
    vectors = request.app.state.embeddings.vectors
    return Story(members=story_members(db, session.user_id, item_id, vectors))


@router.post("/items/{item_id}/not-same-story")
async def not_same_story(
    item_id: ItemId,
    request: Request,
    session: Annotated[Session, Depends(require_session)],
) -> LeftStory:
    """Gives the article a story of its own. If it was read only because its
    story was opened, it becomes unread again."""
    db = request.app.state.db.writer
    with transaction(db):
        check_item(db, item_id)
        leave_story(db, item_id)
        db.execute(
            "UPDATE item_state SET read_at = NULL, read_via = NULL"
            " WHERE user_id = ? AND item_id = ? AND read_via = 'cluster'",
            (session.user_id, item_id),
        )
        [read] = db.execute(
            "SELECT EXISTS (SELECT 1 FROM item_state WHERE user_id = ?"
            " AND item_id = ? AND read_at IS NOT NULL)",
            (session.user_id, item_id),
        ).fetchone()
    return LeftStory(read=bool(read))
