import Link from "next/link";

import { ArrowRight, Check } from "@/components/icons";
import type { OnboardingState } from "@/lib/api";
import { taskAfter } from "@/lib/steps";

/**
 * The bottom of every setup page: where you go next.
 *
 * ⚠️ NO SCREEN MAY BE A DEAD END — INCLUDING THE EMPTY ONES.
 *
 * The first version put this on the success branch only. The waste page's
 * "nothing to show yet" state then had no way forward at all, so anyone whose
 * sales had not arrived simply stopped there. An empty state is the branch
 * that MOST needs a way onward, not the one that needs it least.
 *
 * ⚠️ IT IS A BUTTON ONCE YOU HAVE EARNED IT, AND A LINK BEFORE.
 *
 * As a small grey link it was the same weight whether you had done the step or
 * not, so the flow never carried you: you finished something, got a tick, and
 * were left to find your own way. Now finishing a step ends in the obvious
 * thing to press. Before you finish it stays quiet, so it never reads as a way
 * to duck the work you are looking at.
 */
export default function NextStep({
  after,
  state,
}: {
  /** The step this page IS, so the footer looks at what follows it. */
  after: number;
  state: OnboardingState;
}) {
  const next = taskAfter(after, state.steps);
  const step = next && state.steps.find((s) => s.step === next.step);
  const justDone = state.steps.find((s) => s.step === after)?.done ?? false;

  if (!next || !step) {
    return (
      <footer className="mt-10 border-t border-line pt-6">
        {justDone && (
          <p className="flex items-center gap-2 font-semibold text-go">
            <Check className="h-4 w-4" />
            Done
          </p>
        )}
        <p className="mt-1 text-dim">
          That is everything — your setup is done.
        </p>
        <Link href="/market" className="btn btn-accent mt-4">
          Go to the market
          <ArrowRight className="h-4 w-4" />
        </Link>
      </footer>
    );
  }

  if (justDone) {
    return (
      <footer className="mt-10 border-t border-line pt-6">
        <p className="flex items-center gap-2 font-semibold text-go">
          <Check className="h-4 w-4" />
          Done
        </p>
        <p className="mt-1 text-sm text-dim">
          Next: {step.name.toLowerCase()}
          {next.optional && " (optional)"} — {next.after}
        </p>
        <div className="mt-4 flex flex-wrap items-center gap-4">
          <Link href={next.href} className="btn btn-accent">
            {next.action}
            <ArrowRight className="h-4 w-4" />
          </Link>
          <Link href="/onboarding" className="a-quiet text-sm">
            Back to setup
          </Link>
        </div>
      </footer>
    );
  }

  return (
    <footer className="mt-10 border-t border-line pt-5">
      <Link
        href={next.href}
        className="group flex items-center justify-between gap-3 text-sm"
      >
        <span className="text-dim">
          Next: <span className="a-accent">{step.name.toLowerCase()}</span>
          {next.optional && <span className="text-faint"> (optional)</span>}
          {" — "}
          {next.after}
        </span>
        <span className="btn-dot flex-none text-accent transition-transform group-hover:translate-x-0.5">
          <ArrowRight className="h-3.5 w-3.5" />
        </span>
      </Link>
    </footer>
  );
}
