import Link from "next/link";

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

  return (
    <footer className="mt-10 border-t border-line pt-5 text-sm">
      {next && step ? (
        <p className="text-dim">
          Next:{" "}
          <Link href={next.href} className="text-link underline">
            {step.name.toLowerCase()}
          </Link>
          {next.optional && <span className="text-dim"> (optional)</span>} —{" "}
          {next.after}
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
