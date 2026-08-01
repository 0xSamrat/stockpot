"""The Linq interface — one phone number, one human.

Types are plain dataclasses so the whole notification path can be tested with
no network and no database.

⚠️ SHAPES ARE FROM THE REAL API, NOT FROM MEMORY (CLAUDE.md rule 4).
Verified 31 Jul against `https://api.linqapp.com/api/partner/v3` and the
canonical OpenAPI spec at `https://cdn.linqapp.com/openapi/linq-api-v3.yaml`.
Recorded responses live in `tests/fixtures/linq/`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol, runtime_checkable

# Standard Webhooks. Linq signs `{webhook-id}.{webhook-timestamp}.{body}` with
# HMAC-SHA256 and sends the result base64-encoded as `v1,<sig>`.
SIGNATURE_HEADER = "webhook-signature"
ID_HEADER = "webhook-id"
TIMESTAMP_HEADER = "webhook-timestamp"

# Pin the payload version. Linq's older `2025-01-01` shape is COMPLETELY
# different (data.chat_id / data.from / data.message.parts) — inheriting
# "latest at creation time" would silently rewrite every field we read.
WEBHOOK_VERSION = "2026-02-03"

# The events we subscribe to. Deliberately short: `message.received` carries
# YES/NO and binds a handle, `reaction.added` carries the 👍, and the rest
# tells us a send actually landed.
SUBSCRIBED_EVENTS = (
    "message.received",
    "reaction.added",
    "message.sent",
    "message.delivered",
    "message.failed",
)

# A 👍 arrives as `like`. `love` is the heart — treat it as a yes too, because
# nobody reading a demo prompt distinguishes them.
APPROVE_REACTIONS = frozenset({"like", "love"})
REJECT_REACTIONS = frozenset({"dislike"})

# The text fallback, for Android, SMS, or anyone who does not know tapbacks
# exist. Matched case-insensitively after stripping.
APPROVE_WORDS = frozenset({"yes", "y", "ok", "okay", "approve", "approved", "go"})
REJECT_WORDS = frozenset({"no", "n", "reject", "rejected", "stop", "cancel"})

# ⚠️ AN EMOJI SENT AS A MESSAGE IS NOT A TAPBACK.
#
# Found live on 31 Jul: the owner was asked to approve, and replied 👍 as an
# ordinary message. It arrived as `message.received` with one character, and
# the word list ignored it — the approval sat pending until it expired.
#
# Long-pressing a bubble to leave a tapback is a gesture plenty of people have
# never used, and on a demo stage nobody is going to discover it under
# pressure. Typing the emoji IS the obvious way to say yes, so it has to count.
APPROVE_EMOJI = frozenset("👍✅👌🙌💯🆗☑️✔️❤️😍🔥")
REJECT_EMOJI = frozenset("👎❌🚫⛔🛑")


class LinqError(Exception):
    """Any refusal from Linq, carrying their own message."""


@dataclass(frozen=True, slots=True)
class SentMessage:
    """What came back from a send."""

    message_id: str
    chat_id: str
    # `service` is NULL on the initial response — Linq confirms the transport
    # later, on the `message.sent` / `message.delivered` webhook. Do not treat
    # None as "failed"; it means "not yet known".
    service: str | None = None
    raw: dict = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class InboundMessage:
    """Someone texted us. In sandbox this ALWAYS happens before we can send."""

    message_id: str
    chat_id: str
    handle: str  # E.164, e.g. "+919876543210"
    text: str
    service: str | None
    sent_at: datetime | None


@dataclass(frozen=True, slots=True)
class InboundReaction:
    """A tapback. `reaction_type` is like|love|dislike|laugh|emphasize|question,
    or `custom` with a `custom_emoji`."""

    message_id: str  # the message REACTED TO — how we find the approval
    chat_id: str
    handle: str
    reaction_type: str
    custom_emoji: str | None = None


@runtime_checkable
class LinqClient(Protocol):
    """Implementations: `HttpLinqClient` (real) and `FakeLinqClient`."""

    @property
    def provider(self) -> str: ...

    async def send_text(
        self, *, to: str, text: str, idempotency_key: str | None = None
    ) -> SentMessage: ...

    async def aclose(self) -> None: ...


def classify_reply(text: str) -> bool | None:
    """YES -> True, NO -> False, anything else -> None.

    Only the FIRST word is considered, so "yes please, go ahead" still counts
    while a sentence merely containing "no" does not flip an approval. Nothing
    clever: a wrong guess here spends someone's money.
    """
    cleaned = text.strip().lower().lstrip("\"'").rstrip(".!,\"'")
    if not cleaned:
        return None

    # Emoji first — a message that is nothing but 👍 is a yes, and it never
    # matches a word. Checked over the WHOLE message so "👍👍" counts too.
    stripped = "".join(cleaned.split())
    if stripped and all(ch in APPROVE_EMOJI for ch in stripped):
        return True
    if stripped and all(ch in REJECT_EMOJI for ch in stripped):
        return False
    # A message that merely CONTAINS a thumb, e.g. "👍 go ahead", still counts.
    if any(ch in APPROVE_EMOJI for ch in cleaned) and not any(
        ch in REJECT_EMOJI for ch in cleaned
    ):
        return True
    if any(ch in REJECT_EMOJI for ch in cleaned) and not any(
        ch in APPROVE_EMOJI for ch in cleaned
    ):
        return False

    first = cleaned.split()[0].strip(".,!?")
    if first in APPROVE_WORDS:
        return True
    if first in REJECT_WORDS:
        return False
    return None


def classify_reaction(
    reaction_type: str, custom_emoji: str | None = None
) -> bool | None:
    """👍 -> True, 👎 -> False, anything else -> None."""
    if reaction_type in APPROVE_REACTIONS:
        return True
    if reaction_type in REJECT_REACTIONS:
        return False
    if reaction_type == "custom" and custom_emoji:
        if custom_emoji in {"👍", "✅", "👌", "🙌", "💯"}:
            return True
        if custom_emoji in {"👎", "❌", "🚫"}:
            return False
    return None
