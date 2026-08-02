import Link from "next/link";

import { ArrowRight, Bolt, Check } from "@/components/icons";
import {
  api,
  money,
  type OnboardingStep,
  type PayoutAccount,
  type Waste,
} from "@/lib/api";
import { requireKitchen, serviceHeaders } from "@/lib/session";
import RenameKitchen from "./RenameKitchen";
import Track from "./Track";
import {
  nextTask,
  PAYMENT_HREF,
  PAYMENT_STEP,
  progress,
  TASKS,
} from "@/lib/steps";

export const metadata = { title: "Your kitchen" };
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

  ⚠️ ONE THING ON SCREEN AT A TIME. THIS PAGE USED TO SHOW ELEVEN.

  Five task cards, a waste estimate, a four-row settings table and a skip link,
  all at once. The step you should actually do next was in there, highlighted,
  but it was one card among equals — so the page read as a pile of homework
  rather than a next move. Finishing all five changed almost nothing: still
  headed "Setting up", still five rows, each now offering to be changed. There
  was no moment where you arrived.

  Now there are three states and each shows one thing:

    in progress   the track, ONE step, everything finished folded away
    stalled       a till with no sales in it — the blocker IS the step
    finished      the payoff, and a door to the market

  Everything folded away is still one click from open, and every step in the
  track stays a link. Hiding is not locking.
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

  const facts = state.steps.filter((s) => s.kind === "fact");
  const payment = state.steps.find((s) => s.step === PAYMENT_STEP);
  const doneTasks = TASKS.filter((t) => byId.get(t.step)?.done);

  /* Settings, not steps. Folded away on every state of this page, because
     nobody setting up a kitchen for the first time needs them and nobody
     changing one later needs to be walked through five steps to reach them. */
  const settings = (
    <details className="group mt-4">
      <summary className="a-quiet cursor-pointer list-none text-sm">
        <span className="inline-block transition-transform group-open:rotate-90">
          ▸
        </span>{" "}
        Other settings — spending limit, card, bank details
      </summary>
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

        {/* ⚠️ PAYMENT LIVES HERE, not in the walk-through. It is offered on
            the go-live screen where it explains itself; this is where you come
            back to change it. */}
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
    </details>
  );

  /* ---------------------------------------------------------------- done */
  if (finished) {
    return (
      <div className="wrap wrap-narrow py-8 sm:py-12">
        <p className="eyebrow text-go">Set up</p>
        <div className="mt-1">
          <RenameKitchen name={kitchen.name} />
        </div>

        <section className="surface mt-6 border-accent/40 p-6 shadow-lg sm:p-9">
          <p className="flex items-center gap-2 font-semibold text-go">
            <Bolt className="h-5 w-5" />
            Your agent is trading
          </p>
          <h2 className="h1 mt-3">That is everything.</h2>
          <p className="lede mt-2">
            It watches every auction, bids inside your limit, and texts you
            before spending more than that.
          </p>

          {/* THE PAYOFF. The number they came for, at the moment they have
              earned the right to see it. */}
          {waste?.ready && (
            <Link
              href="/onboarding/waste"
              className="surface-sunk surface-hover mt-6 block rounded-3xl p-5"
            >
              <p className="eyebrow text-warn">Estimate — not a measurement</p>
              <p className="tabular mt-2 text-4xl font-bold tracking-tight">
                {money(waste.total_wasted_minor ?? 0, waste.currency ?? "INR")}
              </p>
              <p className="mt-1.5 flex items-center gap-1.5 text-sm text-dim">
                went in the bin over {waste.days_with_data} days. That is what
                your agent is trying to win back. See the working
                <ArrowRight className="h-3.5 w-3.5" />
              </p>
            </Link>
          )}

          <Link href="/market" className="btn btn-accent btn-lg mt-6">
            Go to the market
            <ArrowRight className="h-4 w-4" />
          </Link>
        </section>

        <div className="mt-6">
          <Track steps={state.steps} />
        </div>
        {settings}
      </div>
    );
  }

  /* --------------------------------------------------------- in progress */
  const step = next && byId.get(next.step);
  const position = next ? TASKS.findIndex((t) => t.step === next.step) : 0;

  return (
    <div className="wrap wrap-narrow py-8 sm:py-12">
      <p className="eyebrow">Setting up</p>
      <div className="mt-1">
        <RenameKitchen name={kitchen.name} />
      </div>

      <div className="mt-5">
        <Track steps={state.steps} />
      </div>

      {/* ⚠️ CONNECTING A TILL IS NOT THE SAME AS HAVING DATA, and everything
          below needs data. With no sales there are no ingredients, so there
          is no waste number AND nothing to count — the setup silently stalled
          with an empty page and no explanation.

          It is not a warning stacked above the real work any more. While it is
          true it IS the work, because nothing else can move until it is. */}
      {waitingForSales ? (
        <section className="surface mt-6 border-warn/40 p-6 shadow-lg sm:p-8">
          <p className="eyebrow text-warn">Waiting on your till</p>
          <h2 className="h2 mt-2">
            Your till is connected, but nothing has come through it yet
          </h2>
          <p className="mt-2 leading-relaxed text-dim">
            Stockpot builds everything — what you use, what you waste, what you
            can spare — out of sales you have actually made. Square cannot
            backdate sales, so an account made today starts empty.
          </p>
          <p className="mt-2 leading-relaxed text-dim">
            Ring some up and they appear here on their own. Or borrow a few
            weeks of made-up sales and see the whole thing working right now.
          </p>
          <Link href="/onboarding/pos" className="btn btn-accent mt-5">
            Start with sample sales
            <ArrowRight className="h-4 w-4" />
          </Link>
        </section>
      ) : (
        next &&
        step && (
          <section className="surface mt-6 border-accent/40 p-6 shadow-lg sm:p-8">
            <p className="eyebrow">
              Step {position + 1} of {TASKS.length}
              {next.optional && " · optional"}
            </p>
            <h2 className="h2 mt-2">{step.name}</h2>
            <p className="mt-2 leading-relaxed text-dim">{next.why}</p>

            <div className="mt-5 flex flex-wrap items-center gap-4">
              <Link href={next.href} className="btn btn-accent btn-lg">
                {next.action}
                <ArrowRight className="h-4 w-4" />
              </Link>
              {/* An optional step must be visibly escapable, or it is not
                  optional. No state is stored — skipping is just going on to
                  the next thing, and it stays available afterwards. */}
              {next.optional && (
                <Link
                  href={TASKS[position + 1]?.href ?? "/market"}
                  className="a-quiet text-sm"
                >
                  Skip for now
                </Link>
              )}
            </div>

            <p className="mt-4 border-t border-line pt-4 text-sm text-faint">
              <span className="font-medium text-dim">After this:</span>{" "}
              {next.after}
            </p>
          </section>
        )
      )}

      {/* What is behind you, folded up. Proof of progress without being a
          second list competing with the one thing to do. */}
      {doneTasks.length > 0 && (
        <details className="group mt-4">
          <summary className="a-quiet cursor-pointer list-none text-sm">
            <span className="inline-block transition-transform group-open:rotate-90">
              ▸
            </span>{" "}
            <Check className="mr-0.5 inline h-3.5 w-3.5 text-go" />
            {doneTasks.length} done — {doneTasks.map((t) => t.label).join(", ")}
          </summary>
          <ul className="surface-sunk rows mt-3 rounded-3xl">
            {doneTasks.map((task) => (
              <li
                key={task.step}
                className="flex flex-wrap items-baseline gap-x-4 gap-y-1 px-5 py-3.5 sm:flex-nowrap"
              >
                <span className="w-full shrink-0 text-sm font-semibold sm:w-36">
                  {byId.get(task.step)?.name}
                </span>
                <span className="min-w-0 flex-1 text-sm text-dim">
                  {byId.get(task.step)?.detail}
                </span>
                <Link href={task.href} className="a-accent shrink-0 text-sm">
                  change
                </Link>
              </li>
            ))}
          </ul>
        </details>
      )}

      {settings}

      <div className="mt-8">
        <Link href="/market" className="a-quiet text-sm">
          Skip for now and see the market
        </Link>
      </div>
    </div>
  );
}
