"""Agent runtime worker — LangGraph, one graph per restaurant.

Consumes `market.events` with one consumer group per restaurant. Stub until
Phase 5; the bus plumbing it will use is already built and tested.
"""

from __future__ import annotations

import asyncio

import structlog

from app.config import get_settings
from app.logging import configure_logging

log = structlog.get_logger("app.workers.agents")


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json_output=settings.env != "dev")
    log.info("worker.agents.stub", phase="P5", note="not implemented yet")


if __name__ == "__main__":
    asyncio.run(main())
