# PLAN — LangChain tool calling, and LangSmith tracing

Written 1 Aug. **Nothing built yet.** Approved scope: LangSmith, tool calling,
LangChain. **LangGraph explicitly excluded** — see "What we are not doing".

---

## Why this is safe to attempt at all

The seam already exists.

    Deliberator (Protocol)          app/agents/deliberate.py
      ├── RuleDeliberator           arithmetic, no network        (built)
      ├── OpenAIDeliberator         one call, httpx               (built)
      └── ToolCallingDeliberator    LangChain + tools             (this plan)

    build_deliberator()             app/agents/__init__.py — the only chooser

A third implementation slots in without touching:

| File | Lines | Contains |
|---|---|---|
| `app/agents/runner.py` | 519 | committed-qty fix, shadow mode, approval gate, injected clock, per-agent exception isolation |
| `app/exchange/service.py` | 424 | clearing, idempotent close |
| `app/brain/pricing.py` | 182 | the only price authority |

**Blast radius is 3 files plus tests.** Every one of the behaviours listed
above was a bug found by testing; none of them are reopened by this work.

---

## The core design decision

### Tools take NO numbers from the model

The obvious shape is `check_timing(qty, daily_usage, days_of_life)` — the
model reads the numbers out of the prompt and passes them in.

**Do not do that.** It reintroduces exactly the bug fixed on 1 Aug: a model
handling arithmetic. Given the chance to transcribe `9.8` and `5`, it will
eventually transcribe `9.8` and `8`, and the answer will be confidently wrong.

Instead every tool **closes over the `AgentContext`** and takes no arguments
that carry data:

```python
def make_tools(ctx: AgentContext) -> list[BaseTool]:
    @tool
    def check_timing() -> str:
        """Can this kitchen get through the lot before it spoils?"""
        # numbers come from ctx, never from the model
```

The model chooses **which question to ask**. Python supplies **every number**
and computes **every answer**. That is the split
`docs/01-ARCHITECTURE.md` already asks for: "LLM is used ONLY in `deliberate`.
All arithmetic in Python."

### The tools are the three checks that already exist

Lifted verbatim from `app/agents/rules.py`, so a tool answer and a rules answer
can never disagree:

| Tool | Question | Source of truth |
|---|---|---|
| `check_timing` | Can we use it before it turns? | `qty / usage` vs `listing_days_of_life` |
| `check_price` | Is this good value? | `proposed_bid_minor` vs `reference_price_minor` |
| `check_supply` | Would selling leave us short? | `(stock - qty) / usage` vs `my_sell_floor_days` |

⚠️ `check_supply` must use `stock - qty`, **not** minus committed, and must
compare against `my_sell_floor_days` — the two mistakes that made the model bid
once where the rules bid five times.

### The model still cannot set a price

Unchanged and non-negotiable. The final answer is `{bid, reasoning,
confidence}`. `proposed_bid_minor` is computed before the model is called and a
"yes" with no computed price is still an abstain.

---

## What changes

    app/clients/openai/langchain_client.py   NEW  ChatOpenAI + bind_tools
    app/agents/tools.py                      NEW  the three tools, ctx-bound
    app/agents/toolcall.py                   NEW  ToolCallingDeliberator
    app/observability/tracing.py             NEW  LangSmith wiring
    app/agents/__init__.py                   EDIT factory learns a third mode
    app/agents/runner.py                     EDIT store langsmith_run_id
    app/config.py                            EDIT two settings
    pyproject.toml                           EDIT langchain-openai, langsmith
    tests/test_toolcall.py                   NEW
    tests/test_tracing.py                    NEW

Nothing else.

---

## LangSmith

**Tracing only. It must never be load-bearing.**

- `@traceable` on `decide()` and on each tool
- the run id lands in `agent_decisions.langsmith_run_id`, a column that has
  existed since the first migration and has **never been written to**
- wrapped so a LangSmith outage cannot fail a decision — if tracing raises, the
  decision proceeds and the run id is `None`

Enabled only when `LANGSMITH_API_KEY` is set. Unset means no tracing, no
network call, no behaviour change.

