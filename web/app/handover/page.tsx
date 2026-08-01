import { api, type Trade } from "@/lib/api";
import HandoverClient from "./HandoverClient";

export const metadata = { title: "Stockpot — handover & payment" };
export const dynamic = "force-dynamic";

/**
 * Beat 4. The trade list is fetched on the server; the interaction is a
 * client island so the API key is never shipped to the browser.
 */
export default async function HandoverPage() {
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
