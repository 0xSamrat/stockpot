"""External service clients.

CLAUDE.md TIER 3: every external call (Square, Prava, Linq, Senso) lives behind
a client class here with a typed interface and a fake in tests/fakes/. No httpx
calls scattered through business logic.

Populated from Phase 2 onward.
"""
