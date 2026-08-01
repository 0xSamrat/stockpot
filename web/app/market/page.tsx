import { requireKitchen } from "@/lib/session";
import MarketLive from "./MarketLive";

export const metadata = { title: "The live market" };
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
    <div className="wrap py-8 sm:py-10">
      <div className="mx-auto max-w-3xl">
        <p className="eyebrow">Live</p>
        <h1 className="h1 mt-1">The market</h1>
        <p className="mt-2 text-dim">
          Six kitchens, trading with each other. Nobody is touching this.
        </p>
        <MarketLive />
      </div>
    </div>
  );
}
