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
