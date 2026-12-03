"""Delete AI outputs (Settings > Danger zone): every summary and translation
and the user's chats, after a confirmation that shows how many. Articles stay,
and so does `llm_usage`, the record of what was paid (architecture §11.3)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from feedora.auth.sessions import Session, require_session
from feedora.core.db import snapshot, transaction

router = APIRouter(prefix="/ai/outputs")


class AiOutputs(BaseModel):
    summaries: int
    translations: int
    chats: int


@router.get("")
async def count_outputs(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> AiOutputs:
    """How many summaries, translations and chats Delete AI outputs would
    delete."""
    db = request.app.state.db.reader
    with snapshot(db):
        [summaries] = db.execute("SELECT count(*) FROM summaries").fetchone()
        [translations] = db.execute("SELECT count(*) FROM translations").fetchone()
        [chats] = db.execute(
            "SELECT count(*) FROM chats WHERE user_id = ?", (session.user_id,)
        ).fetchone()
    return AiOutputs(summaries=summaries, translations=translations, chats=chats)


@router.delete("", status_code=204)
async def delete_outputs(
    request: Request, session: Annotated[Session, Depends(require_session)]
) -> None:
    """Delete every summary and translation and the user's chats, in one
    transaction."""
    db = request.app.state.db.writer
    with transaction(db):
        db.execute("DELETE FROM summaries")
        db.execute("DELETE FROM translations")
        db.execute("DELETE FROM chats WHERE user_id = ?", (session.user_id,))
