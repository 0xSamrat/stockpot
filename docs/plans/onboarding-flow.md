# Make setup feel like a run of levels, not a form

## Context

Samrat's words: *"very confusing for a new user. It should feel like a game, but
it's very confusing. Make it better for any new user so they can do all one by
one, and don't feel bore."*

Looking at the four screenshots, the setup hub puts **eleven** things on one
screen: five task cards, a waste estimate, a four-row "Already handled for you"
table, and a skip link. The one thing you should do next is in there somewhere,
highlighted, but it is one card among equals. Finishing all five changes almost
nothing — the page still says **SETTING UP**, still shows five rows, each now
with a "change" link. There is no moment of arrival.

The step screens have the same problem. `/onboarding/pos` shows a green
"Connected to Square" banner **and** a "Connect Square" form **and** an "Or start
with sample sales" card, all at once — so someone who has already connected sees
two more things asking to be done. `/onboarding/go-live` stacks five panels:
status, email, "What we are not doing", an optional card authorisation, and the
real action.

Decided with Samrat: **chain the steps** (hub stays as a map but shows one next
thing, big; step pages hand you onward), and change **the hub and the step
pages**, not just the hub.

Intended outcome: a new owner always sees exactly one thing to do, can tell how
far along they are without counting, and gets a real finish.

## The shape

Three states for the hub, instead of one list:

1. **In progress** — a progress track, ONE big current-step card, finished steps
   collapsed to a single line, settings behind a disclosure.
2. **Stalled** (till connected, no sales yet) — the existing warning becomes the
   current-step card itself rather than a note stacked above a list.
3. **Finished** — a "you're live" card with the waste number as the payoff and
   one button to the market. No checklist, no "SETTING UP".

## Files

### `web/lib/steps.ts`
Add two fields to `Task`: a short `label` for the progress track ("Sales",
"Location", "Stock", "Phone", "Go live") and a `why` line for the big card.
`TASKS`, `nextTask`, `taskAfter` and `progress` all stay as they are — the
ordering comments there are load-bearing and stay untouched.

### `web/app/onboarding/page.tsx` — the hub, rebuilt
- Progress track: five dots with labels, ticked / lit / dim. **Every dot stays a
  link** — the existing ⚠️ at line 170 says every step must remain reachable, and
  that invariant survives.
- One current-step card: step number, name, `why`, one primary button. This is
  the only prominent thing on the page.
- Finished steps collapse into `▸ 3 done — Sales, Location, Stock` (a `<details>`),
  expanding to the current rows with their "change" links.
- "Already handled for you" → `▸ Other settings`, collapsed. The heading means
  nothing to a newcomer and the rows are things you *can* change, so calling them
  "handled" is wrong twice.
- Finished state: replaces the whole checklist with the payoff card.

### `web/app/onboarding/NextStep.tsx` — the chain
Currently a small grey footer link, which is why the flow does not carry you.
When the step you just finished is done, it becomes a **primary button**
("Next: count what is on your shelf →"). When it is not done it stays quiet, so
it never looks like a way to skip work you have not done.

### `web/app/onboarding/StepFrame.tsx`
Small: the "done" chip becomes a clearer confirmation line, since it is now the
reward moment before the Next button.

### `web/app/onboarding/pos/ConnectPos.tsx`
When `connected` is set, show the status card and nothing else — the Square form
and the sample-sales card move behind `▸ Change how sales come in`. When not
connected, keep both choices visible and give sample sales equal weight; for a
new user it is the fastest way to see the app work at all.

The success branch for sample sales currently does `router.push("/onboarding")`
(line 101). It should go onward to the next step instead — pass the next href in
as a prop from the server page, which already has `state`.

### `web/app/onboarding/go-live/GoLive.tsx`
"How money works" stays (it is the one place the money rules are explained), but
the optional email + card section moves behind `▸ If you plan to buy, set up a
card`. The primary action ends up alone at the bottom, which is the point of the
screen. The ⚠️ at line 115 — payment must NOT sit behind the stock gate — still
holds: a disclosure is not a gate, and it stays open to anyone.

## What does not change

- The gate logic in `lib/session.ts` and `requireKitchen({ allowUnfinished })`.
- Which steps exist, their order, or the API. This is presentation only.
- Every step stays reachable at any time.

## Verification

1. `npx tsc --noEmit`, `npx eslint`, `npm run build` in `web/`.
2. Playwright screenshots at three points, **light and dark, desktop and 390px**:
   - a fresh kitchen (0 of 5),
   - mid-flow (2 of 5),
   - finished (5 of 5).
   Fresh state via a new Supabase test account, or by clearing the review
   kitchen's POS connection and stock count in the local database.
3. Walk the whole flow in the browser end to end and confirm each screen hands
   you to the next without going back to the hub.
4. Assert in the screenshot script: exactly one primary button per screen, the
   current step is named, and the finished state does not say "Setting up".
5. `uv run pytest -q` and `./scripts/check.sh` — expected untouched, run anyway.
6. Audit the diff for credentials, then **commit only. No push**, and no
   `Co-Authored-By` trailer.

## Housekeeping

Your global rule says plans live in the project, and `~/.claude/plans/` stays
empty. Plan mode forced this file to be written there, so **step one after
approval** is to move it to `docs/plans/onboarding-flow.md` and delete the copy
in `~/.claude/plans/`.

## Risk

Presentation-only, no API or gate changes, so the blast radius is the setup
screens. The one thing to be careful about is not re-breaking the two invariants
called out in comments: every step reachable, and payment never behind the stock
gate. Both are preserved above.
