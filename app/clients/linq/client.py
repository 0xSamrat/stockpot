"""The real Linq client.

Base URL `https://api.linqapp.com/api/partner/v3`. **There is no separate
sandbox host** — sandbox is a property of the token, not the URL. Verified
against the OpenAPI spec, whose `servers` block has exactly one entry.

TWO THINGS THE QUICKSTART GETS WRONG, both of which cost an afternoon:

1. `POST /v3/chats/{id}/messages` needs the body WRAPPED in `message`. The
   Quickstart shows a bare `{"parts": [...]}`; the canonical spec marks
   `message` as required and every spec example wraps it. We wrap.

2. `idempotency_key` goes INSIDE the `message` object, not in an HTTP header.
   (`POST /v3/messages` also accepts an `Idempotency-Key` header, but the
   in-body form works everywhere, so we use only that.)

We send with `POST /v3/messages` using `to` and NO `from`, which is what Linq's
own best-practices audit prompt requires: Linq then picks the line, balances
across the pool and fails over off a flagged number by itself.
"""

from __future__ import annotations

import httpx
import structlog

from app.clients.linq.base import LinqError, SentMessage
from app.config import get_settings

log = structlog.get_logger("app.clients.linq")

BASE_URL = "https://api.linqapp.com/api/partner/v3"
DEFAULT_TIMEOUT = 15.0

# Linq caps a single text part at 10,000 characters. We are nowhere near that,
# but truncating is better than a 400 in front of a judge.
MAX_TEXT = 10_000


class HttpLinqClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str = BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        settings = get_settings()
        key = api_key or settings.linq_api_key
        if not key:
            raise LinqError("Linq is not configured: set LINQ_API_KEY")
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
        )

    @property
    def provider(self) -> str:
        return "linq"

    async def _post(self, path: str, body: dict) -> dict:
        try:
            r = await self._client.post(path, json=body)
        except httpx.HTTPError as exc:
            raise LinqError(f"POST {path} failed: {exc}") from exc
        if r.status_code >= 400:
            # Their message is more useful than ours. In particular 403 with
            # code 2008 means "they have not texted you first" — the single
            # most likely failure in sandbox, and unmistakable in the log.
            raise LinqError(f"{path} -> {r.status_code}: {r.text[:400]}")
        return r.json() or {}

    async def send_text(
        self, *, to: str, text: str, idempotency_key: str | None = None
    ) -> SentMessage:
        """Send a plain text message, letting Linq choose the line and route.

        Falls back through iMessage -> RCS -> SMS on its own; we never pin
        `preferred_service`, because pinning `iMessage` means NO fallback at
        all and a silent failure for anyone not on an iPhone.
        """
        message: dict = {"parts": [{"type": "text", "value": text[:MAX_TEXT]}]}
        if idempotency_key:
            message["idempotency_key"] = idempotency_key[:255]

        body = await self._post("/messages", {"to": [to], "message": message})

        sent = body.get("message") or {}
        result = SentMessage(
            message_id=sent.get("id", ""),
            chat_id=body.get("chat_id", ""),
            service=sent.get("service"),
            raw=body,
        )
        log.info(
            "linq.sent",
            to=_redact(to),
            message_id=result.message_id,
            chat_id=result.chat_id,
            # NULL on the initial response by design — confirmed later on the
            # message.sent webhook. Not an error.
            service=result.service,
            reason=(body.get("from_selection") or {}).get("reason"),
        )
        return result

    async def list_numbers(self) -> list[dict]:
        """Our own lines. Used by `make check` to prove the key still works."""
        try:
            r = await self._client.get("/phone_numbers")
        except httpx.HTTPError as exc:
            raise LinqError(f"GET /phone_numbers failed: {exc}") from exc
        if r.status_code >= 400:
            raise LinqError(f"/phone_numbers -> {r.status_code}: {r.text[:300]}")
        return (r.json() or {}).get("phone_numbers", [])

    async def subscribe_webhook(self, *, target_url: str, events: list[str]) -> dict:
        """Register a webhook. The `signing_secret` comes back ONCE and can
        never be retrieved again — rotating it means delete and recreate."""
        return await self._post(
            "/webhook-subscriptions",
            {"target_url": target_url, "subscribed_events": events},
        )

    async def list_webhooks(self) -> list[dict]:
        try:
            r = await self._client.get("/webhook-subscriptions")
        except httpx.HTTPError as exc:
            raise LinqError(f"GET /webhook-subscriptions failed: {exc}") from exc
        if r.status_code >= 400:
            raise LinqError(
                f"/webhook-subscriptions -> {r.status_code}: {r.text[:300]}"
            )
        body = r.json() or {}
        return body.get("webhook_subscriptions") or body.get("subscriptions") or []

    async def delete_webhook(self, subscription_id: str) -> None:
        try:
            r = await self._client.delete(f"/webhook-subscriptions/{subscription_id}")
        except httpx.HTTPError as exc:
            raise LinqError(f"DELETE webhook failed: {exc}") from exc
        if r.status_code >= 400 and r.status_code != 404:
            raise LinqError(f"delete webhook -> {r.status_code}: {r.text[:300]}")

    async def aclose(self) -> None:
        await self._client.aclose()


def _redact(handle: str) -> str:
    """Phone numbers are personal data and the log is a product feature that
    people will read on a screen. Keep the country code and the last two."""
    return f"{handle[:3]}…{handle[-2:]}" if len(handle) > 6 else "…"
