"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

/*
  Step 8. Where the request to pay is sent.

  ⚠️ NO CARD NUMBER IS ENTERED HERE. A card CAN be authorised ahead of a
  trade — that is the section below this one — but it lapses after about two
  hours, so this address is the part that keeps working. Either way, no card
  number is ever stored by us.
*/
export default function PaymentEmail({ current }: { current: string | null }) {
  const router = useRouter();
  const [email, setEmail] = useState(current ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  async function save() {
    setBusy(true);
    setError(null);
    setSaved(null);
    try {
      const res = await fetch("/api/onboarding/payment-email", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: email.trim() }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(
          res.status === 422
            ? "That does not look like an email address."
            : typeof body?.detail === "string"
              ? body.detail
              : `That did not save (${res.status}).`,
        );
      }
      const body = await res.json();
      setSaved(body.detail);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-6">
      <div className="surface-sunk rounded-3xl p-5 sm:p-6">
        <label htmlFor="email" className="block font-semibold">
          Email your card is under
        </label>
        <p className="mt-1 text-sm text-dim">
          This is where the request to approve a payment arrives. You approve it
          with your fingerprint or face, on your own phone.
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <input
            id="email"
            type="email"
            inputMode="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@yourrestaurant.com"
            className="field min-w-56 flex-1"
          />
          <button
            onClick={save}
            disabled={busy || email.trim() === ""}
            className="btn btn-accent btn-sm"
          >
            {busy ? "Saving…" : "Save"}
          </button>
        </div>
      </div>

      <div className="surface-sunk mt-4 rounded-3xl p-5 sm:p-6">
        <p className="font-semibold">What we are not doing</p>
        <ul className="mt-2 space-y-2 text-sm text-dim">
          <li>
            <span className="font-medium text-ink">No card number is stored here.</span>{" "}
            Not by us, not now, not ever. Your card lives with Prava.
          </li>
          <li>
            <span className="font-medium text-ink">Nothing is charged in advance.</span>{" "}
            An authorisation is only opened once you have actually won a trade.
          </li>
          <li>
            <span className="font-medium text-ink">
              Money moves only after the food arrives
            </span>{" "}
            and you have accepted it. If half the order turns up, you are
            charged for half.
          </li>
        </ul>
      </div>

      {saved && <p className="note note-ok mt-4">{saved}</p>}
      {error && <p className="note note-bad mt-4">{error}</p>}
    </div>
  );
}