⚠️ **What gets sent to LangSmith.** Traces will contain the agent prompt, which
includes the untrusted owner note from judge mode. No API keys, no delivery
codes, no phone numbers — but say so in the write-up rather than discovering
the question in Q&A.

---

## Settings, and what is on by default

```
AGENT_MODE=rules | single | tools      default: single
LANGSMITH_API_KEY=                     unset  -> no tracing
LANGSMITH_PROJECT=stockpot
AGENT_TOOL_TIMEOUT_SECONDS=12          the whole tool loop, not one call
AGENT_MAX_TOOL_ROUNDS=3                a hard stop; see Risks
```

⚠️ **`tools` is NOT the default.** A demo that got slower by accident is worse
than one that never got a tool call. You turn it on deliberately, for the
recording, having watched it.

`rules` remains the zero-key, zero-network, zero-cost path and stays the
default in tests.

---

## Risks, and what each one costs

| Risk | Reality | Mitigation |
|---|---|---|
| **Demo latency** | 2–3 round trips: ~2s → ~5s per kitchen, ×5 ≈ **25s of silence** | Default off. Measure both before recording. |
| **Tool loop never terminates** | A model can keep calling tools | `AGENT_MAX_TOOL_ROUNDS=3`, then force a final answer |
| **28 new packages** | 41 → 63, a 54% increase | Pin in `uv.lock`; `langgraph` excluded, saving 22 of them |
| **Offline path breaks** | LangChain importing at module scope | Import **inside** the factory branch. A test asserts the rules path works with no key and no LangChain import. |
| **425 tests** | The fake must grow tool support | `FakeToolCallingClient` returning scripted tool calls |
| **LangSmith outage** | Tracing is on the decision path | Every trace call wrapped; failure logs and continues |
| **Model calls no tools** | It may just answer | Accept it — the answer is still valid. Log `tools_used=0`. |
| **Costs more per decision** | 2–3 calls not 1 | Same 8s ceiling, and `gpt-4o-mini` is cheap |

---

## What we are NOT doing, and why

**LangGraph.** Rewriting `runner.py` as a graph means re-expressing the
committed-quantity fix, shadow mode, the approval gate, the injected clock and
per-agent exception isolation. Every one of those was a bug caught by a test.
Doing that the day before a demo, for no visible benefit, is how Saturday
arrives with something that used to work.

There is also a direct conflict: LangGraph's `interrupt()` was the original
plan for approvals (P8-03). That was deliberately built as a **database row**
instead — it survives a restart and can be inspected mid-demo. A suspended
graph does neither. Trading that back would be a regression.

---

## Order of work

Each step ends with the suite green, and is committed on its own.

1. **Dependencies.** `langchain-openai`, `langsmith`. Lock, verify the app
   still boots with no key. *(rule 6: asked and approved)*
2. **LangSmith tracing** on the EXISTING single-call deliberator. Smallest
   useful change; proves the wiring before anything else moves. Assert a run
   id reaches `agent_decisions`.
3. **The three tools**, pure functions over `AgentContext`, tested directly
   against `RuleDeliberator`'s own thresholds so they cannot drift.
4. **`ToolCallingDeliberator`** with a scripted fake. No network in tests.
5. **Factory + settings.** `AGENT_MODE`, default `single`.
6. **Live run** against real OpenAI: agreement vs rules on the same seed,
   measured, plus latency per decision.
7. **Docs.** `05-RISKS.md` gets the latency number and the LangSmith privacy
   note; `03-PLAN.md` ticks P5-02 and P5-04.

---

## Done when

- `AGENT_MODE=tools` produces visible tool calls and a decision
- agreement with `RuleDeliberator` is **≥ 4/5** on the same seed — the bar the
  single-call version had to clear
- `agent_decisions.langsmith_run_id` is populated for traced runs
- with no key: rules, instantly, no LangChain imported
- with LangSmith down: decisions still happen
- 425 existing tests still pass, offline and free
- measured latency for both modes is written down before recording

## Open question

**Is `tools` or `single` the mode you record with?** Decide by watching both.
25 seconds of silence buys a visible tool trace — that is a presentation
judgement, not a technical one, and it is yours.
