import Link from "next/link";

import type { OnboardingStep } from "@/lib/api";
import { requireKitchen } from "@/lib/session";
import { nextTask, progress, TASKS } from "@/lib/steps";

export const metadata = { title: "Stockpot — set up your kitchen" };
export const dynamic = "force-dynamic";

/*
  Where a new signup lands, and where the gate sends anyone who has not
  finished step 1.

  ⚠️ `allowUnfinished` IS THE POINT. Every other page redirects here until the
  gate is passed; if this page did the same it would redirect to itself and
  the browser would give up. A locked door with the key inside.

  ⚠️ EXACTLY ONE THING IS HIGHLIGHTED. The first version listed all eight
  steps as identical rows, only one of which had a button, so the screen told
  you what to do and gave you no way to do it. Now the next task is open with
  its button, the rest are quiet, and the things that are merely true are in
  their own block at the bottom where they cannot be mistaken for chores.
*/

export default async function OnboardingPage() {
  const { kitchen, state } = await requireKitchen({ allowUnfinished: true });

  const byId = new Map(state.steps.map((s) => [s.step, s]));
  const next = nextTask(state.steps);
  const { done, total } = progress(state.steps);
  const facts = state.steps.filter((s) => s.kind === "fact");
  const finished = done === total;

  return (
    <div className="mx-auto max-w-2xl px-6 py-12">
      <h1 className="text-3xl font-bold">Set up {kitchen.name}</h1>

      <div className="mt-4 flex items-center gap-3">
        <div
          className="h-1.5 flex-1 overflow-hidden rounded-full bg-line"
          role="progressbar"
          aria-valuenow={done}
          aria-valuemin={0}
          aria-valuemax={total}
        >
          <div
            className="h-full rounded-full bg-go transition-all"
            style={{ width: `${(done / total) * 100}%` }}
          />
        </div>
        <span className="shrink-0 text-sm text-dim">
          {done} of {total} done
        </span>
      </div>

      <p className="mt-4 text-dim">
        {finished
          ? "All done. Your agent is trading."
          : next
            ? `Next: ${byId.get(next.step)?.name.toLowerCase()}.`
            : "Nothing left to do."}
      </p>

      <ol className="mt-8 space-y-3">
        {TASKS.map((task, i) => {
          const step = byId.get(task.step);
          if (!step) return null;
          const isNext = next?.step === task.step;
          return (
            <li
              key={task.step}
              className={
                isNext
                  ? "rounded-lg border border-link bg-panel p-5"
                  : "rounded-lg border border-line bg-panel/50 px-5 py-4"
              }
            >
              <div className="flex items-start gap-3">
                <span
                  className={
                    step.done
                      ? "mt-0.5 font-bold text-go"
                      : isNext
                        ? "mt-0.5 font-bold text-link"
                        : "mt-0.5 text-dim"
                  }
                  aria-hidden
                >
                  {step.done ? "✓" : isNext ? "→" : i + 1}
                </span>

                <div className="flex-1">
                  <p
                    className={
                      step.done || isNext
                        ? "font-medium"
                        : "font-medium text-dim"
                    }
                  >
                    {step.name}
                  </p>
                  {step.detail && (
                    <p className="mt-0.5 text-sm text-dim">{step.detail}</p>
                  )}
                  {/* What happens after — only where it is about to matter,
                      so the page does not become a wall of explanation. */}
                  {isNext && (
                    <p className="mt-2 text-sm text-dim">
                      <span className="text-ink">What happens next:</span>{" "}
                      {task.after}
                    </p>
                  )}
                </div>

                {(isNext || step.done) && (
                  <Link
                    href={task.href}
                    className={
                      isNext
                        ? "shrink-0 rounded bg-link px-4 py-2 text-sm font-medium text-bg"
                        : "shrink-0 self-center text-sm text-link underline"
                    }
                  >
                    {step.done ? "change" : task.action}
                  </Link>
                )}
              </div>
            </li>
          );
        })}
      </ol>

      {/* Facts. True, but nobody's to-do — so no ticks and no buttons that
          imply work. */}
      <section className="mt-10">
        <h2 className="text-xs font-medium uppercase tracking-wide text-dim">
          Already handled for you
        </h2>
        <dl className="mt-3 divide-y divide-line rounded-lg border border-line">
          {facts.map((f: OnboardingStep) => (
            <div key={f.step} className="flex items-baseline gap-4 px-5 py-3">
              <dt className="w-36 shrink-0 text-sm">{f.name}</dt>
              <dd className="flex-1 text-sm text-dim">{f.detail}</dd>
              {f.step === 6 && (
                <Link
                  href="/onboarding/spending-limit"
                  className="shrink-0 text-sm text-link underline"
                >
                  change
                </Link>
              )}
            </div>
          ))}
        </dl>
      </section>

      <Link
        href="/market"
        className={
          finished
            ? "mt-8 inline-block rounded bg-link px-4 py-2 font-medium text-bg"
            : "mt-8 inline-block text-sm text-link underline"
        }
      >
        {finished ? "Go to the market" : "Skip for now and see the market"}
      </Link>
    </div>
  );
}
