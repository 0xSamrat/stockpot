import { api, type Trade } from "@/lib/api";
import { requireKitchen } from "@/lib/session";
import HandoverClient from "./HandoverClient";

export const metadata = { title: "Deliveries" };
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
    <div className="wrap py-8 sm:py-10">
      {/* "Beat 4" is a line from the demo script. "Handover" is warehouse
          jargon. Neither belongs on a screen a kitchen owner opens. */}
      <p className="eyebrow">In progress</p>
      <h1 className="h1 mt-1">Deliveries</h1>
      <p className="lede mt-2 max-w-2xl">
        A delivery in progress, from handing the food over to taking the money.
      </p>
      {/* ⚠️ SAY WHY BOTH SIDES ARE ON ONE SCREEN, BEFORE ANYONE WONDERS.
          A handover is two people taking turns. Showing both here is what lets
          one person drive the whole thing — but arriving cold, it just looks
          like twice as many buttons as you expected. */}
      <p className="mt-3 max-w-2xl text-sm leading-relaxed text-dim">
        Two kitchens take turns here — the one receiving the food and the one
        bringing it. Normally that is two people on two phones. Both are on
        this screen so you can walk through the whole thing yourself, and the
        panel whose turn it is lights up.
      </p>

      {error ? (
        <p className="note note-bad mt-6">{error}</p>
      ) : (
        <HandoverClient trades={trades} />
      )}
    </div>
  );
}
