import Link from "next/link";

import {
  ArrowRight,
  Bolt,
  Card,
  Chart,
  Chat,
  Check,
  Leaf,
  Shield,
  Spark,
  Store,
  Truck,
} from "@/components/icons";

/**
 * The landing page.
 *
 * "See what your kitchen throws away" — NOT "sign up". docs/plans/onboarding.md
 * step 1: the value comes before any form, and only connecting a POS is a gate.
 *
 * The hero "app" below is a mock-up and does not pretend otherwise — the real
 * feed needs a signed-in kitchen. The numbers in it are the real demo numbers.
 */
export default function Home() {
  return (
    <div className="wrap">
      {/* ------------------------------------------------------------ hero */}
      <section className="relative pt-10 text-center sm:pt-16">
        {/* floating tiles — decoration, hidden from screen readers and
            from phones, where they would sit on top of the words */}
        <div aria-hidden className="pointer-events-none absolute inset-0 hidden lg:block">
          <span className="surface-plain floaty absolute left-[4%] top-[8%] rounded-2xl p-3 text-accent shadow-lg" style={{ animationDelay: "0s" }}>
            <Leaf className="h-5 w-5" />
          </span>
          <span className="surface-plain floaty absolute left-[11%] top-[58%] -rotate-6 rounded-2xl p-3 text-warn shadow-lg" style={{ animationDelay: "1.4s" }}>
            <Truck className="h-5 w-5" />
          </span>
          <span className="surface-plain floaty absolute right-[5%] top-[10%] rotate-6 rounded-2xl p-3 text-go shadow-lg" style={{ animationDelay: "0.7s" }}>
            <Chat className="h-5 w-5" />
          </span>
          <span className="surface-plain floaty absolute right-[12%] top-[60%] rounded-2xl p-3 text-stop shadow-lg" style={{ animationDelay: "2.1s" }}>
            <Card className="h-5 w-5" />
          </span>
        </div>

        <div className="chip mx-auto">
          <Spark className="h-3.5 w-3.5 text-accent" />
          Six kitchens are trading on the live market right now
        </div>

        <h1 className="display mx-auto mt-6 max-w-3xl">
          See what your kitchen{" "}
          <span className="text-accent">throws away.</span>
        </h1>
        <p className="lede mx-auto mt-5 max-w-xl">
          Then let your kitchen&apos;s agent sell it before it spoils — to real
          kitchens nearby, paid on a real card, only when the food arrives.
        </p>

        <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
          <Link href="/onboarding" className="btn btn-primary btn-lg">
            See your waste number
            <span className="btn-dot">
              <ArrowRight className="h-3.5 w-3.5" />
            </span>
          </Link>
          <Link href="/judge" className="btn btn-ghost btn-lg">
            Try it as a judge
          </Link>
        </div>
        <p className="mt-3 text-sm text-faint">
          No card needed. Selling never needs one.
        </p>
      </section>

      {/* --------------------------------------------------- the mock app */}
      <section className="mx-auto mt-12 max-w-4xl sm:mt-16" aria-label="What using it looks like">
        <div className="grid gap-5 md:grid-cols-[1.5fr_1fr]">
          {/* the day, as a timeline */}
          <div className="surface p-5 text-left sm:p-7">
            <p className="eyebrow">A Tuesday, left alone</p>
            <ol className="mt-5 space-y-3">
              {[
                {
                  icon: <Chart className="h-4 w-4" />,
                  tone: "text-warn",
                  title: "9.8kg of paneer will spoil in 2 days.",
                  body: "Spotted from your own sales — you use 1.4kg a day.",
                  time: "15:00",
                },
                {
                  icon: <Bolt className="h-4 w-4" />,
                  tone: "text-accent",
                  title: "4 kitchens bid. Cafe Charlie wins.",
                  body: "Every bid comes with its reason — refusals too.",
                  time: "15:02",
                },
                {
                  icon: <Truck className="h-4 w-4" />,
                  tone: "text-accent",
                  title: "Delivered, checked, code accepted.",
                  body: "A 6-letter code, said out loud at your door.",
                  time: "17:40",
                },
                {
                  icon: <Check className="h-4 w-4" />,
                  tone: "text-go",
                  title: "₹2,838.08 lands in your ledger.",
                  body: "Food you were about to bin, sold instead.",
                  time: "17:41",
                },
              ].map((s) => (
                <li key={s.title} className="surface-sunk flex items-start gap-3 p-4">
                  <span className={`surface-plain mt-0.5 flex-none rounded-xl p-2 ${s.tone}`}>
                    {s.icon}
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="text-[0.9375rem] font-semibold leading-snug">{s.title}</p>
                    <p className="mt-0.5 text-sm text-dim">{s.body}</p>
                  </div>
                  <span className="tabular flex-none text-xs text-faint">{s.time}</span>
                </li>
              ))}
            </ol>
          </div>

          {/* the phone: the one moment it asks */}
          <div className="surface-plain flex flex-col p-5 text-left sm:p-6">
            <p className="eyebrow">The one time it asks</p>
            <div className="mt-5 space-y-3">
              <div className="surface-sunk max-w-[95%] rounded-2xl rounded-tl-md p-3.5 text-sm leading-relaxed">
                <span className="font-semibold">Stockpot:</span> Buy 12kg
                tomatoes from Bay Leaf for{" "}
                <span className="tabular font-semibold">₹1,680</span>? That is
                over your ₹1,000 limit, so it is your call.
              </div>
              <div className="ml-auto w-fit rounded-2xl rounded-br-md bg-accent px-4 py-2.5 text-sm font-medium text-on-accent">
                👍
              </div>
              <div className="surface-sunk max-w-[95%] rounded-2xl rounded-tl-md p-3.5 text-sm leading-relaxed">
                Done. You will only be charged when it arrives and you have
                looked at it.
              </div>
            </div>
            <p className="mt-auto flex items-center gap-2 pt-5 text-xs text-faint">
              <Shield className="h-3.5 w-3.5" />
              Anything under your limit trades on its own.
            </p>
          </div>
        </div>
      </section>

      {/* ------------------------------------------------------- the chips */}
      <section className="mt-10 flex flex-wrap justify-center gap-2.5 sm:mt-14">
        <span className="chip chip-1">
          <Card className="h-3.5 w-3.5" />
          Charged only for what arrived
        </span>
        <span className="chip chip-2">
          <Shield className="h-3.5 w-3.5" />
          Your card limit is the hard ceiling
        </span>
        <span className="chip chip-3">
          <Chat className="h-3.5 w-3.5" />
          Every decision comes with its reason
        </span>
        <span className="chip chip-4">
          <Store className="h-3.5 w-3.5" />
          Reads sales straight from Square
        </span>
      </section>

      {/* ------------------------------------------------------ the threes */}
      <section className="mx-auto mt-16 max-w-4xl sm:mt-24">
        <h2 className="h1 text-center">Three promises, kept by machinery</h2>
        <p className="lede mx-auto mt-3 max-w-xl text-center">
          Not by policy. Each one is enforced somewhere your goodwill —
          and ours — cannot reach.
        </p>
        <div className="mt-10 grid gap-5 sm:grid-cols-3">
          {[
            {
              icon: <Shield className="h-5 w-5" />,
              title: "It cannot overspend",
              body: "You approve a ceiling once, with your fingerprint. Past it, the card network itself refuses — not our code.",
            },
            {
              icon: <Truck className="h-5 w-5" />,
              title: "No delivery, no money",
              body: "Payment fires only after a code is spoken at your door and you have looked at the food. 12 of 15kg usable? You pay for 12.",
            },
            {
              icon: <Chat className="h-5 w-5" />,
              title: "Nothing happens silently",
              body: "Every bid, pass and purchase is written down with its reason, in plain words you can read on the market screen.",
            },
          ].map((f) => (
            <div key={f.title} className="surface surface-hover p-6">
              <span className="surface-sunk inline-flex rounded-xl p-2.5 text-accent">
                {f.icon}
              </span>
              <h3 className="h2 mt-4">{f.title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-dim">{f.body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* ------------------------------------------------------- final ask */}
      <section className="mx-auto mt-16 max-w-2xl sm:mt-24">
        <div className="surface p-8 text-center sm:p-12">
          <h2 className="h1">
            Your first number is
            <br />
            two minutes away.
          </h2>
          <p className="lede mx-auto mt-3 max-w-md">
            Connect your till — or sample sales — and Stockpot shows you what
            went in the bin this month, with the working underneath.
          </p>
          <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
            <Link href="/onboarding" className="btn btn-accent btn-lg">
              Set up my kitchen
              <ArrowRight className="h-4 w-4" />
            </Link>
            <Link href="/market" className="btn btn-quiet btn-lg">
              Watch the live market
            </Link>
          </div>
        </div>
      </section>
    </div>
  );
}
