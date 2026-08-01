import Link from "next/link";

import type { OnboardingState } from "@/lib/api";
import { nextTask, TASKS } from "@/lib/steps";

/**
 * The bottom of every setup page: where you go next.
 *
 * ⚠️ NO PAGE MAY BE A DEAD END. The first version dropped you on a screen
 * with no way forward and no idea what came after. Every setup page now ends
 * either with the next thing or with "that is everything".
 */
export default function NextStep({
  /** The step this page IS, so the footer looks at what follows it. */
  after: current,
  state,
}: {
  after: number;
  state: OnboardingState;
}) {
  const position = TASKS.findIndex((t) => t.step === current);

  // What follows THIS step, not merely the first unfinished one — so the
  // footer stays right when someone revisits a page they already completed.
  const next =
    TASKS.slice(position + 1).find(
      (t) => !state.steps.find((s) => s.step === t.step)?.done,
    ) ?? nextTask(state.steps);
  const step = next && state.steps.find((s) => s.step === next.step);

  return (
    <footer className="mt-10 border-t border-line pt-5 text-sm">
      {next && step ? (
        <p className="text-dim">
          Next:{" "}
          <Link href={next.href} className="text-link underline">
            {step.name.toLowerCase()}
          </Link>{" "}
          — {next.after}
        </p>
      ) : (
        <p className="text-dim">
          That is everything.{" "}
          <Link href="/market" className="text-link underline">
            Go to the market
          </Link>
        </p>
      )}
    </footer>
  );
}
