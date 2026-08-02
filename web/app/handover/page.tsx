import { api, type Trade } from "@/lib/api";
import { requireKitchen, serviceHeaders } from "@/lib/session";
import HandoverClient from "./HandoverClient";

export const metadata = { title: "Deliveries" };
export const dynamic = "force-dynamic";

/**
 * Beat 4. The trade list is fetched on the server; the interaction is a
 * client island so the API key is never shipped to the browser.
 *
 * ⚠️ YOUR TRADES. ONLY YOURS. NOTHING ELSE, EVER.
 *
 * This fetched with `STOCKPOT_API_KEY` unconditionally, so it showed the DEMO
 * kitchen's trades no matter who was signed in. You could drive a whole
 * delivery between two sample cafés, charge a card, and find your own earnings
 * page empty — because the money had gone to Cafe Bravo, which is not you.
 * Nothing on either screen said so.
 *
 * The first repair kept a fallback: no trades of your own, and the sample
 * kitchens appeared with a warning. That was still wrong. A delivery screen
 * showing somebody else's deliveries is confusing however loudly it is
 * labelled, and the fix for having no trades is to go and win one — not to be
 * handed a stranger's to play with. An honest empty state beats a borrowed
 * full one.
 */
export default async function HandoverPage() {
  const { user } = await requireKitchen();

  let trades: Trade[] = [];
  let error: string | null = null;
  try {
    trades = await api<Trade[]>("/fulfilment", {
      headers: serviceHeaders(user.id),
    });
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
