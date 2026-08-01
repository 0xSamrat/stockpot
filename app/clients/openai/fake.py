"""A model that needs no network and no key.

Lives in `app/` because the APP uses it, not only tests: with no key the
agents fall back to rules, and a test that wants to exercise the LLM PATH
without spending money uses this.

Deterministic on purpose — the same context gives the same verdict, so a test
can assert on it.
"""

from __future__ import annotations

from app.clients.openai.base import Verdict


class FakeLLMClient:
    def __init__(self, *, bid: bool = True, fail_with: Exception | None = None) -> None:
        self._bid = bid
        self._fail = fail_with
        self.calls: list[tuple[str, str]] = []

    @property
    def provider(self) -> str:
        # NOT "openai". Nothing downstream may mistake the two.
        return "fake-llm"

    @property
    def model(self) -> str:
        return "fake-model"

    async def judge(self, *, system: str, user: str) -> Verdict:
        if self._fail is not None:
            raise self._fail
        self.calls.append((system, user))
        return Verdict(
            bid=self._bid,
            reasoning=(
                "Worth taking on: it fits what we get through and it would "
                "otherwise be wasted."
                if self._bid
                else "Passing — we cannot get through it before it turns."
            ),
            confidence=0.8,
            model="fake-model",
        )

    async def aclose(self) -> None:
        return None


class FakeToolCallingClient:
    """A model that asks scripted questions, then answers.

    `script` is a list of turns. A turn is either a list of tool NAMES to call,
    or a dict which becomes the final answer. Deterministic, so a test can
    assert exactly which checks were consulted.
    """

    def __init__(self, script: list, *, model: str = "fake-tools") -> None:
        self._script = list(script)
        self._model = model
        self.turns: list[list[dict]] = []
        self.forced: list[bool] = []

    @property
    def provider(self) -> str:
        return "fake-llm"

    @property
    def model(self) -> str:
        return self._model

    async def chat(
        self, *, messages: list[dict], tools: list[dict], force_answer: bool = False
    ) -> dict:
        import json as _json

        self.turns.append(list(messages))
        self.forced.append(force_answer)

        if not self._script:
            raise AssertionError("the fake ran out of script")
        step = self._script.pop(0)

        if isinstance(step, dict):
            return {"content": _json.dumps(step), "tool_calls": None}

        return {
            "content": None,
            "tool_calls": [
                {
                    "id": f"call_{i}",
                    "type": "function",
                    "function": {"name": name, "arguments": "{}"},
                }
                for i, name in enumerate(step)
            ],
        }

    async def aclose(self) -> None:
        return None
