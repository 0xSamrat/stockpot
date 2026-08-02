import { ArrowRight, Card, Leaf, Store } from "@/components/icons";
import { money } from "@/lib/api";

/**
 * The diagram that answers "why did my money go through you?"
 *
 * ⚠️ IT USES THE KITCHEN'S OWN NUMBERS, not a worked example. "The buyer paid
 * ₹1,000, we kept ₹28, you get ₹972" lands; "buyer → platform → seller" does
 * not.
 *
 * Before there are any numbers it drops the figures ENTIRELY rather than
 * showing three em-dashes. A dash is not a fact, it is a gap where a fact
 * should be, and a new owner reading a row of them learns nothing except that
 * something is missing. Without them the same three boxes still answer the
 * question they came with: how does money reach my bank?
 *
 * The honest bit is the middle box. Money really does sit with Stockpot for a
 * while, and pretending the two kitchens pay each other directly would be a
 * lie that a judge could catch in one question.
 */
export default function MoneyFlow({
  earnedMinor,
  feesMinor,
  netMinor,
  feePercent,
  currency,
}: {
  earnedMinor: number;
  feesMinor: number;
  netMinor: number;
  feePercent: string;
  currency: string;
}) {
  const has = earnedMinor > 0;

  const steps = [
    {
      icon: <Card className="h-4 w-4" />,
      label: "The buyer's card",
      value: has ? money(earnedMinor, currency) : null,
      note: "Charged only after you deliver and they accept it.",
      tone: "text-ink",
    },
    {
      icon: <Leaf className="h-4 w-4" />,
      label: "Stockpot",
      value: has ? `− ${money(feesMinor, currency)}` : null,
      note: `We keep ${feePercent}. The money stops here on the way through.`,
      tone: "text-warn",
    },
    {
      icon: <Store className="h-4 w-4" />,
      label: "Your bank",
      value: has ? money(netMinor, currency) : null,
      note: "Sent by bank transfer, with a reference you can check.",
      tone: "text-go",
    },
  ];

  return (
    <section className="surface p-5 sm:p-7">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="h2">
          {has ? "Where your money goes" : "How the money will reach you"}
        </h2>
        {/* ⚠️ SAY THESE ARE LIFETIME FIGURES. Without it, "your bank
            ₹5,920.46" sits next to a headline of ₹1,858.47 owed and reads
            like a contradiction. */}
        {has && <span className="text-xs text-faint">every sale so far</span>}
      </div>
      <p className="mt-1.5 text-sm text-dim">
        It travels through us rather than straight from the other kitchen.
        Card networks will only pay a registered business, and a restaurant is
        not one.
      </p>

      <ol className="mt-5 grid gap-3 md:grid-cols-[1fr_auto_1fr_auto_1fr] md:items-stretch md:gap-2">
        {steps.map((s, i) => (
          <li key={s.label} className="contents">
            <div className="surface-sunk flex h-full flex-col gap-1 p-4">
              <span className="flex items-center gap-2 text-xs font-semibold tracking-wide text-faint uppercase">
                {s.icon}
                {s.label}
              </span>
              {s.value && (
                <span className={`tabular text-xl font-bold ${s.tone}`}>
                  {s.value}
                </span>
              )}
              <span className="mt-auto pt-1 text-xs leading-relaxed text-faint">
                {s.note}
              </span>
            </div>
            {i < steps.length - 1 && (
              <div
                className="flex items-center justify-center text-faint max-md:rotate-90 max-md:py-0.5"
                aria-hidden
              >
                <ArrowRight className="h-4 w-4" />
              </div>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}
