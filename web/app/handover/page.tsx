import { api, type Trade } from "@/lib/api";
import { requireKitchen, serviceHeaders } from "@/lib/session";
import HandoverClient from "./HandoverClient";

export const metadata = { title: "Deliveries" };
export const dynamic = "force-dynamic";

/**
 * Beat 4. The trade list is fetched on the server; the interaction is a
 * client island so the API key is never shipped to the browser.
 *
 * ⚠️ YOUR OWN TRADES FIRST. THE DEMO KITCHENS ONLY IF YOU HAVE NONE.
 *
 * This used to fetch with `STOCKPOT_API_KEY` unconditionally, so it always
 * showed the DEMO kitchen's trades no matter who was signed in. You could then
 * drive a whole delivery between two sample cafés, charge a card, and find
 * your own earnings page empty — because the money had gone to Cafe Bravo,
 * which is not you. Nothing on either screen said so. That cost a real hour on
 * 3 Aug and it read as a broken earnings page rather than as two screens about
 * two different kitchens.
 *
 * So: ask for the signed-in kitchen's trades first, the way /market does. If
 * it has any, those are what you see and the money lands where you expect.
 * Only when it has none does the demo console appear — and then it says
 * plainly whose trades they are and where the money goes.
 */
export default async function HandoverPage() {
  const { user } = await requireKitchen();

  let trades: Trade[] = [];
  let demo = false;
  let error: string | null = null;
  try {
    trades = await api<Trade[]>("/fulfilment", {
      headers: serviceHeaders(user.id),
    });
    if (trades.length === 0) {
      // Nothing of your own yet. Fall back to the sample kitchens so the
      // screen can still be walked through — clearly labelled as theirs.
      trades = await api<Trade[]>("/fulfilment");
      demo = trades.length > 0;
    }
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
        <HandoverClient trades={trades} demo={demo} />
      )}
    </div>
  );
}
