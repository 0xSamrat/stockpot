"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import AuthoriseCard, { type Status } from "../payment/AuthoriseCard";
import PaymentEmail from "../payment/PaymentEmail";

/*
  Step 4 — the last one, and the only one that is about money.

  ⚠️ THE CARD IS OFFERED HERE BUT NEVER REQUIRED. Two reasons, both real:

    1. a card approval dies in about two hours, so requiring one would lock a
       kitchen out of its own app by tea time
    2. a kitchen that only SELLS never needs a card — the money comes to them

  So the screen offers a genuine choice: start trading, or keep watching.
  "Keep watching" is a real answer, not a delay, and needs no payment details
  at all — a watching agent never buys anything.
*/
export default function GoLive({
  live,
  stockCounted,
  email,
  mandate,
  limitMinor,
  currency,
}: {
  live: boolean;
  stockCounted: boolean;
  email: string | null;
  mandate: Status;
  limitMinor: number;
  currency: string;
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

        <section className="mt-6">
          <h2 className="text-xs font-medium uppercase tracking-wide text-dim">
            How you pay
          </h2>
          <PaymentEmail current={email} />
          <AuthoriseCard
            initial={mandate}
            limitMinor={limitMinor}
            currency={currency}
            hasEmail={Boolean(email)}
          />
        </section>

        <button
          onClick={() => set(true)}
          disabled={busy}
          className="mt-6 rounded border border-line px-4 py-2 text-sm disabled:opacity-40"
        >
          {busy ? "Switching…" : "Go back to watching only"}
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

      {/* ⚠️ PAYMENT IS NOT BEHIND THE STOCK GATE.
          All of this — the explanation, the email, the card — used to sit
          inside the "have you counted stock?" branch, so anyone who had not
          counted yet opened this page, saw a single warning, and had no way
          to set up payment at all. Counting your shelf and telling us where
          to send a payment request have nothing to do with each other.
          Only the BUTTON waits on the stock count. */}
      <section className="mt-6">
        <h2 className="font-medium">How money works</h2>
        <ul className="mt-2 space-y-1.5 text-sm text-dim">
          <li>
            • You are charged{" "}
            <span className="text-ink">only after food arrives</span> and you
            have accepted it. Half turns up, you pay for half.
          </li>
          <li>
            • Anything over your spending limit{" "}
            <span className="text-ink">asks you first</span>, by text.
          </li>
          <li>
            • <span className="text-ink">Selling needs no card at all.</span> If
            your kitchen only sells spare food, the money comes to you.
          </li>
        </ul>
      </section>

      {/* Optional, and it says so. Never a gate. */}
      <section className="mt-6">
        <h2 className="text-xs font-medium uppercase tracking-wide text-dim">
          If you plan to buy (optional)
        </h2>
        <PaymentEmail current={email} />
        <AuthoriseCard
          initial={mandate}
          limitMinor={limitMinor}
          currency={currency}
          hasEmail={Boolean(email)}
        />
      </section>

      {!stockCounted ? (
        <div className="mt-8 border-t border-line pt-6">
          <p className="rounded border border-warn/40 bg-warn/10 px-4 py-3 text-sm text-warn">
            Count your stock before trading for real. Trading on a guessed
            shelf spends real money on a guess, so this stays switched off
            until then.
          </p>
          <a
            href="/onboarding/stock"
            className="mt-4 inline-block rounded bg-link px-5 py-2.5 font-medium text-bg"
          >
            Count my stock
          </a>
        </div>
      ) : (
        <>
          <div className="mt-8 flex flex-wrap items-center gap-4 border-t border-line pt-6">
            <button
              onClick={() => set(false)}
              disabled={busy}
              className="rounded bg-link px-5 py-2.5 font-medium text-bg disabled:opacity-40"
            >
              {busy ? "Switching…" : "Start trading for real"}
            </button>
            <a href="/market" className="text-sm text-link underline">
              Keep watching for now
            </a>
          </div>
          <p className="mt-3 text-sm text-dim">
            Watching costs nothing and needs no card. You can switch either way
            whenever you like.
          </p>
        </>
      )}

      {error && (
        <p className="mt-4 rounded border border-stop/40 bg-stop/10 px-4 py-3 text-sm text-stop">
          {error}
        </p>
      )}
    </div>
  );
}
