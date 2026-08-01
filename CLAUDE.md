# LARDER — Project Rules

Read `docs/00-SPEC.md` before your first action in any session.
Read `docs/03-PLAN.md` to find the current task.

---

## TIER 1: HARD RULES — check before every action

0. **WRITE TO ME IN SIMPLE ENGLISH. ALWAYS. NO EXCEPTIONS.** Added 2 Aug
   after I had to ask for a plain-English version over and over.

   This is about the words you type to me, not the code or the comments.

   - Short sentences. One idea each.
   - Everyday words. "It broke" — not "the invariant was violated".
   - Explain any technical word the first time you use it, or drop it.
   - Say the answer first. Reasons after, only if I need them.
   - No showing off. If a sentence sounds clever, rewrite it.

   Rule of thumb: **could a smart friend who does not code follow it?**
   If not, rewrite it before you send it.

   This applies even when the thing itself is complicated. Especially then.

1. **YOU MUST enter plan mode for any task touching 3+ files or any
   architectural decision.** Present the plan. Wait for approval. Do not
   start writing code before I say go.

2. **The exchange is deterministic. NEVER put an LLM call inside
   `app/exchange/`.** Agents decide; the exchange clears. If you think a
   model call belongs in the matching engine, stop and ask.

3. **NEVER modify a test to make it pass.** Fix the implementation. If a
   test is genuinely wrong, say so and wait.

4. **NEVER invent an API response shape.** If you have not read the actual
   docs or seen a real response, write the adapter against a recorded
   fixture in `tests/fixtures/` and flag the assumption in
   `docs/05-RISKS.md`.

5. **Every money-moving call is idempotent.** Charges are keyed on
   `(listing_id, delivery_confirmation_id)`. A retry must never
   double-charge. IMPORTANT: this is the one thing judges will probe.

6. **Do not add dependencies without asking.** This is a 48-hour build.
   Every new package is a new way to fail on stage.

7. **Do not claim a task is done without evidence.** Paste the passing
   test output or the curl response. "Implemented" is not "verified".

8. **COMMIT AS YOU GO — small, logical commits.** Changed 1 Aug; this
   replaces the earlier "never commit" rule. After each coherent piece of
   work: run the tests, run `make lint`, then commit that piece on its own.
   One subject per commit — do not bundle unrelated changes.

   **NEVER `git push`.** Local history only. Pushing is mine.

   **I AM THE ONLY CONTRIBUTOR. Never add a `Co-Authored-By` trailer, and
   never set author or committer to anything but me.** GitHub turns a
   co-author trailer into a listed contributor on the repository, which is
   not what I want. Added 1 Aug after all 28 commits had to be rewritten and
   force-pushed to strip it. Commit messages describe the work, never who or
   what produced it.

   **AUDIT BEFORE EVERY COMMIT.** This repo is public. Before staging, check
   that no real credential is in the diff — tokens, keys, phone numbers,
   `.env`, `ngrok.yml`, `*.local.json`. On 1 Aug the first audit caught a
   LIVE Square OAuth token pasted into `tests/test_crypto.py`. Once a secret
   is committed, deleting the line does not remove it from history.
   If a test needs to look real, make it look real and BE fake.

---

## TIER 2: WORKFLOW

- One git branch per task ID: `git checkout -b task/P4-02`. **I** create the
  branch; **you** commit onto it — see TIER 1 rule 8.
- Update `docs/03-PLAN.md` — tick the checkbox — the moment a task's
  acceptance test passes, and commit the tick in the same commit as the
  code it describes.
- TDD where the logic is non-obvious (brain, exchange, settlement):
  write the test, run it, confirm it FAILS, commit the failing test,
  then implement until green.
- Use subagents for research and codebase exploration so the main
  context stays clean. One task per subagent.
- When something goes sideways, STOP and re-plan. Do not patch forward.

## TIER 3: CONVENTIONS

- Python 3.11+, FastAPI, SQLAlchemy 2.x async, Alembic, Pydantic v2.
- `uv` for dependency management. `ruff` for lint and format. `pytest`
  with `pytest-asyncio`.
- All timestamps UTC, stored as `timestamptz`. Money as integer minor
  units (paise/cents) in a column named `*_minor`. NEVER use float
  for money.
- All external calls (Square, Prava, Linq, Senso) live behind a client
  class in `app/clients/` with a typed interface and a fake
  implementation in `tests/fakes/`. No `httpx` calls scattered in
  business logic.
- Structured logging via `structlog`. Every agent decision writes a row
  to `agent_decisions` — the audit trail IS a product feature, not
  debug output.

## COMMANDS

```bash
make up          # docker compose up (postgres, redis)
make migrate     # alembic upgrade head
make dev         # uvicorn with reload
make worker      # agent runtime workers
make test        # pytest
make seed        # load demo restaurants + trade history
make lint        # ruff check --fix && ruff format
```

## WHAT THIS PROJECT IS

A live exchange where restaurants' AI agents trade surplus and shortage
ingredients with each other, settling on real card payments via Prava,
with payment released only on verified physical delivery.

**The demo is the deliverable.** Every technical decision is judged by:
does this survive a live demo in front of a remote judge on Aug 2?
