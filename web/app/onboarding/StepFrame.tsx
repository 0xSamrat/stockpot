import Link from "next/link";

import { ArrowLeft, Check } from "@/components/icons";
import type { OnboardingState } from "@/lib/api";
import { TASKS } from "@/lib/steps";
import NextStep from "./NextStep";
import Track from "./Track";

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
    <div className="wrap wrap-narrow py-8 sm:py-12">
      <Link
        href="/onboarding"
        className="a-quiet inline-flex items-center gap-1.5 text-sm"
      >
        <ArrowLeft className="h-3.5 w-3.5" />
        Back to setup
      </Link>

      <div className="surface mt-4 p-6 sm:p-9">
        {/* ⚠️ THE SAME TRACK AS THE HUB, deliberately. Two different drawings
            of "how far along am I" on two screens of one flow is two things to
            learn instead of one. */}
        <Track steps={state.steps} />

        <div className="mt-5 flex flex-wrap items-center gap-2">
          <span className="eyebrow">
            Step {position + 1} of {TASKS.length}
          </span>
          {/* "already done" rather than "done": the footer says "Done" the
              moment you finish, and two identical ticks meaning different
              things is worse than none. This one means you have been here
              before. */}
          {done && (
            <span className="chip ml-auto gap-1 border-none bg-(--c-go-soft) text-go shadow-none">
              <Check className="h-3.5 w-3.5" />
              already done
            </span>
          )}
        </div>

        <h1 className="h1 mt-3">{title}</h1>
        <p className="lede mt-2">{intro}</p>
        {why && (
          <p className="mt-3 text-sm leading-relaxed text-faint">{why}</p>
        )}

        {children}

        <NextStep after={step} state={state} />
      </div>
    </div>
  );
}
