"""The event stream, and nothing else.

⚠️ THE HTML PAGES ARE GONE. `/`, `/judge` and `/handover` used to be served
from `app/web/*.html`; they are now the Next.js app in `web/`, deployed
separately to Vercel. Deleted 1 Aug once the replacement had parity — built
first, removed second, so there was never a moment with no working screen.

What remains here is `/events`, which is not a page: it is the Server-Sent
Events feed the market screen consumes over CORS.
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.api.events import broadcaster

router = APIRouter(tags=["web"])


@router.get("/events")
async def events() -> StreamingResponse:
    """Server-Sent Events. ONE reader fans out to every browser in memory —
    a consumer group per browser would make them steal each other's messages
    and each see about half the market. See app/api/events.py.

    Cross-origin now: the browser is on Vercel, this is on Fly. `EventSource`
    obeys CORS like any other request, so the origin must be listed in
    `CORS_ORIGINS` or the feed never connects.
    """
    return StreamingResponse(
        broadcaster.subscribe(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            # Stops a proxy buffering the stream into uselessness. Fly's edge
            # does not buffer, but this costs nothing and the failure it
            # prevents — a feed that connects and then shows nothing — is
            # miserable to diagnose live.
            "X-Accel-Buffering": "no",
        },
    )
