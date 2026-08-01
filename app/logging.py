"""Structured logging.

Every log line is JSON on stdout and carries the request_id of whatever
request produced it. Uvicorn's own loggers are routed through structlog too,
so the output is one format rather than two interleaved ones.

This is not just tidiness: `agent_decisions` is a product feature, and a demo
where you can grep one request id across api, worker and scheduler is the
difference between explaining a failure and guessing at it.
"""

from __future__ import annotations

import logging
import sys
import uuid
from collections.abc import Awaitable, Callable

import structlog
from starlette.requests import Request
from starlette.responses import Response

REQUEST_ID_HEADER = "X-Request-ID"


def configure_logging(level: str = "info", *, json_output: bool = True) -> None:
    """Configure structlog + stdlib logging. Safe to call more than once."""
    log_level = getattr(logging, level.upper(), logging.INFO)

    shared_processors: list[structlog.typing.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.UnicodeDecoder(),
    ]

    renderer: structlog.typing.Processor = (
        structlog.processors.JSONRenderer()
        if json_output
        else structlog.dev.ConsoleRenderer(colors=True)
    )

    # The structlog chain must END with wrap_for_formatter, NOT with a
    # renderer. Ending it with a renderer makes structlog render the event to a
    # string and then hands that string to the stdlib handler, whose
    # ProcessorFormatter renders it a second time — every app log line comes
    # out double-printed and nested. Rendering happens in exactly one place:
    # the ProcessorFormatter below.
    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    # Route stdlib logging (uvicorn, sqlalchemy, alembic) through the same
    # processor chain so we get one stream in one format, not two interleaved.
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            # ConsoleRenderer formats exceptions itself; JSONRenderer needs
            # exc_info flattened to a string first.
            *([structlog.processors.format_exc_info] if json_output else []),
            renderer,
        ],
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(log_level)

    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers = []
        lg.propagate = True


async def request_id_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Bind a request id to the context so every log line in this request
    carries it, and echo it back on the response."""
    request_id = request.headers.get(REQUEST_ID_HEADER) or uuid.uuid4().hex[:16]

    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(
        request_id=request_id,
        method=request.method,
        path=request.url.path,
    )

    log = structlog.get_logger("app.request")
    log.info("request.started")
    try:
        response = await call_next(request)
    except Exception:
        log.exception("request.failed")
        raise
    else:
        log.info("request.finished", status_code=response.status_code)
        response.headers[REQUEST_ID_HEADER] = request_id
        return response
    finally:
        structlog.contextvars.clear_contextvars()
