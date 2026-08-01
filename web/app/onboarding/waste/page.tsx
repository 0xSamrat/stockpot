import Link from "next/link";

import { ArrowLeft } from "@/components/icons";
import { api, money, type OnboardingState, type Waste } from "@/lib/api";
import { requireKitchen, serviceHeaders } from "@/lib/session";
import NextStep from "../NextStep";

export const metadata = { title: "What you throw away" };
export const dynamic = "force-dynamic";

/*
  Onboarding step 2. The first number a kitchen ever sees.

  ⚠️ IT IS AN ESTIMATE AND THIS PAGE SAYS SO, TWICE.

  Square supplies sales; nothing anywhere measures spoilage. The API returns
  `basis: "estimate"` and the working alongside the figure, and this page
  renders both. A big confident number with no provenance is the claim that
  falls apart the moment somebody asks how we know.

  Fetched on the server, so the kitchen's API key never reaches the browser.
*/

function Back() {
  return (
    <Link href="/onboarding" className="a-quiet inline-flex items-center gap-1.5 text-sm">
      <ArrowLeft className="h-3.5 w-3.5" />
      Back to setup
    </Link>
  );
}

export default async function WastePage({
  searchParams,
}: {
  // ⚠️ Next.js 16: searchParams is a Promise. Synchronous access was removed.
  searchParams: Promise<{ rate?: string }>;
}) {
  const { rate } = await searchParams;
  const query = rate ? `?spoilage_rate=${encodeURIComponent(rate)}` : "";

  // THEIR waste, not the shared demo kitchen's. `allowUnfinished` because
  // this is a setup screen — it has to work before setup is finished.
  const { user, state } = await requireKitchen({ allowUnfinished: true });

  let waste: Waste;
  try {
    waste = await api<Waste>(`/onboarding/waste${query}`, {
      headers: serviceHeaders(user.id),
    });
  } catch (err) {
    return (
      <Problem
        message={err instanceof Error ? err.message : "Something went wrong."}
        state={state}
      />
    );
  }

  // ⚠️ THE EMPTY STATE IS THE ONE THAT MOST NEEDS A WAY FORWARD.
  //
  // It used to say "no sales yet" and stop — no explanation of why, no way to
  // fix it, and no route onward. Connecting a Square account that has no
  // sales in it left you staring at this with nothing to click.
  if (!waste.ready) {
    return (
      <div className="wrap wrap-narrow py-8 sm:py-12">
        <Back />
        <div className="surface mt-4 p-6 sm:p-9">
          <h1 className="h1">Nothing to show yet</h1>
          <p className="mt-3 text-dim">{waste.message}</p>

          <div className="surface-sunk mt-6 rounded-3xl p-5">
            <p className="font-semibold">Why this is empty</p>
            <p className="mt-2 text-sm text-dim">
              This number is built from sales you have actually made. Your till
              is connected, but nothing has come through it yet — and Square
              will not let anyone add past sales, so an account created today
              starts empty.
            </p>
            <p className="mt-3 text-sm text-dim">
              Two ways forward. Ring up some sales in Square and they will
              appear here, or start with sample sales to see how the whole
              thing works.
            </p>
            <Link href="/onboarding/pos" className="btn btn-accent btn-sm mt-4">
              Start with sample sales
            </Link>
          </div>

          <p className="mt-6 text-sm text-faint">
            You do not have to wait for this. It fills in on its own, and the
            rest of the setup works without it.
          </p>

          <NextStep after={2} state={state} />
        </div>
      </div>
    );
  }

  const how = waste.how_we_got_this!;

  return (
    <div className="wrap wrap-narrow py-8 sm:py-12">
      <Back />

      <div className="surface mt-4 p-6 sm:p-9">
        <p className="eyebrow text-warn">Estimate — not a measurement</p>
        <h1 className="display tabular mt-3">
          {money(waste.total_wasted_minor ?? 0, waste.currency ?? "INR")}
        </h1>
        <p className="lede mt-2">
          went in the bin over the last {waste.days_with_data} days.
        </p>

        {waste.worst_item && (
          <p className="surface-sunk mt-6 rounded-3xl px-5 py-4 text-[1.0625rem] leading-relaxed">
            {waste.worst_item.sentence}
          </p>
        )}

        <section className="mt-10">
          <h2 className="eyebrow">Where it goes</h2>
          {/* Wide content scrolls inside its own box — the page never does. */}
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[28rem] text-sm">
              <thead className="text-left text-faint">
                <tr className="border-b border-line">
                  <th className="py-2.5 font-medium">Item</th>
                  <th className="py-2.5 text-right font-medium">Used</th>
                  <th className="py-2.5 text-right font-medium">Wasted</th>
                  <th className="py-2.5 text-right font-medium">Assumed</th>
                  <th className="py-2.5 text-right font-medium">Value</th>
                </tr>
              </thead>
              <tbody>
                {(waste.items ?? []).map((i) => (
                  <tr key={i.sku} className="border-b border-line/60 last:border-b-0">
                    <td className="py-2.5 font-medium">{i.name}</td>
                    <td className="tabular py-2.5 text-right text-dim">
                      {i.used_qty}
                      {i.unit}
                    </td>
                    <td className="tabular py-2.5 text-right">
                      {i.wasted_qty}
                      {i.unit}
                    </td>
                    <td className="tabular py-2.5 text-right text-dim">
                      {(Number(i.spoilage_rate) * 100).toFixed(0)}%
                    </td>
                    <td className="tabular py-2.5 text-right">
                      {i.priced ? (
                        money(i.wasted_minor, waste.currency ?? "INR")
                      ) : (
                        <span className="text-faint" title="no reference price">
                          —
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        {/* THE WORKING. This is what makes the headline defensible. */}
        <section className="note note-warn mt-10 rounded-3xl p-5 sm:p-6">
          <h2 className="font-semibold">How we got this</h2>
          <p className="mt-2 text-dim">{how.method}</p>
          <ul className="mt-3 space-y-1.5 text-sm">
            <li>
              <span className="font-medium text-go">Measured:</span>{" "}
              <span className="text-dim">{how.measured}</span>
            </li>
            <li>
              <span className="font-medium">Assumed:</span>{" "}
              <span className="text-dim">{how.assumed}</span>
            </li>
          </ul>
          <div className="mt-4 flex flex-wrap gap-2">
            {Object.entries(how.bands).map(([k, v]) => (
              <span key={k} className="chip text-xs">
                {k}: {v}
              </span>
            ))}
          </div>

          <form className="mt-5 flex flex-wrap items-center gap-2 text-sm">
            <label htmlFor="rate" className="text-dim">
              Know your real figure?
            </label>
            <input
              id="rate"
              name="rate"
              type="number"
              step="0.01"
              min="0"
              max="1"
              defaultValue={rate ?? ""}
              placeholder="0.06"
              className="field field-sm tabular w-24"
            />
            <button type="submit" className="btn btn-quiet btn-sm">
              Use mine
            </button>
          </form>

          {how.items_with_no_reference_price.length > 0 && (
            <p className="mt-4 text-xs text-dim">
              No reference price for{" "}
              {how.items_with_no_reference_price.join(", ")} — counted in
              quantity, worth nothing in the total. We do not invent a price to
              make the number bigger.
            </p>
          )}
        </section>

        <NextStep after={2} state={state} />
      </div>
    </div>
  );
}

function Problem({
  message,
  state,
}: {
  message: string;
  state: OnboardingState;
}) {
  return (
    <div className="wrap wrap-narrow py-8 sm:py-12">
      <Back />
      <div className="surface mt-4 p-6 sm:p-9">
        <h1 className="h1 text-stop">That did not work</h1>
        <p className="mt-3 text-dim">{message}</p>
        <p className="mt-4 text-sm text-faint">
          The web app and the API are deployed separately. If the API is down,
          this page has nothing to show — which is why it says so rather than
          rendering an empty screen.
        </p>
        {/* Even the failure branch goes somewhere. */}
        <NextStep after={2} state={state} />
      </div>
    </div>
  );
}
