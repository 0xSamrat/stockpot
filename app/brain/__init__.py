"""The resource brain — recipe expansion, usage rollup, and the two signals.

No LLM here either. This is arithmetic, and a wrong number on stage is fatal.
"""

from app.brain.signals import (
    DEFAULT_MIN_QTY,
    SignalInput,
    SignalKind,
    SignalResult,
    days_of_cover,
    days_of_life,
    evaluate,
)

__all__ = [
    "DEFAULT_MIN_QTY",
    "SignalInput",
    "SignalKind",
    "SignalResult",
    "days_of_cover",
    "days_of_life",
    "evaluate",
]
