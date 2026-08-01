import Link from "next/link";
import { api, money, type Waste } from "@/lib/api";
import { requireKitchen, serviceHeaders } from "@/lib/session";

export const metadata = { title: "Stockpot — what you throw away" };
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
  const { user } = await requireKitchen({ allowUnfinished: true });

  let waste: Waste;
  try {
    waste = await api<Waste>(`/onboarding/waste${query}`, {
      headers: serviceHeaders(user.id),
    });
  } catch (err) {
    return (
      <Problem
        message={err instanceof Error ? err.message : "Something went wrong."}
      />
    );
  }

  if (!waste.ready) {
    return (
      <div className="mx-auto max-w-2xl px-6 py-16">
        <h1 className="text-3xl font-bold">Nothing to show yet</h1>
        <p className="mt-3 text-dim">{waste.message}</p>
        <Link
          href="/market"
          className="mt-6 inline-block rounded-lg border border-line px-4 py-2 text-sm hover:border-link"
        >
          Watch the market meanwhile
        </Link>
      </div>
    );
  }

  const how = waste.how_we_got_this!;

  return (
    <div className="mx-auto max-w-3xl px-6 py-12">
      <p className="text-xs uppercase tracking-widest text-warn">
        Estimate — not a measurement
      </p>
      <h1 className="mt-3 text-4xl font-bold tracking-tight sm:text-5xl">
        <span className="tabular text-go">
          {money(waste.total_wasted_minor ?? 0, waste.currency ?? "INR")}
        </span>
      </h1>
      <p className="mt-2 text-lg text-dim">
        went in the bin over the last {waste.days_with_data} days.
      </p>

      {waste.worst_item && (
        <p className="mt-6 rounded-xl border border-line bg-panel px-5 py-4 text-lg">
          {waste.worst_item.sentence}
        </p>
      )}

      <section className="mt-10">
        <h2 className="text-xs uppercase tracking-widest text-dim">
          Where it goes
        </h2>
        <table className="mt-3 w-full text-sm">
          <thead className="text-left text-dim">
            <tr className="border-b border-line">
              <th className="py-2 font-normal">Item</th>
              <th className="py-2 text-right font-normal">Used</th>
              <th className="py-2 text-right font-normal">Wasted</th>
              <th className="py-2 text-right font-normal">Assumed</th>
              <th className="py-2 text-right font-normal">Value</th>
            </tr>
          </thead>
          <tbody>
            {(waste.items ?? []).map((i) => (
              <tr key={i.sku} className="border-b border-line/60">
                <td className="py-2">{i.name}</td>
                <td className="tabular py-2 text-right text-dim">
                  {i.used_qty}
                  {i.unit}
                </td>
                <td className="tabular py-2 text-right">
                  {i.wasted_qty}
                  {i.unit}
                </td>
                <td className="tabular py-2 text-right text-dim">
                  {(Number(i.spoilage_rate) * 100).toFixed(0)}%
                </td>
                <td className="tabular py-2 text-right">
                  {i.priced ? (
                    money(i.wasted_minor, waste.currency ?? "INR")
                  ) : (
                    <span className="text-dim" title="no reference price">
                      —
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {/* THE WORKING. This is what makes the headline defensible. */}
      <section className="mt-10 rounded-xl border border-warn/30 bg-warn/5 p-5">
        <h2 className="font-semibold text-warn">How we got this</h2>
        <p className="mt-2 text-sm text-dim">{how.method}</p>
        <ul className="mt-3 space-y-1 text-sm">
          <li>
            <span className="text-go">Measured:</span> {how.measured}
          </li>
          <li>
            <span className="text-warn">Assumed:</span> {how.assumed}
          </li>
        </ul>
        <div className="mt-4 flex flex-wrap gap-2 text-xs">
          {Object.entries(how.bands).map(([k, v]) => (
            <span
              key={k}
              className="rounded-full border border-line px-3 py-1 text-dim"
            >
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
            className="w-24 rounded-lg border border-line bg-bg px-3 py-1.5"
          />
          <button
            type="submit"
            className="rounded-lg border border-line px-3 py-1.5 hover:border-link"
          >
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

      <Link
        href="/market"
        className="mt-8 inline-block rounded-lg bg-link px-5 py-3 font-semibold text-bg hover:opacity-90"
      >
        See who is trading near you
      </Link>
    </div>
  );
}

function Problem({ message }: { message: string }) {
  return (
    <div className="mx-auto max-w-2xl px-6 py-16">
      <h1 className="text-2xl font-bold text-stop">That did not work</h1>
      <p className="mt-3 text-dim">{message}</p>
      <p className="mt-4 text-sm text-dim">
        The web app and the API are deployed separately. If the API is down,
        this page has nothing to show — which is why it says so rather than
        rendering an empty screen.
      </p>
    </div>
  );
}
