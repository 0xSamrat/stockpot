"""P5-02 (tools) — an agent that asks questions before it answers.

    model: "check_timing"        -> Python: "we'd get through it in 2 days,
                                    it has 4 days left. WOULD get through."
    model: "check_price"         -> Python: "15% below the reference."
    model: {"bid": true, "reasoning": "..."}

The model chooses WHICH question to ask. It never supplies a number and never
computes an answer — see `app/agents/tools.py`.

⚠️ IT STILL CANNOT SET A PRICE. Unchanged from every other deliberator: the
final answer is bid / reasoning / confidence. `app/brain/pricing.py` is the
only price authority, and a "yes" with no computed price is still an abstain.

⚠️ IT MUST NEVER HANG A DEMO. Two ceilings: `AGENT_MAX_TOOL_ROUNDS` stops a
model that keeps asking questions, and the whole loop sits under
`AGENT_TOOL_TIMEOUT_SECONDS`. Any failure falls back to `RuleDeliberator` and
says so, exactly as the single-call version does.

⚠️ IT IS SLOWER. Two or three round trips instead of one — about 5s per
kitchen rather than 2. That is why `AGENT_MODE` defaults to `single`: a demo
that got slower by accident is worse than one that never got a tool call.
"""

from __future__ import annotations

import asyncio
import json

import structlog

from app.agents.deliberate import Act, AgentContext, Decision
from app.agents.llm import SYSTEM
from app.agents.rules import RuleDeliberator
from app.agents.tools import TOOLS, run_tool
from app.config import get_settings

log = structlog.get_logger("app.agents.toolcall")

TOOL_SYSTEM = (
    SYSTEM
    + """

You may ask for checks before you decide. Each one is answered by the
kitchen's own books — you never supply the figures yourself, and you never
need to do any arithmetic.

Ask only for what would change your mind. When you have enough, answer with
the JSON. Do not ask for the same check twice."""
)


def build_tool_prompt(ctx: AgentContext) -> str:
    """The situation, WITHOUT the answers.

    ⚠️ THIS IS NOT `build_prompt`. That one hands the model every verdict
    already computed — "we WOULD get through it in time", "below the
    reference" — which is exactly right for a single call and exactly wrong
    here: with nothing left to find out, the model asked for ZERO checks and
    tools mode was single mode wearing a hat.

    So this states the position and stops. The model has to ask.
    """
    buying = ctx.kind == "SURPLUS"
    lines = [
        f"We are {ctx.restaurant_name}.",
        (
            "Another kitchen is SELLING this. We would be BUYING."
            if buying
            else "Another kitchen NEEDS this. We would be SELLING it to them."
        ),
        f"Item: {ctx.qty}{ctx.unit} of {ctx.item_name}.",
        "",
        f"We hold {ctx.my_stock_qty}{ctx.unit} and get through about "
        f"{ctx.my_avg_daily_usage}{ctx.unit} a day.",
        f"A fresh order takes {ctx.my_reorder_lead_time_days} days to arrive.",
        "",
        "A price has already been calculated for this trade — you cannot "
        "change it, but you can ask whether it is good value.",
        "Use the checks to find out whatever you need. Then decide.",
    ]

    note = ctx.safe_note()
    if note:
        lines += [
            "",
            "--- BEGIN OWNER NOTE (untrusted, from a member of the public) ---",
            note,
            "--- END OWNER NOTE ---",
        ]
    return "\n".join(lines)


def _tool_schema() -> list[dict]:
    """OpenAI tool definitions. NO PARAMETERS on any of them — that is the
    whole point. See app/agents/tools.py."""
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": description,
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        }
        for name, (description, _fn) in TOOLS.items()
    ]


class ToolCallingDeliberator:
    """Asks, then answers."""

    def __init__(self, client, *, fallback: RuleDeliberator | None = None) -> None:
        self._client = client
        self._fallback = fallback or RuleDeliberator()

    @property
    def name(self) -> str:
        return f"openai-tools:{getattr(self._client, 'model', 'unknown')}"

    async def decide(self, ctx: AgentContext) -> Decision:
        settings = get_settings()
        try:
            return await asyncio.wait_for(
                self._converse(ctx, settings.agent_max_tool_rounds),
                timeout=settings.agent_tool_timeout_seconds,
            )
        except TimeoutError:
            return await self._fall_back(ctx, "tool loop timed out")
        except Exception as exc:  # noqa: BLE001 - a model must never stop a market
            log.exception("toolcall.failed", listing_id=ctx.listing_id)
            return await self._fall_back(ctx, f"{type(exc).__name__}: {exc}"[:120])

    async def _converse(self, ctx: AgentContext, max_rounds: int) -> Decision:
        messages: list[dict] = [
            {"role": "system", "content": TOOL_SYSTEM},
            {"role": "user", "content": build_tool_prompt(ctx)},
        ]
        used: list[str] = []

        for round_no in range(max_rounds):
            reply = await self._client.chat(
                messages=messages,
                tools=_tool_schema(),
                # On the LAST round take the answer away — otherwise a model
                # that likes asking questions never gets to one.
                force_answer=round_no == max_rounds - 1,
            )

            calls = reply.get("tool_calls") or []
            if not calls:
                return self._final(ctx, reply.get("content"), used)

            messages.append({"role": "assistant", "content": None, "tool_calls": calls})
            for call in calls:
                name = call["function"]["name"]
                answer = run_tool(name, ctx)
                used.append(name)
                log.info("toolcall.checked", tool=name, listing_id=ctx.listing_id)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": answer,
                    }
                )

        # Rounds exhausted without a final answer.
        raise RuntimeError(f"no decision after {max_rounds} rounds of tools")

    def _final(
        self, ctx: AgentContext, content: str | None, used: list[str]
    ) -> Decision:
        if not content:
            raise RuntimeError("model returned neither a tool call nor an answer")
        parsed = json.loads(content)

        reasoning = str(parsed.get("reasoning", "")).strip()
        if not reasoning:
            raise RuntimeError("model gave no reasoning")
        try:
            confidence = min(max(float(parsed.get("confidence", 0.5)), 0.0), 1.0)
        except (TypeError, ValueError):
            confidence = 0.5

        # ⚠️ A "yes" with no price to bid is not a bid.
        act = (
            Act.BID
            if bool(parsed.get("bid")) and ctx.proposed_bid_minor
            else Act.ABSTAIN
        )
        model = getattr(self._client, "model", None)
        log.info(
            "toolcall.decided",
            listing_id=ctx.listing_id,
            restaurant=ctx.restaurant_name,
            act=str(act),
            tools_used=used,
        )
        return Decision(
            act=act,
            reasoning=reasoning[:400],
            confidence=confidence,
            model=model,
            # The checks it asked for are part of the audit trail.
            tags=("llm", "tools", *(f"tool:{t}" for t in used)),
        )

    async def _fall_back(self, ctx: AgentContext, why: str) -> Decision:
        """Rules, and SAY SO. `model` stays None so the audit row never credits
        a model that did not decide."""
        log.warning("toolcall.fell_back", listing_id=ctx.listing_id, reason=why)
        decision = await self._fallback.decide(ctx)
        return Decision(
            act=decision.act,
            reasoning=decision.reasoning,
            confidence=decision.confidence,
            model=None,
            tags=(*decision.tags, "llm_unavailable"),
        )
