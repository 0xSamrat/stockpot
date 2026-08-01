import Link from "next/link";

import type { OnboardingState } from "@/lib/api";
import { TASKS } from "@/lib/steps";
import NextStep from "./NextStep";

/**
 * The shape every setup page shares: where you are, what this is, why it
 * matters — and, at the bottom, where you go next.
 *
 * The four parts are deliberate. The screen you land on should answer "what
 * is this", "why should I care", "what do I do", and "what happens after"
 * without you having to ask any of them.
 */
export default function StepFrame({
  step,
  title,
  intro,
  why,
  state,
  children,
}: {
  /** The API's step id, so the footer knows what comes after this one. */
  step: number;
  title: string;
  /** One line: what this screen is. */
  intro: string;
  /** One line: why it is worth doing. */
  why?: string;
  state: OnboardingState;
  children: React.ReactNode;
}) {
  const position = TASKS.findIndex((t) => t.step === step);
  const done = state.steps.find((s) => s.step === step)?.done ?? false;

  return (
    <div className="mx-auto max-w-2xl px-6 py-12">
      <Link href="/onboarding" className="text-sm text-link underline">
        ← Back to setup
      </Link>

      <p className="mt-4 text-xs font-medium uppercase tracking-wide text-dim">
        Step {position + 1} of {TASKS.length}
        {done && <span className="ml-2 text-go">✓ done</span>}
      </p>
      <h1 className="mt-1 text-3xl font-bold">{title}</h1>
      <p className="mt-2 text-dim">{intro}</p>
      {why && <p className="mt-2 text-sm text-dim">{why}</p>}

      {children}

      <NextStep after={step} state={state} />
    </div>
  );
}
