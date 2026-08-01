"""The Linq fake — lives in `app/` because the APP uses it, not just tests.

With no `LINQ_API_KEY`, or with nobody bound to a phone, the notifier falls
back to this and says so. Same reasoning as `app/clients/prava/fake.py` and
`app/clients/inventory/fake.py`.

⚠️ IT MUST NEVER LOOK LIKE A REAL SEND. Every message it "sends" is logged as
`linq.FAKE_send` and kept in `.sent` for tests. Nothing in the product may
report a fake message as delivered.
"""

from __future__ import annotations

import structlog

from app.clients.linq.base import SentMessage

log = structlog.get_logger("app.clients.linq.fake")


class FakeLinqClient:
    """Records instead of sending. Deterministic ids so tests can assert."""

    def __init__(self, *, fail_with: Exception | None = None) -> None:
        self.sent: list[dict] = []
        self._fail_with = fail_with
        self._n = 0

    @property
    def provider(self) -> str:
        # NOT "linq". Anything that logs or stores the provider must make the
        # difference obvious downstream.
        return "fake-linq"

    async def send_text(
        self, *, to: str, text: str, idempotency_key: str | None = None
    ) -> SentMessage:
        if self._fail_with is not None:
            raise self._fail_with

        # Honour idempotency the way the real API does: the same key returns
        # the original message rather than sending a second one.
        if idempotency_key:
            for prior in self.sent:
                if prior["idempotency_key"] == idempotency_key:
                    return prior["result"]

        self._n += 1
        result = SentMessage(
            message_id=f"fake-msg-{self._n}",
            chat_id=f"fake-chat-{to}",
            service="fake",
        )
        self.sent.append(
            {
                "to": to,
                "text": text,
                "idempotency_key": idempotency_key,
                "result": result,
            }
        )
        log.info("linq.FAKE_send", to=to, chars=len(text), message_id=result.message_id)
        return result

    def last_text(self) -> str | None:
        return self.sent[-1]["text"] if self.sent else None

    async def aclose(self) -> None:
        return None
