# The look of Stockpot — one design rule for the whole app

Written 2 Aug. This is the rule. Every screen follows it. If a new screen
needs something this document does not have, add it here first, then use it.

---

## What we are copying

A soft, light, roomy product page. Pale lilac-blue background with gentle
glows. Everything sits on floating white cards with very round corners and a
soft shadow. Buttons are pill shaped. Headlines are big and tight. Small
pastel chips carry the little labels.

The old Stockpot was dark, boxy and dense — built for one video call. It read
like a terminal. This reads like a product.

## The five rules

1. **Round.** Cards 20–28px. Buttons and chips fully round.
2. **Soft.** Hairline borders, gentle shadows, translucent white over the
   gradient. Never a hard black box.
3. **Roomy.** Generous padding. One idea per card.
4. **Quiet colour.** Indigo is the only brand colour. Green, amber and red
   mean something — done, careful, stopped — and are used for nothing else.
5. **Say less.** Short lines. The honest caveats stay, but they sit under the
   headline, not in front of it.

## Two themes

Both are first class. The page follows the computer's setting on a first
visit, and a switch in the header overrides it. The choice is remembered.

A tiny script runs before the page paints, so the theme never flashes.

## Where the decisions live

`web/app/globals.css` — and nowhere else.

- One block of colour variables for light, one for dark.
- Tailwind reads those variables, so `bg-panel` / `text-dim` and the rest work
  in both themes with no `dark:` prefixes sprinkled through the markup.
- A small set of ready-made classes: `.surface`, `.btn`, `.field`, `.chip`,
  `.note-ok`, `.display`, `.wrap`. Use these before reaching for a pile of
  utilities.

## Responsive

One breakpoint that matters: 768px.

- Below it: one column, header collapses to a menu button, tables become
  stacked rows, type shrinks on its own through `clamp()`.
- Above it: up to two or three columns, max width 72rem, centred.

Checked at 390px and 1440px, in both themes, on every screen.

## What gets removed

- The five leftover Next.js starter SVGs in `web/public/`. Nothing uses them.
- "Your waste" as a top-level nav item. It is a result inside setup, and it is
  already the biggest card on the setup screen.
- Long paragraphs that restate the heading.

## What must NOT change

- Every route stays reachable. No page becomes an orphan.
- Every fetch, endpoint, prop and piece of state stays as it is. This is a
  re-skin, not a rewrite of behaviour.
- The honest bits stay on screen: "estimate, not a measurement", "card
  approvals do not last long", "sample data" labels, and the 403 "prove it"
  buttons on the handover screen.

## The screens, in the order they get done

1. Shell — header, menu, theme switch, footer.
2. `/` landing.
3. `/login`, `/judge`.
4. `/onboarding` hub and the four step pages.
5. `/onboarding/waste`.
6. `/market`, `/handover`.

## How it is checked

`node shot.mjs` drives a real Chrome, signs in, and photographs all thirteen
routes at 390px and 1440px in both themes — 52 pictures. Look at them, change
something, take them again. Stop when there is nothing left worth changing.
