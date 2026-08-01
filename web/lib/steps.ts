/**
 * The order things happen in, and where each one is done.
 *
 * ⚠️ THE API DOES NOT DECIDE THE ORDER. It reports what IS — which steps
 * exist, which are done, which are merely true. The sequence a person walks
 * through is a product decision, so it lives here.
 *
 * The numbers are the API's canonical step ids and do not change; they are
 * deliberately NOT in numeric order. Step 4 (trade for real) is last because
 * it is the graduation: the API refuses it until stock has been counted.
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
};

export const TASKS: Task[] = [
  {
    step: 1,
    href: "/onboarding/pos",
    action: "Connect",
    after: "We read what you sold, and work out what you use.",
  },
  {
    step: 2,
    href: "/onboarding/waste",
    action: "Show me",
    after: "A money figure for what goes in the bin, and the working behind it.",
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
    after: "A text arrives when a trade is too big to do on its own.",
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

/** How far along, counting only things the person actually does. */
export function progress(steps: OnboardingStep[]): { done: number; total: number } {
  const byId = new Map(steps.map((s) => [s.step, s]));
  return {
    done: TASKS.filter((t) => byId.get(t.step)?.done).length,
    total: TASKS.length,
  };
}
