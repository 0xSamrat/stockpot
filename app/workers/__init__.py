"""Long-running worker processes.

Four processes total, per docs/01-ARCHITECTURE.md. Keep it to four.

    api        uvicorn app.main:app          HTTP, webhooks, SSE, dashboard
    agents     python -m app.workers.agents  LangGraph runtime (Phase 5)
    brain      python -m app.workers.brain   usage rollup + signals (Phase 3)
    scheduler  python -m app.workers.scheduler  auction close, timeouts (P4-04)
"""
