import Link from "next/link";

import { ArrowRight } from "@/components/icons";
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
    <footer className="mt-10 border-t border-line pt-5">
      {next && step ? (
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
      ) : (
        <p className="text-sm text-dim">
          That is everything.{" "}
          <Link href="/market" className="a-accent">
            Go to the market
          </Link>
        </p>
      )}
    </footer>
  );
}
