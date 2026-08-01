import { requireKitchen } from "@/lib/session";
import MarketLive from "./MarketLive";

export const metadata = { title: "Stockpot — the live market" };
export const dynamic = "force-dynamic";

/**
 * The market screen.
 *
 * A Server Component wrapper around a client island: only the SSE feed needs
 * to run in the browser, so only that part ships as client JavaScript.
 *
 * ⚠️ THIS PAGE USED TO BE PUBLIC. It showed whichever kitchen the one shared
 * API key belonged to, so a visitor was looking at someone else's stock and
 * money. `requireKitchen()` sends anyone who has not finished step 1 back to
 * /onboarding.
 */
export default async function MarketPage() {
  await requireKitchen();

  return (
    <>
      <div className="border-b border-line px-6 py-4">
        <h1 className="text-2xl font-semibold">The live market</h1>
        <p className="mt-1 text-sm text-dim">
          Six kitchens, trading with each other. Nobody is touching this.
        </p>
      </div>
      <MarketLive />
    </>
  );
}
