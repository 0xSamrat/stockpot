"""LangSmith — P5-04. Tracing only, and NEVER load-bearing.

`agent_decisions.langsmith_run_id` has existed since the first migration and
has never been written to. This fills it.

⚠️ TRACING MUST NOT BE ABLE TO FAIL A DECISION. LangSmith being down, slow, or
misconfigured costs a trace, never a trade. Everything here is wrapped, and a
failure returns None rather than raising.

⚠️ WHAT LEAVES THE BUILDING. A trace carries the agent prompt, which includes
the untrusted owner note a stranger types in judge mode. It does NOT carry API
keys, delivery codes, phone numbers or card details — those never enter a
prompt. Say this in the write-up rather than meeting the question in Q&A.

Off unless `LANGSMITH_API_KEY` is set. Unset means no client, no network, and
no behaviour change of any kind.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from typing import Any

import structlog

from app.config import get_settings

log = structlog.get_logger("app.observability")


def is_enabled() -> bool:
    return bool(get_settings().langsmith_api_key)


def _configure() -> None:
    """LangSmith reads its own environment variables. Set them from our
    settings so there is ONE place configuration lives."""
    import os

    settings = get_settings()
    os.environ.setdefault("LANGSMITH_TRACING", "true")
    os.environ.setdefault("LANGCHAIN_TRACING_V2", "true")
    if settings.langsmith_api_key:
        os.environ.setdefault("LANGSMITH_API_KEY", settings.langsmith_api_key)
    if settings.langsmith_project:
        os.environ.setdefault("LANGSMITH_PROJECT", settings.langsmith_project)


@contextlib.contextmanager
def trace(name: str, **metadata: Any) -> Iterator[dict[str, str | None]]:
    """Trace a block of work and hand back the run id.

    Yields a dict so the caller can read `run_id` AFTER the block — the id
    only exists once the run has started.

        with trace("deliberate", listing_id=...) as t:
            decision = await do_the_work()
        decision.langsmith_run_id = t["run_id"]

    With tracing off this is an empty context manager: no import, no client,
    no cost.
    """
    holder: dict[str, str | None] = {"run_id": None}

    if not is_enabled():
        yield holder
        return

    try:
        _configure()
        from langsmith import tracing_context
        from langsmith.run_helpers import get_current_run_tree

        # The run tree only exists inside the context.
        with (
            tracing_context(enabled=True),
            _run(name, metadata, holder, get_current_run_tree),
        ):
            yield holder
    except Exception:  # noqa: BLE001 - a trace must never break a trade
        log.warning("tracing.failed", name=name, exc_info=True)
        yield holder


@contextlib.contextmanager
def _run(name, metadata, holder, get_current_run_tree):
    from langsmith.run_helpers import trace as ls_trace

    with ls_trace(name=name, metadata={k: str(v) for k, v in metadata.items()}):
        tree = get_current_run_tree()
        if tree is not None:
            holder["run_id"] = str(tree.id)
        yield
