import { api, type Neighbours } from "@/lib/api";
import { requireKitchen, serviceHeaders } from "@/lib/session";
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
  const { user } = await requireKitchen();

  // Names and distances for every other kitchen, looked up once here. The
  // event feed cannot carry a distance — every browser gets the same event,
  // and "3.2 km away" is different for each viewer.
  const nearby = await api<Neighbours>("/kitchens/nearby", {
    headers: serviceHeaders(user.id),
  }).catch(() => null);

  const neighbourhood = Object.fromEntries(
    (nearby?.neighbours ?? []).map((n) => [
      n.restaurant_id,
      { name: n.name, distance_m: n.distance_m, in_range: n.in_range },
    ]),
  );

  return (
    <div className="wrap py-8 sm:py-10">
      <div className="mx-auto max-w-3xl">
        <p className="eyebrow">Live</p>
        <h1 className="h1 mt-1">The market</h1>
        <p className="mt-2 text-dim">
          Six kitchens, trading with each other. Nobody is touching this.
        </p>
        <MarketLive neighbourhood={neighbourhood} />
      </div>
    </div>
  );
}
