"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Check } from "@/components/icons";

/*
  The kitchen's name, editable in place.

  ⚠️ WHY THIS MATTERS MORE THAN IT LOOKS. A new kitchen is named from the email
  address, so signing up as `bombaycanteen@gmail.com` produced "bombaycanteen's
  Kitchen". That name is not private — it is shown to every other kitchen in
  the market, and to strangers in judge mode. Nobody should have to show a
  mangled email address to a room.

  Hidden behind a pencil until you want it, because on the setup screen the
  name is a heading first and a setting second.
*/
export default function RenameKitchen({ name }: { name: string }) {
  const router = useRouter();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(name);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save() {
    const wanted = value.trim();
    if (!wanted) {
      setError("A kitchen needs a name.");
      return;
    }
    if (wanted === name) {
      setEditing(false);
      return;
    }

    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/onboarding/rename", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: wanted }),
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(
          typeof body?.detail === "string"
            ? body.detail
            : `That did not save (${res.status}).`,
        );
      }
      setEditing(false);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  if (!editing) {
    return (
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h1 className="h1">{name}</h1>
        <button
          onClick={() => {
            setValue(name);
            setError(null);
            setEditing(true);
          }}
          className="a-quiet text-sm"
        >
          rename
        </button>
      </div>
    );
  }

  return (
    <div>
      <label htmlFor="kitchen-name" className="label">
        What is your kitchen called?
      </label>
      <div className="mt-1.5 flex flex-wrap gap-2">
        <input
          id="kitchen-name"
          value={value}
          autoFocus
          maxLength={120}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") void save();
            if (e.key === "Escape") setEditing(false);
          }}
          placeholder="The Bombay Canteen"
          className="field min-w-56 flex-1 text-lg font-semibold"
        />
        <button onClick={save} disabled={busy} className="btn btn-accent">
          {busy ? "Saving…" : <>
            <Check className="h-4 w-4" />
            Save
          </>}
        </button>
        <button
          onClick={() => setEditing(false)}
          className="btn btn-quiet"
        >
          Cancel
        </button>
      </div>
      <p className="mt-2 text-xs text-faint">
        Other kitchens see this name when your agent bids, so use the one your
        customers know.
      </p>
      {error && <p className="note note-bad mt-3">{error}</p>}
    </div>
  );
}
