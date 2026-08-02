"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Bolt, Check } from "@/components/icons";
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
        <div className="note note-ok rounded-3xl p-5">
          <p className="flex items-center gap-2 font-semibold">
            <Bolt className="h-4 w-4" />
            Trading for real
          </p>
          <p className="mt-1 text-dim">
            Your agent is bidding. It still asks you about anything over your
            spending limit.
          </p>
        </div>

        <details className="group mt-6">
          <summary className="a-quiet cursor-pointer list-none text-sm">
            <span className="inline-block transition-transform group-open:rotate-90">
              ▸
            </span>{" "}
            How you pay — email and card approval
          </summary>
          <div className="mt-3">
            <PaymentEmail current={email} />
            <AuthoriseCard
              initial={mandate}
              limitMinor={limitMinor}
              currency={currency}
              hasEmail={Boolean(email)}
            />
          </div>
        </details>

        <button
          onClick={() => set(true)}
          disabled={busy}
          className="btn btn-quiet mt-6"
        >
          {busy ? "Switching…" : "Go back to watching only"}
        </button>
        {error && <p className="note note-bad mt-4">{error}</p>}
      </div>
    );
  }

  return (
    <div className="mt-8">
      <div className="surface-sunk rounded-3xl p-5">
        <p className="font-semibold">Right now: watching only</p>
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
        <h2 className="font-semibold">How money works</h2>
        <ul className="mt-3 space-y-2.5 text-sm text-dim">
          {[
            <>
              You are charged{" "}
              <span className="font-medium text-ink">
                only after food arrives
              </span>{" "}
              and you have accepted it. Half turns up, you pay for half.
            </>,
            <>
              Anything over your spending limit{" "}
              <span className="font-medium text-ink">asks you first</span>, by
              text.
            </>,
            <>
              <span className="font-medium text-ink">
                Selling needs no card at all.
              </span>{" "}
              If your kitchen only sells spare food, the money comes to you.
            </>,
          ].map((line, i) => (
            <li key={i} className="flex items-start gap-2.5">
              <Check className="mt-0.5 h-4 w-4 flex-none text-go" />
              <span>{line}</span>
            </li>
          ))}
        </ul>
      </section>

      {/* Optional, and it says so. Never a gate.

          ⚠️ FOLDED, NOT REMOVED, AND STILL NOT BEHIND THE STOCK GATE. The
          note below at the old line 115 stands: counting your shelf and saying
          where a payment request should go have nothing to do with each other,
          and only the BUTTON waits on the count. A disclosure is not a gate —
          it is open to anyone, at any time, in one click. What it buys is that
          the screen no longer asks for a card in the same breath as it asks
          you to make a decision about trading. */}
      <details className="group mt-6">
        <summary className="a-quiet cursor-pointer list-none text-sm">
          <span className="inline-block transition-transform group-open:rotate-90">
            ▸
          </span>{" "}
          If you plan to buy, set up a card (optional)
        </summary>
        <div className="mt-3">
          <PaymentEmail current={email} />
          <AuthoriseCard
            initial={mandate}
            limitMinor={limitMinor}
            currency={currency}
            hasEmail={Boolean(email)}
          />
        </div>
      </details>

      {!stockCounted ? (
        <div className="mt-8 border-t border-line pt-6">
          <p className="note note-warn">
            Count your stock before trading for real. Trading on a guessed shelf
            spends real money on a guess, so this stays switched off until then.
          </p>
          <a href="/onboarding/stock" className="btn btn-accent mt-4">
            Count my stock
          </a>
        </div>
      ) : (
        <>
          <div className="mt-8 flex flex-wrap items-center gap-4 border-t border-line pt-6">
            <button
              onClick={() => set(false)}
              disabled={busy}
              className="btn btn-accent btn-lg"
            >
              <Bolt className="h-4 w-4" />
              {busy ? "Switching…" : "Start trading for real"}
            </button>
            <a href="/market" className="a-quiet text-sm">
              Keep watching for now
            </a>
          </div>
          <p className="mt-3 text-sm text-faint">
            Watching costs nothing and needs no card. You can switch either way
            whenever you like.
          </p>
        </>
      )}

      {error && <p className="note note-bad mt-4">{error}</p>}
    </div>
  );
}
