"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

/*
  Step 6. How much the agent may spend without asking.

  ⚠️ THE BOX IS IN RUPEES, THE API IS IN PAISE. Money is integer minor units
  everywhere behind this line — never a float. The one conversion happens
  here, on the way out.
*/
const PRESETS = [50_000, 100_000, 250_000, 500_000];

export default function SetLimit({ currentMinor }: { currentMinor: number }) {
  const router = useRouter();
  const [rupees, setRupees] = useState(String(currentMinor / 100));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  async function save(amountMinor: number) {
    setBusy(true);
    setError(null);
    setSaved(null);
    try {
      const res = await fetch("/api/onboarding/spending-limit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ amount_minor: amountMinor }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(
          typeof body?.detail === "string"
            ? body.detail
            : `That did not save (${res.status}).`,
        );
      }
      const body = await res.json();
      setSaved(body.detail);
      setRupees(String(amountMinor / 100));
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  function saveTyped() {
    const value = Number(rupees.trim());
    if (Number.isNaN(value) || value < 0) {
      setError("That needs to be a number, and it cannot be negative.");
      return;
    }
    save(Math.round(value * 100));
  }

  return (
    <div className="mt-8">
      <div className="flex flex-wrap gap-2">
        {PRESETS.map((minor) => (
          <button
            key={minor}
            onClick={() => save(minor)}
            disabled={busy}
            className={`chip tabular ${
              minor === currentMinor
                ? "border-accent text-accent"
                : ""
            }`}
          >
            ₹{(minor / 100).toLocaleString()}
          </button>
        ))}
      </div>

      <div className="mt-6 flex flex-wrap items-end gap-3">
        <div>
          <label htmlFor="limit" className="label">
            Or set your own
          </label>
          <div className="mt-1.5 flex items-center gap-2">
            <span className="text-dim">₹</span>
            <input
              id="limit"
              type="number"
              min="0"
              step="1"
              inputMode="decimal"
              value={rupees}
              onChange={(e) => setRupees(e.target.value)}
              className="field field-sm tabular w-36 text-right"
            />
          </div>
        </div>
        <button onClick={saveTyped} disabled={busy} className="btn btn-accent btn-sm">
          {busy ? "Saving…" : "Save"}
        </button>
      </div>

      <p className="mt-4 text-sm text-faint">
        Set it to ₹0 and every single trade will ask you first.
      </p>

      {saved && <p className="note note-ok mt-4">{saved}</p>}
      {error && <p className="note note-bad mt-4">{error}</p>}
    </div>
  );
}
