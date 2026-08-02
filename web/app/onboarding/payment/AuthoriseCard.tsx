"use client";

import { useEffect, useState } from "react";

import TestCard from "./TestCard";

import { Card, Check } from "@/components/icons";

export type Status = {
  authorised: boolean;
  unknown?: boolean;
  /** True when the REAL Prava client is in use — not "production". */
  live: boolean;
  /** True when no real money can move. This is the one screens should guard on. */
  sandbox?: boolean;
  cap_minor?: number;
  remaining_minor?: number;
  currency?: string;
  detail: string;
};

type Opened = {
  approve_url: string;
  cap_minor: number;
  live: boolean;
  sandbox?: boolean;
  detail: string;
  expires_note: string;
};

/** Every 3s for three minutes. Long enough for a passkey, short enough not to
 *  poll a third party for ever on a tab somebody wandered away from. */
const CHECK_EVERY_MS = 3_000;
const MAX_CHECKS = 60;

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
  const [watching, setWatching] = useState(false);
  const [error, setError] = useState<string | null>(null);

  /*
    ⚠️ THE TAB IS OPENED BEFORE THE FETCH, NOT AFTER, AND THAT IS DELIBERATE.

    `window.open` is only allowed while the browser is still handling the
    click. Opening it after `await fetch(...)` — which is where it naturally
    wants to go, since that is when the URL exists — gets it swallowed by the
    popup blocker, silently, in most browsers. So a blank tab is claimed on
    the click and pointed at the approval page a moment later.

    If the blocker eats it anyway, `opened.approve_url` is still rendered as
    an ordinary link. Never leave someone with no way through.
  */
  async function open() {
    setBusy("open");
    setError(null);

    // ⚠️ NO `noopener` HERE, AND IT IS NOT AN OVERSIGHT. With that flag
    // `window.open` returns NULL by design — the caller is not allowed a
    // handle — so there is nothing to point at the approval page and the tab
    // sits on about:blank for ever. Caught by a browser test doing exactly
    // that. The back-reference is dropped below instead, before the payment
    // page ever loads.
    const tab = window.open("", "_blank");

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
      if (tab && body.approve_url) {
        // Drop `window.opener` BEFORE navigating, so the payment page never
        // gets a reference back to this one — the protection `noopener`
        // would have given, without losing the handle.
        tab.opener = null;
        tab.location.replace(body.approve_url);
      }
      setWatching(true);
    } catch (err) {
      tab?.close();
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(null);
    }
  }

  /*
    ⚠️ IT WATCHES INSTEAD OF ASKING.

    Prava never calls us back, but `GET /onboarding/mandate` asks Prava whether
    a mandate for this owner has gone `available` — so approval IS detectable,
    and making someone confirm their own approval by hand was a question the
    app could answer itself.

    It gives up after three minutes rather than polling a third party for ever
    on a tab somebody left open. "I have approved it" stays on screen the whole
    time as the manual way through, for a blocked popup or a watch that timed
    out.
  */
  useEffect(() => {
    if (!watching || status.authorised) return;

    let tries = 0;
    const timer = setInterval(async () => {
      tries += 1;
      if (tries > MAX_CHECKS) {
        setWatching(false);
        clearInterval(timer);
        return;
      }
      try {
        const res = await fetch("/api/onboarding/mandate-status");
        if (!res.ok) return;
        const body = await res.json();
        if (body?.authorised) {
          setStatus(body);
          setWatching(false);
          clearInterval(timer);
        }
      } catch {
        /* a dropped poll is not a failure — the next one tries again */
      }
    }, CHECK_EVERY_MS);

    return () => clearInterval(timer);
  }, [watching, status.authorised]);

  async function check() {
    setBusy("check");
    setError(null);
    try {
      const res = await fetch("/api/onboarding/mandate-status");
      const body = await res.json();
      if (!res.ok) throw new Error(body?.detail ?? `Could not check (${res.status}).`);
      setStatus(body);
      if (body?.authorised) setWatching(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="surface-sunk mt-4 rounded-3xl p-5 sm:p-6">
      <h2 className="flex items-center gap-2 font-semibold">
        <Card className="h-4 w-4 text-accent" />
        Authorise a card now (optional)
      </h2>
      <p className="mt-1 text-sm text-dim">
        Approve a spending ceiling with your passkey before you have won
        anything, so the first trade does not wait on you.
      </p>

      {status.authorised ? (
        <div className="note note-ok mt-4">
          <p className="flex items-center gap-2 font-semibold">
            <Check className="h-4 w-4" />
            Card approved
          </p>
          <p className="tabular mt-1 text-dim">
            Up to {money(status.cap_minor ?? 0, status.currency)}
            {status.remaining_minor !== undefined &&
              ` · ${money(status.remaining_minor, status.currency)} left`}
          </p>
        </div>
      ) : !hasEmail ? (
        /* The approval is sent to that address, so there is genuinely
           nothing to click yet. Say why rather than showing a button that
           can only fail. */
        <p className="note mt-4">
          Add the email above first — that is where the approval gets sent.
        </p>
      ) : (
        <div className="mt-4">
          <label htmlFor="cap" className="label">
            Approve up to
          </label>
          <div className="mt-1.5 flex flex-wrap items-center gap-3">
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
              className="field field-sm tabular w-36 text-right"
            />
            <button
              onClick={open}
              disabled={busy !== null}
              className="btn btn-accent btn-sm"
            >
              {busy === "open" ? "Opening…" : "Authorise my card"}
            </button>
          </div>

          {/* Before you click, too — so it can be copied ahead of the
              approval page opening in another tab. */}
          {!opened && <TestCard sandbox={status.sandbox ?? !status.live} />}
        </div>
      )}

      {opened && !status.authorised && (
        <div className="surface-plain mt-4 rounded-2xl p-4">
          <p className="text-sm">{opened.detail}</p>

          {/* ⚠️ THE PAGE IS ALREADY OPEN IN ANOTHER TAB. This used to be the
              first of two buttons, so approving took three clicks: authorise,
              open, then tell us you had. It opens itself now, and this link
              is the way BACK to it — for a blocked popup or a closed tab. */}
          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2">
            {watching ? (
              <span className="flex items-center gap-2 text-sm text-dim">
                <span
                  className="inline-block h-2 w-2 animate-pulse rounded-full bg-warn"
                  aria-hidden
                />
                Waiting for you to approve it in the other tab…
              </span>
            ) : (
              <span className="text-sm text-dim">
                Not seeing it? Reopen the page and approve there.
              </span>
            )}
            <a
              href={opened.approve_url}
              target="_blank"
              rel="noreferrer"
              className="a-accent text-sm"
            >
              {watching ? "Reopen the approval page →" : "Open the approval page →"}
            </a>
            {/* Kept as the manual way through: a blocked popup, a watch that
                timed out, or somebody who simply wants to press something. */}
            <button
              onClick={check}
              disabled={busy !== null}
              className="btn btn-quiet btn-sm"
            >
              {busy === "check" ? "Checking…" : "I have approved it"}
            </button>
          </div>
          {/* ⚠️ SHOWN AT THE MOMENT IT IS NEEDED, not buried in a fixture.
              The approval page is open in the other tab and it is asking for
              a card RIGHT NOW — including an OTP that sandbox never sends,
              which blocked a whole demo run on 30 Jul. */}
          <TestCard sandbox={opened.sandbox ?? !opened.live} />
        </div>
      )}

      {/* ⚠️ Stated whether or not a card is approved. This is the caveat that
          makes the tick honest. */}
      <p className="mt-4 border-t border-line pt-4 text-sm leading-relaxed text-dim">
        <span className="font-medium text-ink">Worth knowing:</span> card
        approvals do not last long. We have seen one already dead two hours
        after approving it, and the real limit may well be shorter. If yours
        has lapsed by the time you win a trade, we simply ask you again —
        nothing is lost, and nothing is charged in the meantime.
      </p>

      {status.unknown && <p className="mt-3 text-sm text-warn">{status.detail}</p>}
      {error && <p className="note note-bad mt-3">{error}</p>}
    </div>
  );
}
