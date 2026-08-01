"""OpenAI over plain httpx.

⚠️ NO NEW DEPENDENCY. `httpx` is already here and every other client in this
project — Prava, Linq, Square — is written the same way. The `openai` package
would be a fourth way of making an HTTP call and a new way to fail on stage
(CLAUDE.md rule 6).

The model answers with a strict JSON object, requested through
`response_format: json_object` so there is no prose to parse out.
"""

from __future__ import annotations

import json

import httpx
import structlog

from app.clients.openai.base import LLMError, Verdict
from app.config import get_settings

log = structlog.get_logger("app.clients.openai")

BASE_URL = "https://api.openai.com/v1"

# ⚠️ HARD CEILING. A model that thinks for twenty seconds during a live demo
# has already lost — the caller falls back to the rules and the market carries
# on. docs/05-RISKS.md: "Live LLM call stalls mid-demo".
DEFAULT_TIMEOUT = 8.0


class OpenAIClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str = BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        settings = get_settings()
        self._key = api_key or settings.openai_api_key
        if not self._key:
            raise LLMError("OpenAI is not configured: set OPENAI_API_KEY")
        self._model = model or settings.openai_model or "gpt-4o-mini"
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=timeout,
            headers={
                "Authorization": f"Bearer {self._key}",
                "Content-Type": "application/json",
            },
        )

    @property
    def provider(self) -> str:
        return "openai"

    @property
    def model(self) -> str:
        return self._model

    async def judge(self, *, system: str, user: str) -> Verdict:
        body = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            # Strict JSON out. Parsing prose is how a demo produces a
            # beautifully worded crash.
            "response_format": {"type": "json_object"},
            # Low, not zero. Identical reasoning from six kitchens reads like
            # a template; a little variety reads like six opinions.
            "temperature": 0.4,
            "max_tokens": 220,
        }
        try:
            r = await self._client.post("/chat/completions", json=body)
        except httpx.HTTPError as exc:
            raise LLMError(f"openai unreachable: {exc}") from exc

        if r.status_code >= 400:
            raise LLMError(f"openai {r.status_code}: {r.text[:300]}")

        try:
            content = r.json()["choices"][0]["message"]["content"]
            parsed = json.loads(content)
        except (KeyError, IndexError, ValueError) as exc:
            raise LLMError(f"openai returned something unparseable: {exc}") from exc

        bid = bool(parsed.get("bid"))
        reasoning = str(parsed.get("reasoning", "")).strip()
        if not reasoning:
            raise LLMError("model gave no reasoning")

        try:
            confidence = float(parsed.get("confidence", 0.5))
        except (TypeError, ValueError):
            confidence = 0.5

        return Verdict(
            bid=bid,
            # The dashboard shows this at 720p. An essay is not readable.
            reasoning=reasoning[:400],
            confidence=min(max(confidence, 0.0), 1.0),
            model=self._model,
        )

    async def chat(
        self, *, messages: list[dict], tools: list[dict], force_answer: bool = False
    ) -> dict:
        """One turn of a tool-calling conversation.

        Returns `{"content": str|None, "tool_calls": list|None}` — the same
        shape whichever way the model replies, so the caller does not have to
        care.

        `force_answer` takes the tools away, which is the only reliable way to
        stop a model that enjoys asking questions. With tools present and
        `tool_choice: none` some models still emit an empty turn.
        """
        body: dict = {
            "model": self._model,
            "messages": messages,
            "temperature": 0.4,
            "max_tokens": 320,
        }
        if force_answer:
            body["response_format"] = {"type": "json_object"}
        else:
            body["tools"] = tools
            body["tool_choice"] = "auto"

        try:
            r = await self._client.post("/chat/completions", json=body)
        except httpx.HTTPError as exc:
            raise LLMError(f"openai unreachable: {exc}") from exc
        if r.status_code >= 400:
            raise LLMError(f"openai {r.status_code}: {r.text[:300]}")

        try:
            message = r.json()["choices"][0]["message"]
        except (KeyError, IndexError, ValueError) as exc:
            raise LLMError(f"openai returned something unparseable: {exc}") from exc

        return {
            "content": message.get("content"),
            "tool_calls": message.get("tool_calls"),
        }

    async def aclose(self) -> None:
        await self._client.aclose()
