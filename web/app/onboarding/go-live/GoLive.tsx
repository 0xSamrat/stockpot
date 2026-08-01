"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

/*
  Step 4. Turning shadow mode off.

  ⚠️ THE API REFUSES THIS WITHOUT A STOCK COUNT, and it is right to — trading
  on guessed stock spends real money on a guess. So the page says so BEFORE
  the button, rather than letting someone click and collect a 409.
*/
export default function GoLive({
  live,
  stockCounted,
}: {
  live: boolean;
  stockCounted: boolean;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function set(watching: boolean) {
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/onboarding/shadow-mode", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ watching }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(
          typeof body?.detail === "string"
            ? body.detail
            : `That did not work (${res.status}).`,
        );
      }
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  if (live) {
    return (
      <div className="mt-8">
        <div className="rounded-lg border border-go/40 bg-go/10 px-5 py-4">
          <p className="font-medium text-go">Trading for real</p>
          <p className="mt-1 text-sm text-dim">
            Your agent is bidding. It still asks you about anything over your
            spending limit.
          </p>
        </div>
        <button
          onClick={() => set(true)}
          disabled={busy}
          className="mt-4 rounded border border-line px-4 py-2 text-sm disabled:opacity-40"
        >
          {busy ? "Switching…" : "Put it back to watching only"}
        </button>
        {error && (
          <p className="mt-4 rounded border border-stop/40 bg-stop/10 px-4 py-3 text-sm text-stop">
            {error}
          </p>
        )}
      </div>
    );
  }

  return (
    <div className="mt-8">
      <div className="rounded-lg border border-line bg-panel px-5 py-4">
        <p className="font-medium">Right now: watching only</p>
        <p className="mt-1 text-sm text-dim">
          Your agent looks at every auction and writes down what it would have
          done. It places no bids and spends nothing. You can read those
          decisions on the market screen.
        </p>
      </div>

      {!stockCounted ? (
        <p className="mt-5 rounded border border-warn/40 bg-warn/10 px-4 py-3 text-sm text-warn">
          Count your stock first. Trading for real on a guessed shelf spends
          real money on a guess, so this stays switched off until then.
        </p>
      ) : (
        <button
          onClick={() => set(false)}
          disabled={busy}
          className="mt-5 rounded bg-link px-4 py-2 text-sm font-medium text-bg disabled:opacity-40"
        >
          {busy ? "Switching…" : "Let it trade for real"}
        </button>
      )}

      {error && (
        <p className="mt-4 rounded border border-stop/40 bg-stop/10 px-4 py-3 text-sm text-stop">
          {error}
        </p>
      )}
    </div>
  );
}
