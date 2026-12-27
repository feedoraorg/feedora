# SPDX-License-Identifier: AGPL-3.0-only

"""`GET /healthz`: is the database answering? Jobs and providers are not part of
it, so their failures never make the container restart."""

import logging
import sqlite3

from fastapi import APIRouter, Request, Response

log = logging.getLogger(__name__)
router = APIRouter()


@router.get("/healthz", include_in_schema=False)
async def healthz(request: Request) -> Response:
    try:
        request.app.state.db.reader.execute("SELECT 1").fetchone()
    except sqlite3.Error as e:
        log.warning("Health check failed", extra={"fields": {"error": e}})
        return Response(status_code=503)
    return Response(status_code=200)
