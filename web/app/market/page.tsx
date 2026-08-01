import MarketLive from "./MarketLive";

export const metadata = { title: "Stockpot — the live market" };

/**
 * The market screen.
 *
 * A Server Component wrapper around a client island: only the SSE feed needs
 * to run in the browser, so only that part ships as client JavaScript.
 */
export default function MarketPage() {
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
