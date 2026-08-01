import Link from "next/link";

import { requireKitchen } from "@/lib/session";

export const metadata = { title: "Stockpot — set up your kitchen" };
export const dynamic = "force-dynamic";

/*
  Where a new signup lands, and where the gate sends anyone who has not
  finished step 1.

  ⚠️ `allowUnfinished` IS THE POINT. Every other page redirects here until the
  gate is passed; if this page did the same it would redirect to itself and
  the browser would give up. A locked door with the key inside.

  Only step 1 blocks. The rest is progressive on purpose — a kitchen that
  stops halfway keeps what it has. See docs/plans/onboarding.md.
*/

export default async function OnboardingPage() {
  const { kitchen, state, passed } = await requireKitchen({
    allowUnfinished: true,
  });

  return (
    <div className="mx-auto max-w-2xl px-6 py-12">
      <h1 className="text-3xl font-bold">Set up {kitchen.name}</h1>
      <p className="mt-2 text-dim">
        {passed
          ? "You are set up. Everything below is optional."
          : "One thing to do before the rest opens up."}
      </p>

      {state.shadow_mode && (
        <p className="mt-4 rounded border border-line bg-panel px-4 py-3 text-sm">
          <strong>Watching only.</strong> Your agent is working out what it
          would do, and recording it, but it will not spend anything until you
          say so.
        </p>
      )}

      <ol className="mt-8 space-y-3">
        {state.steps.map((step) => (
          <li
            key={step.step}
            className="flex items-start gap-3 rounded border border-line bg-panel px-4 py-3"
          >
            <span
              className={
                step.done ? "mt-0.5 text-go" : "mt-0.5 text-dim"
              }
              aria-hidden
            >
              {step.done ? "✓" : "○"}
            </span>
            <span className="flex-1">
              <span className="font-medium">{step.name}</span>
              {step.gate && !step.done && (
                <span className="ml-2 rounded bg-warn/20 px-1.5 py-0.5 text-xs text-warn">
                  needed first
                </span>
              )}
              {step.detail && (
                <span className="mt-0.5 block text-sm text-dim">
                  {step.detail}
                </span>
              )}
            </span>
            {step.step === 1 && !step.done && (
              <Link
                href="/onboarding/pos"
                className="rounded bg-link px-3 py-1.5 text-sm font-medium text-bg"
              >
                Start
              </Link>
            )}
            {step.step === 2 && step.done && (
              <Link
                href="/onboarding/waste"
                className="text-sm text-link underline"
              >
                See it
              </Link>
            )}
          </li>
        ))}
      </ol>

      {passed && (
        <Link
          href="/market"
          className="mt-8 inline-block rounded bg-link px-4 py-2 font-medium text-bg"
        >
          Go to the market
        </Link>
      )}
    </div>
  );
}
