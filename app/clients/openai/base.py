"""The model interface. One question, one answer, never a price."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class LLMError(Exception):
    """Any refusal or failure from the model provider."""


@dataclass(frozen=True, slots=True)
class Verdict:
    """What a model is allowed to return.

    ⚠️ NO PRICE. `app/brain/pricing.py` computes that and it is deterministic.
    A model that could name an amount would be a model that could be talked
    into naming a different one.
    """

    bid: bool
    reasoning: str
    confidence: float
    model: str


@runtime_checkable
class LLMClient(Protocol):
    @property
    def provider(self) -> str: ...

    async def judge(self, *, system: str, user: str) -> Verdict: ...

    async def aclose(self) -> None: ...
