# NANDA — parked until the demo video and write-up are done

Researched 2 Aug (their docs, their GitHub, the hackathon submit page).
Decision: **do nothing on NANDA until everything else is finished.**

## What the research found — do not re-research this

The $1,000 track is "Best Prava Adapter for NANDA Town". It is NOT "use
NANDA inside your product". It wants:

1. A pull request **to github.com/projnanda/nandatown** — a payments plugin,
   a scenario with a test, and a README.
2. A Devfolio submission linked to that PR.
3. At least one successful Prava sandbox payment AND one handled failure.

Their payments plugin is four async methods — `quote`, `pay`,
`verify_payment`, `refund` — registered as a `nest.plugins.payments` entry
point. Python, same as us.

## Why it is cheap for us, when the time comes

- `app/clients/prava/` already solves everything hard: the `mandate_setup`
  block, polling to a terminal state, retrying `DB_INFRASTRUCTURE_ERROR`,
  all against recorded live fixtures.
- Their required "failure case" = our `THRESHOLD_EXCEEDED` over-cap charge —
  the best beat in our own demo, reused.
- It is a PR to THEIR repo, so it cannot break Stockpot.

## The 15-minute extra, either way

Register judge mode as a NANDA "skill": a SKILL.md (name, public URL, how to
call) via the form at their `/skills` page or POST to their `/api/skills`.
Judge mode is our one deliberately public, injection-proof, spend-nothing
endpoint — the only honest thing to expose. Gives the write-up a checkable
"agent discovery" line.

## Blockers only Samrat can clear

- P0-04 was never done: Devfolio application + Discord membership are
  mandatory for the track. Five minutes, but only he can do it.

## Order when resumed

1. SKILL.md registration (15 min).
2. Adapter PR (a few hours) if the window is still open.
