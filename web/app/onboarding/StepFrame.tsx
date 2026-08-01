import Link from "next/link";

import { ArrowLeft, Check } from "@/components/icons";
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
    <div className="wrap wrap-narrow py-8 sm:py-12">
      <Link href="/onboarding" className="a-quiet inline-flex items-center gap-1.5 text-sm">
        <ArrowLeft className="h-3.5 w-3.5" />
        Back to setup
      </Link>

      <div className="surface mt-4 p-6 sm:p-9">
        <div className="flex flex-wrap items-center gap-2">
          {/* where you are, as dots — reads at a glance, counts on hover */}
          <span
            className="flex items-center gap-1.5"
            title={`Step ${position + 1} of ${TASKS.length}`}
            aria-label={`Step ${position + 1} of ${TASKS.length}`}
          >
            {TASKS.map((t, i) => (
              <span
                key={t.step}
                className={`h-1.5 rounded-full transition-all ${
                  i === position ? "w-6 bg-accent" : "w-1.5 bg-edge"
                }`}
              />
            ))}
          </span>
          <span className="eyebrow">
            Step {position + 1} of {TASKS.length}
          </span>
          {done && (
            <span className="chip ml-auto gap-1 border-none bg-(--c-go-soft) text-go shadow-none">
              <Check className="h-3.5 w-3.5" />
              done
            </span>
          )}
        </div>

        <h1 className="h1 mt-4">{title}</h1>
        <p className="lede mt-2">{intro}</p>
        {why && <p className="mt-3 text-sm leading-relaxed text-faint">{why}</p>}

        {children}

        <NextStep after={step} state={state} />
      </div>
    </div>
  );
}
