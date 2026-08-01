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
  /** Optional steps never block. The app works without them. */
  optional?: boolean;
};

export const TASKS: Task[] = [
  {
    step: 1,
    href: "/onboarding/pos",
    action: "Connect",
    after: "We read what you sold, and work out what you use.",
  },
  {
    step: 5,
    href: "/onboarding/stock",
    action: "Count stock",
    after: "Your agent learns what you can actually sell today.",
  },
  {
    step: 7,
    href: "/onboarding/phone",
    action: "Link phone",
    after: "A text arrives when a trade is too big to go through on its own.",
  },
  {
    step: 8,
    href: "/onboarding/payment",
    action: "Add it",
    after:
      "When you win a trade, the request to pay goes to you rather than nowhere.",
    // Optional because nothing is charged until food is delivered, and the
    // deployment-wide address covers it until a kitchen sets its own.
    optional: true,
  },
  {
    step: 4,
    href: "/onboarding/go-live",
    action: "Go live",
    after: "Your agent starts bidding for real. You can switch it back anytime.",
  },
];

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
export function progress(steps: OnboardingStep[]): { done: number; total: number } {
  const byId = new Map(steps.map((s) => [s.step, s]));
  return {
    done: TASKS.filter((t) => byId.get(t.step)?.done).length,
    total: TASKS.length,
  };
}
