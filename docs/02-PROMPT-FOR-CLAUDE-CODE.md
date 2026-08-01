# HOW TO RUN THIS WITH CLAUDE CODE

## First session — do this exactly

```
claude
```

Then paste:

> Read CLAUDE.md, docs/00-SPEC.md, docs/01-ARCHITECTURE.md and
> docs/03-PLAN.md. Do not write any code yet.
>
> Then tell me three things:
> 1. Anything in the spec that is ambiguous or contradictory
> 2. Anything in the architecture you think is wrong, and why
> 3. The three tasks most likely to overrun, and what you'd do about it
>
> Be blunt. I would rather fix the plan now than at hour 30.

Fix the plan based on what comes back. **Then** start Phase 1.

## Every session after that

```
/task      # picks up the next unchecked task, plans it, stops
           # -- you approve --
/verify    # proves it, ticks the box, commits
```

## The rules that matter most

- **Plan mode for anything non-trivial.** Shift+Tab twice. Separating
  thinking from doing is the single highest-leverage habit here.
- **One task per session.** When context gets long, `/clear` and start
  the next one. A fresh context beats a clever one.
- **TDD on the brain, exchange, and settlement.** Write the test, run
  it, confirm it FAILS, commit the failing test, then implement.
  Committing the test first means that if Claude quietly edits it to go
  green, the diff shows you exactly what happened.
- **Subagents for research.** "Spawn a subagent to read the Prava REST
  docs and report the mandate creation payload" keeps your main context
  clean.
- **Demand evidence.** Reported figures put unguided agentic sessions at
  roughly a one-in-three success rate. The gap is the process you put
  around the tool, not the prompt you type into it.

## When it goes wrong

Do not patch forward. Say:

> Stop. Something is off. Re-read docs/00-SPEC.md, tell me what you
> think the current state is, and propose a plan to get back on track.
> Do not write code yet.

## Update CLAUDE.md as you learn

Press `#` mid-session to append a rule you just discovered. Commit those
changes — they compound across the weekend.
