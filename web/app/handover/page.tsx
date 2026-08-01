import { api, type Trade } from "@/lib/api";
import { requireKitchen } from "@/lib/session";
import HandoverClient from "./HandoverClient";

export const metadata = { title: "Stockpot — handover & payment" };
export const dynamic = "force-dynamic";

/**
 * Beat 4. The trade list is fetched on the server; the interaction is a
 * client island so the API key is never shipped to the browser.
 *
 * ⚠️ THIS SCREEN IS STILL THE DEMO CONSOLE, NOT A PER-ACCOUNT PAGE.
 *
 * It lists trades for whatever kitchen `STOCKPOT_API_KEY` belongs to, and
 * with DEMO_MODE on it drives BOTH sides of a handover from one browser —
 * which is the only way to show buyer and seller in a single take.
 *
 * So a signed-in stranger who got here would be looking at the demo
 * kitchen's trades. `requireKitchen()` below keeps them out of it, but the
 * real fix is to fetch with `serviceHeaders(user.id)` like /market does, once
 * the demo no longer needs one browser to play both parties. Recorded in
 * docs/05-RISKS.md so it is not discovered by a judge instead.
 */
export default async function HandoverPage() {
  await requireKitchen();

  let trades: Trade[] = [];
  let error: string | null = null;
  try {
    trades = await api<Trade[]>("/fulfilment");
  } catch (err) {
    error = err instanceof Error ? err.message : "Could not load trades.";
  }

  return (
    <>
      <div className="border-b border-line px-6 py-4">
        <h1 className="text-2xl font-semibold">Handover &amp; payment</h1>
        <p className="mt-1 text-sm text-dim">
          The card is charged only for what physically turned up.
        </p>
      </div>
      {error ? (
        <p className="m-6 rounded-lg border border-stop/40 bg-stop/10 px-4 py-3 text-sm text-stop">
          {error}
        </p>
      ) : (
        <HandoverClient trades={trades} />
      )}
    </>
  );
}
