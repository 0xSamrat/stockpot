"""Agent runtime.

The ONLY place a model is allowed is `deliberate` — and even there it decides
whether to trade, never how much. Prices come from `app/brain/pricing.py` and
are deterministic. See `app/agents/deliberate.py` for why that split is also
the security boundary.
"""

from app.agents.deliberate import (
    MAX_FREE_TEXT_CHARS,
    Act,
    AgentContext,
    Decision,
    Deliberator,
)
from app.agents.rules import (
    DEFAULT_PERSONALITY,
    PERSONALITIES,
    Personality,
    RuleDeliberator,
    personality_for,
)

__all__ = [
    "DEFAULT_PERSONALITY",
    "MAX_FREE_TEXT_CHARS",
    "PERSONALITIES",
    "Act",
    "AgentContext",
    "Decision",
    "Deliberator",
    "Personality",
    "RuleDeliberator",
    "personality_for",
]


def build_deliberator():
    """The one place that chooses how agents think.

    ⚠️ NO KEY, NO MODEL, NO SURPRISE. With `OPENAI_API_KEY` unset this returns
    `RuleDeliberator`, so the market runs on a plane and every test stays
    offline and free. With a key it returns `OpenAIDeliberator`, which itself
    falls back to the rules on any failure.

    ⚠️ If a demo is recorded while the rules are active, the narration and the
    write-up must say so. It is a test double, not an AI — see
    app/agents/deliberate.py.
    """
    import structlog

    from app.agents.rules import RuleDeliberator
    from app.config import get_settings

    log = structlog.get_logger("app.agents")
    settings = get_settings()

    if not settings.openai_api_key:
        log.info("agents.deliberator", kind="rules", reason="no OPENAI_API_KEY")
        return RuleDeliberator()

    if settings.agent_mode == "rules":
        log.info("agents.deliberator", kind="rules", reason="AGENT_MODE=rules")
        return RuleDeliberator()

    # ⚠️ IMPORTED HERE, NOT AT MODULE SCOPE. The rules path must never pay for
    # a dependency it does not use, and a test asserts that with no key
    # neither langchain nor langsmith is imported at all.
    from app.clients.openai import OpenAIClient

    try:
        client = OpenAIClient()
    except Exception:  # noqa: BLE001 - a bad key must not stop the market
        log.exception("agents.deliberator_failed", falling_back="rules")
        return RuleDeliberator()

    if settings.agent_mode == "tools":
        from app.agents.toolcall import ToolCallingDeliberator

        log.info("agents.deliberator", kind="openai-tools", model=client.model)
        return ToolCallingDeliberator(client)

    from app.agents.llm import OpenAIDeliberator

    log.info("agents.deliberator", kind="openai", model=client.model)
    return OpenAIDeliberator(client)
