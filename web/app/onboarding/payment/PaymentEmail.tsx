"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

/*
  Step 8. Where the request to pay is sent.

  ⚠️ NO CARD IS ENTERED HERE, AND THAT IS NOT A SHORTCUT. A Prava
  authorisation needs the owner's passkey and expires quickly, so nothing can
  be authorised ahead of a trade — pre-authorising was tried and does not
  work. The screen says so plainly rather than implying a card is on file.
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
    <div className="mt-8">
      <div className="rounded-lg border border-line bg-panel p-5">
        <label htmlFor="email" className="block text-sm font-medium">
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
            className="min-w-64 flex-1 rounded border border-line bg-bg px-3 py-2 text-sm"
          />
          <button
            onClick={save}
            disabled={busy || email.trim() === ""}
            className="rounded bg-link px-4 py-2 text-sm font-medium text-bg disabled:opacity-40"
          >
            {busy ? "Saving…" : "Save"}
          </button>
        </div>
      </div>

      <div className="mt-5 rounded-lg border border-line bg-panel/50 p-5">
        <p className="font-medium">What we are not doing</p>
        <ul className="mt-2 space-y-1.5 text-sm text-dim">
          <li>
            • <span className="text-ink">No card number is stored here.</span>{" "}
            Not by us, not now, not ever. Your card lives with Prava.
          </li>
          <li>
            • <span className="text-ink">Nothing is charged in advance.</span>{" "}
            An authorisation is only opened once you have actually won a trade.
          </li>
          <li>
            • <span className="text-ink">
              Money moves only after the food arrives
            </span>{" "}
            and you have accepted it. If half the order turns up, you are
            charged for half.
          </li>
        </ul>
      </div>

      {saved && (
        <p className="mt-4 rounded border border-go/40 bg-go/10 px-4 py-3 text-sm text-go">
          {saved}
        </p>
      )}
      {error && (
        <p className="mt-4 rounded border border-stop/40 bg-stop/10 px-4 py-3 text-sm text-stop">
          {error}
        </p>
      )}
    </div>
  );
}
