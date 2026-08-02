/**
 * The order things happen in, and where each one is done.
 *
 * ⚠️ THE API DOES NOT DECIDE THE ORDER. It reports what IS — which steps
 * exist, which are done, which are merely true. The sequence a person walks
 * through is a product decision, so it lives here.
 *
 * ⚠️ "SEE WHAT YOU WASTE" IS NOT IN THIS LIST, AND THAT IS THE POINT.
 *
 * It was, and it broke the whole flow. You cannot *do* it — it is a result
 * the app shows you, and it only exists once there are sales to build it
 * from. Someone who connected a Square account with no sales in it got a
 * permanently unfinishable step, so "next" pointed at it forever and the
 * remaining steps were never offered. A result must never gate a sequence.
 *
 * The numbers are the API's canonical step ids and are deliberately NOT in
 * numeric order. Step 4 (trade for real) is last because it is the
 * graduation: the API refuses it until a person has counted the shelf.
 */

import type { OnboardingStep } from "@/lib/api";

export type Task = {
  /** The API's step id. */
  step: number;
  /** Where the person goes to do it. */
  href: string;
  /** The button on the hub. */
  action: string;
  /** One line saying what happens after, so nothing is a surprise. */
  after: string;
  /**
   * One or two words for the progress track. The API's own step names are
   * sentences — "Where you are, and how far you go" — which read well as a
   * heading and not at all as a dot on a line.
   */
  label: string;
  /** Why it is worth doing, on the hub card. Written for someone who has
   *  never seen the app and is deciding whether to bother. */
  why: string;
  /** Optional steps never block. The app works without them. */
  optional?: boolean;
};

export const TASKS: Task[] = [
  {
    step: 1,
    href: "/onboarding/pos",
    action: "Connect",
    after: "We read what you sold, and work out what you use.",
    label: "Sales",
    why: "Everything else is built from what you actually sell. Nothing works until this has something to read.",
  },
  {
    // ⚠️ SECOND, AND ON THE MAIN PATH — it was neither, and that was wrong.
    //
    // It sat beside the card and the bank details as an "extra", because
    // those are optional. They really are: sell-only kitchens need no card,
    // buy-only kitchens need no payout account. Location is not like that —
    // every trade needs somebody to drive, so it matters to everyone.
    //
    // Worse, it fails OPEN: with no location set, any kitchen at any distance
    // may trade with you. Hiding it made the one setting that protects an
    // owner from a 200km delivery the hardest one to find.
    //
    // Second because it costs one click, needs no data, and bounds every
    // trade that comes after it.
    step: 9,
    href: "/onboarding/location",
    action: "Set where you are",
    after: "Kitchens too far away are kept out of your auctions entirely.",
    label: "Location",
    why: "Somebody has to drive. Until you set this, a kitchen 200km away can trade with you.",
  },
  {
    step: 5,
    href: "/onboarding/stock",
    action: "Count stock",
    after: "Your agent learns what you can actually sell today.",
    label: "Stock",
    why: "Your agent will not sell what you cannot spare. This is how it knows.",
  },
  {
    step: 7,
    href: "/onboarding/phone",
    action: "Link phone",
    after: "A text arrives when a trade is too big to go through on its own.",
    label: "Phone",
    why: "Big spends ask you first, by text. Reply YES or NO and the agent carries on.",
  },
  {
    step: 4,
    href: "/onboarding/go-live",
    action: "Start trading",
    after:
      "Your agent starts bidding for real. You can switch it back anytime.",
    label: "Go live",
    why: "Until you do this your agent only watches and writes down what it would have done. Nothing it decides costs you anything.",
  },
];

/**
 * ⚠️ PAYMENT (step 8) IS NOT IN THE WALK-THROUGH, AND THAT IS THE CHANGE.
 *
 * It used to be its own step, which asked for a card BEFORE anyone had agreed
 * to trade at all — payment details demanded ahead of any reason to give them.
 *
 * It now lives on the go-live screen, where it explains itself: you are about
 * to let this spend real money, so here is how the money works. The timing is
 * also simply better — a card approval does not last long, so one taken at
 * go-live is far likelier to still be good when the first trade lands.
 *
 * It stays reachable from the hub for editing later, and it NEVER blocks going
 * live: the approval lapses too fast to gate on, and a kitchen that only sells
 * has no use for a card at all.
 */
export const PAYMENT_STEP = 8;
export const PAYMENT_HREF = "/onboarding/payment";

/** The task a person should do next — the first one not done. */
export function nextTask(steps: OnboardingStep[]): Task | null {
  const byId = new Map(steps.map((s) => [s.step, s]));
  return TASKS.find((t) => !byId.get(t.step)?.done) ?? null;
}

/**
 * The one AFTER a given step, skipping anything already finished.
 *
 * Used by every page footer, so revisiting a completed page still points
 * forwards rather than back at itself.
 */
export function taskAfter(step: number, steps: OnboardingStep[]): Task | null {
  const at = TASKS.findIndex((t) => t.step === step);
  const byId = new Map(steps.map((s) => [s.step, s]));
  return (
    TASKS.slice(at + 1).find((t) => !byId.get(t.step)?.done) ?? nextTask(steps)
  );
}

/** How far along, counting only things the person actually does. */
export function progress(steps: OnboardingStep[]): {
  done: number;
  total: number;
} {
  const byId = new Map(steps.map((s) => [s.step, s]));
  return {
    done: TASKS.filter((t) => byId.get(t.step)?.done).length,
    total: TASKS.length,
  };
}
