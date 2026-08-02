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
export default function CountStock({
  lines,
  nextHref,
}: {
  lines: StockLine[];
  /**
   * Where finishing this step leads. Saving used to bounce back to the setup
   * hub, so the flow stopped dead at every step and made you find your own way
   * on. Computed on the server, which is the only place that knows what is
   * still outstanding.
   */
  nextHref: string;
}) {
  const router = useRouter();
  const [values, setValues] = useState<Record<string, string>>(
    Object.fromEntries(lines.map((l) => [l.sku, l.qty])),
  );
  const [busy, setBusy] = useState(false);
  const [filling, setFilling] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  /*
    ⚠️ IT FILLS THE BOXES IN. IT DOES NOT SAVE.

    Saving straight from a button would tick "count what is on your shelf" for
    a shelf nobody looked at, and hand the agent stock it trusts off the back
    of a click nobody read. You still press Save, and you can change anything
    first — which is the difference between a shortcut and a lie.

    The numbers come from this kitchen's OWN sales, so a real Square account
    gets quantities that match what it actually sells.
  */
  async function fillItIn() {
    setFilling(true);
    setError(null);
    setNote(null);
    try {
      const res = await fetch("/api/onboarding/suggested-stock");
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(
          typeof body?.detail === "string"
            ? body.detail
            : `Could not work out a suggestion (${res.status}).`,
        );
      }
      const suggested: { sku: string; qty: string }[] = body.counts ?? [];
      if (suggested.length === 0) {
        setError(body.detail ?? "Nothing to suggest yet.");
        return;
      }
      setValues((was) => ({
        ...was,
        ...Object.fromEntries(suggested.map((c) => [c.sku, c.qty])),
      }));
      setNote(body.detail);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setFilling(false);
    }
  }

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const counts = lines
        .map((l) => ({ sku: l.sku, qty: values[l.sku]?.trim() }))
        .filter((c) => c.qty !== "" && c.qty !== undefined)
        .map((c) => ({ sku: c.sku, qty: Number(c.qty) }));

      if (counts.length === 0)
        throw new Error("Put a number against at least one item.");
      if (counts.some((c) => Number.isNaN(c.qty) || c.qty < 0)) {
        throw new Error(
          "Quantities have to be numbers, and cannot be negative.",
        );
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
      router.push(nextHref);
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
      <div className="surface-sunk mt-8 rounded-3xl p-6">
        <p className="font-semibold">Nothing to count yet</p>
        <p className="mt-2 text-sm text-dim">
          Your ingredient list is worked out from what you have sold, and no
          sales have come through your till yet. Once they do, everything you
          cook with appears here ready to count.
        </p>
        <a href="/onboarding/pos" className="btn btn-accent btn-sm mt-4">
          Start with sample sales instead
        </a>
      </div>
    );
  }

  return (
    <div className="mt-8">
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <button
          onClick={fillItIn}
          disabled={filling || busy}
          className="btn btn-ghost btn-sm"
        >
          {filling ? "Working it out…" : "Fill in sensible numbers"}
        </button>
        <span className="text-xs text-faint">
          Just trying it out? These are worked out from your own sales.
        </span>
      </div>

      {note && <p className="note note-warn mb-4">{note}</p>}

      <ul className="surface-sunk rows rounded-3xl">
        {lines.map((l) => (
          <li
            key={l.sku}
            className="flex items-center gap-3 px-4 py-3 sm:gap-4 sm:px-5"
          >
            <label
              htmlFor={`qty-${l.sku}`}
              className="min-w-0 flex-1 text-sm font-medium"
            >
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
              className="field field-sm tabular w-24 flex-none text-right sm:w-28"
            />
            <span className="w-8 flex-none text-sm text-faint">{l.unit}</span>
          </li>
        ))}
      </ul>

      <button onClick={save} disabled={busy} className="btn btn-accent mt-5">
        {busy ? "Saving…" : "Save the count"}
      </button>

      {error && <p className="note note-bad mt-4">{error}</p>}
    </div>
  );
}
