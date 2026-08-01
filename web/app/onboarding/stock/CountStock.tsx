"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

export type StockLine = {
  sku: string;
  name: string;
  unit: string;
  /** What we currently believe, so the box starts somewhere sensible. */
  qty: string;
};

/*
  Step 5. What is actually on the shelf right now.

  ⚠️ IT STARTS FROM WHAT WE BELIEVE, NOT FROM ZERO. Making someone type seven
  numbers from scratch is how you get seven numbers nobody checked. Pre-filled
  from the current count, they only change what has drifted.
*/
export default function CountStock({ lines }: { lines: StockLine[] }) {
  const router = useRouter();
  const [values, setValues] = useState<Record<string, string>>(
    Object.fromEntries(lines.map((l) => [l.sku, l.qty])),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const counts = lines
        .map((l) => ({ sku: l.sku, qty: values[l.sku]?.trim() }))
        .filter((c) => c.qty !== "" && c.qty !== undefined)
        .map((c) => ({ sku: c.sku, qty: Number(c.qty) }));

      if (counts.length === 0) throw new Error("Put a number against at least one item.");
      if (counts.some((c) => Number.isNaN(c.qty) || c.qty < 0)) {
        throw new Error("Quantities have to be numbers, and cannot be negative.");
      }

      const res = await fetch("/api/onboarding/stock-count", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ counts }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(
          typeof body?.detail === "string"
            ? body.detail
            : `That did not save (${res.status}).`,
        );
      }
      router.push("/onboarding");
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
      setBusy(false);
    }
  }

  // ⚠️ THIS USED TO SAY "connect your sales first" TO SOMEONE WHO ALREADY
  // HAD. Your ingredients come from what you have sold, so a till with no
  // sales in it produces no ingredients — and this page then had nothing to
  // show and nothing to click.
  if (lines.length === 0) {
    return (
      <div className="mt-8 rounded-lg border border-line bg-panel p-5">
        <p className="font-medium">Nothing to count yet</p>
        <p className="mt-2 text-sm text-dim">
          Your ingredient list is worked out from what you have sold, and no
          sales have come through your till yet. Once they do, everything you
          cook with appears here ready to count.
        </p>
        <a
          href="/onboarding/pos"
          className="mt-4 inline-block rounded bg-link px-4 py-2 text-sm font-medium text-bg"
        >
          Start with sample sales instead
        </a>
      </div>
    );
  }

  return (
    <div className="mt-8">
      <ul className="divide-y divide-line rounded-lg border border-line">
        {lines.map((l) => (
          <li key={l.sku} className="flex items-center gap-4 px-5 py-3">
            <label htmlFor={`qty-${l.sku}`} className="flex-1 text-sm">
              {l.name}
            </label>
            <input
              id={`qty-${l.sku}`}
              type="number"
              min="0"
              step="0.001"
              inputMode="decimal"
              value={values[l.sku] ?? ""}
              onChange={(e) =>
                setValues({ ...values, [l.sku]: e.target.value })
              }
              className="w-28 rounded border border-line bg-bg px-3 py-1.5 text-right font-mono text-sm"
            />
            <span className="w-8 shrink-0 text-sm text-dim">{l.unit}</span>
          </li>
        ))}
      </ul>

      <button
        onClick={save}
        disabled={busy}
        className="mt-5 rounded bg-link px-4 py-2 text-sm font-medium text-bg disabled:opacity-40"
      >
        {busy ? "Saving…" : "Save the count"}
      </button>

      {error && (
        <p className="mt-4 rounded border border-stop/40 bg-stop/10 px-4 py-3 text-sm text-stop">
          {error}
        </p>
      )}
    </div>
  );
}
