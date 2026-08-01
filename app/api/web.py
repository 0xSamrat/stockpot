"""Serving the two pages.

Read from disk on every request in dev so a tweak shows up on refresh without
restarting the app. At 2am before a demo that matters more than a microsecond.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import HTMLResponse, StreamingResponse

from app.api.events import broadcaster

WEB_DIR = Path(__file__).resolve().parents[1] / "web"

router = APIRouter(tags=["web"])


def _page(name: str) -> HTMLResponse:
    path = WEB_DIR / name
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{name} is missing")
    return HTMLResponse(path.read_text())


@router.get("/", response_class=HTMLResponse)
async def dashboard() -> HTMLResponse:
    """The live market. What is on screen when a judge arrives."""
    return _page("dashboard.html")


@router.get("/judge", response_class=HTMLResponse)
async def judge_mode() -> HTMLResponse:
    """P10-02. A stranger types a shortage and watches six agents bid."""
    return _page("judge.html")


@router.get("/handover", response_class=HTMLResponse)
async def handover() -> HTMLResponse:
    """Beat 4. The code, the doorstep and the charge, both parties on screen."""
    return _page("fulfilment.html")


@router.get("/events")
async def events() -> StreamingResponse:
    """Server-Sent Events. ONE reader fans out to every browser in memory —
    a consumer group per browser would make them steal each other's messages
    and each see about half the market. See app/api/events.py."""
    return StreamingResponse(
        broadcaster.subscribe(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            # Stops nginx buffering the stream into uselessness if this ever
            # sits behind a proxy.
            "X-Accel-Buffering": "no",
        },
    )
