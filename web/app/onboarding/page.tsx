import Link from "next/link";

import { ArrowRight, Check } from "@/components/icons";
import {
  api,
  money,
  type OnboardingStep,
  type KitchenLocation,
  type PayoutAccount,
  type Waste,
} from "@/lib/api";
import { requireKitchen, serviceHeaders } from "@/lib/session";
import RenameKitchen from "./RenameKitchen";
import { nextTask, PAYMENT_HREF, PAYMENT_STEP, progress, TASKS } from "@/lib/steps";

export const metadata = { title: "Set up your kitchen" };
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

  // Best effort, like the waste number above it. A kitchen must still be able
  // to finish setting up when the payouts endpoint is having a bad day.
  const payoutAccount = await api<PayoutAccount>("/payouts/account", {
    headers: serviceHeaders(user.id),
  }).catch(() => null);

  const location = await api<KitchenLocation>("/kitchens/location", {
    headers: serviceHeaders(user.id),
  }).catch(() => null);

  const facts = state.steps.filter((s) => s.kind === "fact");
  const payment = state.steps.find((s) => s.step === PAYMENT_STEP);

  return (
    <div className="wrap wrap-narrow py-8 sm:py-12">
      <p className="eyebrow">Setting up</p>
      <div className="mt-1">
        <RenameKitchen name={kitchen.name} />
      </div>

      <div className="mt-5 flex items-center gap-3">
        <div
          className="h-2 flex-1 overflow-hidden rounded-full bg-edge/60"
          role="progressbar"
          aria-valuenow={done}
          aria-valuemin={0}
          aria-valuemax={total}
        >
          <div
            className="h-full rounded-full bg-accent transition-all"
            style={{ width: `${(done / total) * 100}%` }}
          />
        </div>
        <span className="tabular shrink-0 text-sm font-medium text-dim">
          {done} of {total} done
        </span>
      </div>

      <p className="mt-3 text-dim">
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
        <div className="note note-warn mt-6 rounded-3xl p-5">
          <p className="font-semibold">
            Your till is connected, but nothing has come through it yet
          </p>
          <p className="mt-2 text-dim">
            Stockpot builds everything — what you use, what you waste, what you
            can spare — out of sales you have actually made. Square cannot
            backdate sales, so an account made today starts empty. Ring some up
            and they appear here on their own — or use sample sales to see the
            whole thing working now.
          </p>
          <Link href="/onboarding/pos" className="btn btn-primary btn-sm mt-4">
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
                  ? "surface rounded-3xl border-accent/40 p-5 shadow-lg sm:p-6"
                  : "surface-sunk rounded-3xl px-5 py-4"
              }
            >
              <div className="flex items-start gap-4">
                <span
                  className={`mt-0.5 flex h-8 w-8 flex-none items-center justify-center rounded-full text-sm font-bold ${
                    step.done
                      ? "bg-(--c-go-soft) text-go"
                      : isNext
                        ? "bg-accent text-on-accent"
                        : "bg-edge/50 text-faint"
                  }`}
                  aria-hidden
                >
                  {step.done ? <Check className="h-4 w-4" /> : i + 1}
                </span>

                <div className="min-w-0 flex-1">
                  <p className={`font-semibold ${step.done || isNext ? "" : "text-dim"}`}>
                    {step.name}
                    {task.optional && (
                      <span className="ml-2 text-xs font-normal text-faint">
                        optional
                      </span>
                    )}
                  </p>
                  {step.detail && (
                    <p className="mt-0.5 text-sm text-dim">{step.detail}</p>
                  )}
                  {isNext && (
                    <p className="mt-2 text-sm text-dim">
                      <span className="font-medium text-ink">
                        What happens next:
                      </span>{" "}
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
                      ? "btn btn-accent btn-sm shrink-0"
                      : "a-quiet shrink-0 self-center text-sm"
                  }
                >
                  {step.done ? "change" : task.action}
                </Link>
              </div>

              {/* An optional step must be visibly escapable, or it is not
                  optional. No state is stored — skipping is just going on to
                  the next thing, and this stays available afterwards. */}
              {isNext && task.optional && (
                <p className="mt-3 pl-12 text-sm">
                  <Link
                    href={TASKS[i + 1]?.href ?? "/market"}
                    className="a-quiet"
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
            className="surface surface-hover block rounded-3xl p-6"
          >
            <p className="eyebrow text-warn">Estimate — not a measurement</p>
            <p className="tabular mt-2 text-4xl font-bold tracking-tight">
              {money(waste.total_wasted_minor ?? 0, waste.currency ?? "INR")}
            </p>
            <p className="mt-1.5 flex items-center gap-1.5 text-sm text-dim">
              went in the bin over {waste.days_with_data} days. See the working
              <ArrowRight className="h-3.5 w-3.5" />
            </p>
          </Link>
        ) : (
          <div className="surface-sunk rounded-3xl p-6">
            <p className="font-semibold">Your waste number</p>
            <p className="mt-1 text-sm text-dim">
              {byId.get(1)?.done
                ? "Nothing has come through from your till yet. It appears here on its own once it does."
                : "Appears once your sales are connected."}
            </p>
            {byId.get(1)?.done && (
              <Link
                href="/onboarding/pos"
                className="a-accent mt-3 inline-block text-sm"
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
        <h2 className="eyebrow">Already handled for you</h2>
        <dl className="surface-sunk rows mt-3 rounded-3xl">
          {facts.map((f: OnboardingStep) => (
            <div
              key={f.step}
              className="flex flex-wrap items-baseline gap-x-4 gap-y-1 px-5 py-3.5 sm:flex-nowrap"
            >
              <dt className="w-full shrink-0 text-sm font-semibold sm:w-36">
                {f.name}
              </dt>
              <dd className="min-w-0 flex-1 text-sm text-dim">{f.detail}</dd>
              {f.step === 6 && (
                <Link
                  href="/onboarding/spending-limit"
                  className="a-accent shrink-0 text-sm"
                >
                  change
                </Link>
              )}
            </div>
          ))}

          {payment && (
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 px-5 py-3.5 sm:flex-nowrap">
              <dt className="w-full shrink-0 text-sm font-semibold sm:w-36">
                How you pay
              </dt>
              <dd className="min-w-0 flex-1 text-sm text-dim">
                {payment.done
                  ? payment.detail
                  : "Only needed if you buy. Selling needs no card."}
              </dd>
              <Link href={PAYMENT_HREF} className="a-accent shrink-0 text-sm">
                {payment.done ? "change" : "set up"}
              </Link>
            </div>
          )}

          {/* The mirror image of the row above: that one is money coming in,
              this is money going out. Neither is in the walk-through, because
              a kitchen that only buys never needs this and a kitchen that only
              sells never needs the card. */}
          {/* Optional like the two above it, and the thing that makes the
              distance rules mean anything — so an unset one says so plainly
              rather than silently letting the whole country bid. */}
          <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 px-5 py-3.5 sm:flex-nowrap">
            <dt className="w-full shrink-0 text-sm font-semibold sm:w-36">
              How far you go
            </dt>
            <dd className="min-w-0 flex-1 text-sm text-dim">
              {location?.located
                ? `Delivering up to ${(location.deliver_radius_m / 1000).toFixed(0)}km, accepting from up to ${(location.accept_radius_m / 1000).toFixed(0)}km.`
                : "No location set, so any kitchen can trade with you — however far away."}
            </dd>
            <Link href="/onboarding/location" className="a-accent shrink-0 text-sm">
              {location?.located ? "change" : "set up"}
            </Link>
          </div>

          <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 px-5 py-3.5 sm:flex-nowrap">
            <dt className="w-full shrink-0 text-sm font-semibold sm:w-36">
              How you get paid
            </dt>
            <dd className="min-w-0 flex-1 text-sm text-dim">
              {payoutAccount?.configured
                ? `Your money goes to ${payoutAccount.masked}.`
                : "Only needed if you sell. Buying needs no bank details."}
            </dd>
            <Link href="/onboarding/payout" className="a-accent shrink-0 text-sm">
              {payoutAccount?.configured ? "change" : "set up"}
            </Link>
          </div>
        </dl>
      </section>

      <div className="mt-8">
        <Link
          href="/market"
          className={finished ? "btn btn-accent" : "a-quiet text-sm"}
        >
          {finished ? "Go to the market" : "Skip for now and see the market"}
          {finished && <ArrowRight className="h-4 w-4" />}
        </Link>
      </div>
    </div>
  );
}
