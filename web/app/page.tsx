import Link from "next/link";

/**
 * The landing page.
 *
 * "See what your kitchen throws away" — NOT "sign up". docs/plans/onboarding.md
 * step 1: the value comes before any form, and only connecting a POS is a gate.
 */
export default function Home() {
  return (
    <div className="mx-auto max-w-3xl px-6 py-16">
      <h1 className="text-4xl font-bold tracking-tight sm:text-5xl">
        See what your kitchen throws away.
      </h1>
      <p className="mt-5 text-lg text-dim">
        Stockpot watches what you sell, works out what is about to spoil, and
        lets your kitchen&apos;s agent trade it with kitchens nearby — settling
        on a real card, released only when the food actually arrives.
      </p>

      <div className="mt-8 flex flex-wrap gap-3">
        <Link
          href="/onboarding/waste"
          className="rounded-lg bg-link px-5 py-3 font-semibold text-bg transition-opacity hover:opacity-90"
        >
          See your waste number
        </Link>
        <Link
          href="/market"
          className="rounded-lg border border-line px-5 py-3 font-semibold transition-colors hover:border-link"
        >
          Watch the live market
        </Link>
      </div>

      <dl className="mt-14 grid gap-6 sm:grid-cols-3">
        {[
          ["Your agent decides", "Every bid comes with a readable reason — including the refusals."],
          ["You keep the limit", "Above your threshold it asks you first, on iMessage. 👍 approves."],
          ["Paid for what arrived", "12 of 15kg usable? You are charged for 12."],
        ].map(([title, body]) => (
          <div key={title}>
            <dt className="font-semibold">{title}</dt>
            <dd className="mt-1 text-sm text-dim">{body}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
