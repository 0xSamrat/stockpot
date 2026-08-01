"use client";

import { useState } from "react";

export type Status = {
  authorised: boolean;
  unknown?: boolean;
  live: boolean;
  cap_minor?: number;
  remaining_minor?: number;
  currency?: string;
  detail: string;
};

type Opened = {
  approve_url: string;
  cap_minor: number;
  live: boolean;
  detail: string;
  expires_note: string;
};

function money(minor: number, currency = "INR") {
  const symbol = { INR: "₹", USD: "$", GBP: "£", EUR: "€" }[currency] ?? "";
  return `${symbol}${(minor / 100).toLocaleString(undefined, {
    minimumFractionDigits: 2,
  })}`;
}

/*
  Authorising a card ahead of a trade.

  ⚠️ THE EXPIRY WARNING IS ON THE SCREEN, NOT BURIED. Nothing breaks when an
  approval lapses — the trade path simply asks again — but a green tick that
  quietly stopped meaning anything is worse than no tick at all.

  ⚠️ AND IT DOES NOT PROMISE A WINDOW. All we actually know is that ONE real
  charge, about two hours after the passkey, came back "expired authorization"
  (31 Jul). That means it was ALREADY dead by then — not that it lives two
  hours. Prava publishes no figure. Saying "about two hours" on a screen would
  promise time we have never measured.
*/
export default function AuthoriseCard({
  initial,
  limitMinor,
  currency,
  hasEmail,
}: {
  initial: Status;
  limitMinor: number;
  currency: string;
  /** Prava rejects an empty address, so there is nothing to click without one. */
  hasEmail: boolean;
}) {
  const [status, setStatus] = useState<Status>(initial);
  const [opened, setOpened] = useState<Opened | null>(null);
  const [cap, setCap] = useState(String(limitMinor / 100));
  const [busy, setBusy] = useState<"open" | "check" | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function open() {
    setBusy("open");
    setError(null);
    try {
      const value = Number(cap.trim());
      if (Number.isNaN(value) || value < 0) {
        throw new Error("The limit has to be a number, and cannot be negative.");
      }
      const res = await fetch("/api/onboarding/mandate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cap_minor: Math.round(value * 100) }),
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body?.detail ?? `That did not work (${res.status}).`);
      setOpened(body);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(null);
    }
  }

  async function check() {
    setBusy("check");
    setError(null);
    try {
      const res = await fetch("/api/onboarding/mandate-status");
      const body = await res.json();
      if (!res.ok) throw new Error(body?.detail ?? `Could not check (${res.status}).`);
      setStatus(body);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="mt-5 rounded-lg border border-line bg-panel p-5">
      <h2 className="font-medium">Authorise a card now (optional)</h2>
      <p className="mt-1 text-sm text-dim">
        Approve a spending ceiling with your passkey before you have won
        anything, so the first trade does not wait on you.
      </p>

      {status.authorised ? (
        <div className="mt-4 rounded border border-go/40 bg-go/10 px-4 py-3">
          <p className="text-sm font-medium text-go">Card approved</p>
          <p className="mt-1 text-sm text-dim">
            Up to {money(status.cap_minor ?? 0, status.currency)}
            {status.remaining_minor !== undefined &&
              ` · ${money(status.remaining_minor, status.currency)} left`}
          </p>
        </div>
      ) : !hasEmail ? (
        /* The approval is sent to that address, so there is genuinely
           nothing to click yet. Say why rather than showing a button that
           can only fail. */
        <p className="mt-4 rounded border border-line bg-bg px-4 py-3 text-sm text-dim">
          Add the email above first — that is where the approval gets sent.
        </p>
      ) : (
        <div className="mt-4">
          <label htmlFor="cap" className="block text-sm text-dim">
            Approve up to
          </label>
          <div className="mt-1 flex flex-wrap items-center gap-3">
            <span className="text-dim">
              {currency === "INR" ? "₹" : currency}
            </span>
            <input
              id="cap"
              type="number"
              min="0"
              step="1"
              inputMode="decimal"
              value={cap}
              onChange={(e) => setCap(e.target.value)}
              className="w-36 rounded border border-line bg-bg px-3 py-1.5 text-right font-mono text-sm"
            />
            <button
              onClick={open}
              disabled={busy !== null}
              className="rounded bg-link px-4 py-2 text-sm font-medium text-bg disabled:opacity-40"
            >
              {busy === "open" ? "Opening…" : "Authorise my card"}
            </button>
          </div>
        </div>
      )}

      {opened && !status.authorised && (
        <div className="mt-4 rounded border border-line bg-bg p-4">
          <p className="text-sm">{opened.detail}</p>
          <a
            href={opened.approve_url}
            target="_blank"
            rel="noreferrer"
            className="mt-3 inline-block rounded bg-link px-4 py-2 text-sm font-medium text-bg"
          >
            Open the approval page →
          </a>
          <button
            onClick={check}
            disabled={busy !== null}
            className="ml-3 rounded border border-line px-4 py-2 text-sm disabled:opacity-40"
          >
            {busy === "check" ? "Checking…" : "I have approved it"}
          </button>
          {!opened.live && (
            <p className="mt-3 text-sm text-warn">
              Sandbox — this is not a real card.
            </p>
          )}
        </div>
      )}

      {/* ⚠️ Stated whether or not a card is approved. This is the caveat that
          makes the tick honest. */}
      <p className="mt-4 border-t border-line pt-4 text-sm text-dim">
        <span className="text-ink">Worth knowing:</span> card approvals do not
        last long. We have seen one already dead two hours after approving it,
        and the real limit may well be shorter. If yours has lapsed by the time
        you win a trade, we simply ask you again — nothing is lost, and nothing
        is charged in the meantime.
      </p>

      {status.unknown && (
        <p className="mt-3 text-sm text-warn">{status.detail}</p>
      )}
      {error && (
        <p className="mt-3 rounded border border-stop/40 bg-stop/10 px-4 py-3 text-sm text-stop">
          {error}
        </p>
      )}
    </div>
  );
}
