import Link from "next/link";

import { api, money, type OnboardingStep, type Waste } from "@/lib/api";
import { requireKitchen, serviceHeaders } from "@/lib/session";
import { nextTask, PAYMENT_HREF, PAYMENT_STEP, progress, TASKS } from "@/lib/steps";

export const metadata = { title: "Stockpot — set up your kitchen" };
export const dynamic = "force-dynamic";

/*
  Where a new signup lands, and where the gate sends anyone who has not
  finished step 1.

  ⚠️ `allowUnfinished` IS THE POINT. Every other page redirects here until the
  gate is passed; if this page did the same it would redirect to itself and
  the browser would give up. A locked door with the key inside.

  ⚠️ THE WASTE NUMBER IS A RESULT, NOT A STEP. It used to be in the sequence,
  which meant a Square account with no sales in it produced a step that could
  never be finished — so "next" pointed at it forever and the remaining steps
  were never offered. It is now a card that shows the figure when there is
  one, and says what to do when there is not.
*/

export default async function OnboardingPage() {
  const { user, kitchen, state } = await requireKitchen({
    allowUnfinished: true,
  });

  const byId = new Map(state.steps.map((s) => [s.step, s]));
  const next = nextTask(state.steps);
  const { done, total } = progress(state.steps);
  const finished = done === total;

  // Connected, but nothing has arrived. Step 2 is done when there is usage to
  // build on, so this pair is exactly "a till with no sales in it" — the state
  // that quietly stalls everything downstream.
  const waitingForSales = (byId.get(1)?.done ?? false) && !byId.get(2)?.done;

  // Best effort. A missing waste number must never stop this page rendering.
  const waste = await api<Waste>("/onboarding/waste", {
    headers: serviceHeaders(user.id),
  }).catch(() => null);

  const facts = state.steps.filter((s) => s.kind === "fact");
  const payment = state.steps.find((s) => s.step === PAYMENT_STEP);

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
          : waitingForSales
            ? "Waiting on your first sales."
            : next
              ? `Next: ${byId.get(next.step)?.name.toLowerCase()}.`
              : "Nothing left to do."}
      </p>

      {/* ⚠️ CONNECTING A TILL IS NOT THE SAME AS HAVING DATA, and everything
          below needs data. With no sales there are no ingredients, so there
          is no waste number AND nothing to count — the setup silently stalled
          with an empty page and no explanation. Say it once, at the top,
          with the one action that unblocks it. */}
      {waitingForSales && (
        <div className="mt-6 rounded-lg border border-warn/40 bg-warn/10 p-5">
          <p className="font-medium text-warn">
            Your till is connected, but nothing has come through it yet
          </p>
          <p className="mt-2 text-sm text-dim">
            Stockpot builds everything — what you use, what you waste, what you
            can spare — out of sales you have actually made. Until some arrive
            there are no ingredients to count and nothing for your agent to
            work with.
          </p>
          <p className="mt-2 text-sm text-dim">
            Square cannot backdate sales, so an account made today starts empty.
            Ring some up and they appear here on their own — or use sample sales
            to see the whole thing working now.
          </p>
          <Link
            href="/onboarding/pos"
            className="mt-4 inline-block rounded bg-link px-4 py-2 text-sm font-medium text-bg"
          >
            Start with sample sales
          </Link>
        </div>
      )}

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
                      step.done || isNext ? "font-medium" : "font-medium text-dim"
                    }
                  >
                    {step.name}
                    {task.optional && (
                      <span className="ml-2 text-xs font-normal text-dim">
                        optional
                      </span>
                    )}
                  </p>
                  {step.detail && (
                    <p className="mt-0.5 text-sm text-dim">{step.detail}</p>
                  )}
                  {isNext && (
                    <p className="mt-2 text-sm text-dim">
                      <span className="text-ink">What happens next:</span>{" "}
                      {task.after}
                    </p>
                  )}
                </div>

                {/* ⚠️ EVERY STEP IS REACHABLE, ALWAYS.
                    The highlight says what is RECOMMENDED next; it must not
                    lock the others. Only the next step and the finished ones
                    had a link, so anyone held up on one — a till with no
                    sales in it, say — could not get to the rest at all, and
                    the optional step was unreachable too. Where a step really
                    does depend on another, its own page explains why rather
                    than the door being invisible. */}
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
              </div>

              {/* An optional step must be visibly escapable, or it is not
                  optional. No state is stored — skipping is just going on to
                  the next thing, and this stays available afterwards. */}
              {isNext && task.optional && (
                <p className="mt-3 pl-8 text-sm">
                  <Link
                    href={TASKS[i + 1]?.href ?? "/market"}
                    className="text-dim underline"
                  >
                    Skip for now
                  </Link>
                </p>
              )}
            </li>
          );
        })}
      </ol>

      {/* THE RESULT. Shown when it exists, honest about why when it does
          not — and in that case it links to the thing that fixes it. */}
      <section className="mt-8">
        {waste?.ready ? (
          <Link
            href="/onboarding/waste"
            className="block rounded-lg border border-warn/40 bg-warn/10 p-5 hover:border-warn"
          >
            <p className="text-xs uppercase tracking-widest text-warn">
              Estimate — not a measurement
            </p>
            <p className="mt-2 text-2xl font-bold">
              {money(waste.total_wasted_minor ?? 0, waste.currency ?? "INR")}
            </p>
            <p className="mt-1 text-sm text-dim">
              went in the bin over {waste.days_with_data} days. See the working →
            </p>
          </Link>
        ) : (
          <div className="rounded-lg border border-line bg-panel/50 p-5">
            <p className="font-medium">Your waste number</p>
            <p className="mt-1 text-sm text-dim">
              {byId.get(1)?.done
                ? "Nothing has come through from your till yet. It appears here on its own once it does."
                : "Appears once your sales are connected."}
            </p>
            {byId.get(1)?.done && (
              <Link
                href="/onboarding/pos"
                className="mt-3 inline-block text-sm text-link underline"
              >
                No sales in your till? Start with sample sales instead
              </Link>
            )}
          </div>
        )}
      </section>

      {/* Facts and settings. Nobody's to-do, so no ticks and no buttons that
          imply work — but the ones you can change say so.

          ⚠️ PAYMENT LIVES HERE NOW, not in the walk-through. It is offered on
          the go-live screen where it explains itself; this is where you come
          back to change it. */}
      <section className="mt-8">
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

          {payment && (
            <div className="flex items-baseline gap-4 px-5 py-3">
              <dt className="w-36 shrink-0 text-sm">How you pay</dt>
              <dd className="flex-1 text-sm text-dim">
                {payment.done
                  ? payment.detail
                  : "Only needed if you buy. Selling needs no card."}
              </dd>
              <Link
                href={PAYMENT_HREF}
                className="shrink-0 text-sm text-link underline"
              >
                {payment.done ? "change" : "set up"}
              </Link>
            </div>
          )}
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
