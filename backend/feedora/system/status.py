"""`GET /api/status`, polled by the frontend every 60 s. Unread counts, jobs and
notices join it with their features."""

from importlib.metadata import version

from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter()
VERSION = version("feedora")


class Status(BaseModel):
    # The frontend compares it with its own to offer a reload after an update.
    version: str
    # An IANA name, e.g. Europe/Paris; the server never formats dates itself.
    time_zone: str


@router.get("/status")
async def status(request: Request) -> Status:
    return Status(version=VERSION, time_zone=request.app.state.config.tz.key)
