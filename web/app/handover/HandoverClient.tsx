"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { money, type Fulfilment, type Trade } from "@/lib/api";

/*
  Beat 4 — the handover, where money moves.

  Both parties are on screen because a demo has one browser. That is a
  presentation shortcut, NOT a security one: every request names which party is
  acting, the server uses that kitchen's key, and the API enforces the roles.
  The two "prove it" buttons call an endpoint as the WRONG party on purpose and
  show the 403 — that refusal is the entire mechanism.

    enroute / verify   SELLER   they type the code the buyer tells them
    inspect            BUYER    they are the one looking at the food
    charge             SELLER   asking to be paid for what was accepted
*/

type Out = { tone: "ok" | "bad" | "warn"; text: string } | null;

async function call(
  path: string,
  as: string,
  init?: { method?: string; body?: unknown },
) {
  const res = await fetch(
    `/api/fulfilment/${path}?as=${encodeURIComponent(as)}`,
    {
      method: init?.method ?? "GET",
      headers: { "Content-Type": "application/json" },
      body: init?.body === undefined ? undefined : JSON.stringify(init.body),
    },
  );
  return { ok: res.ok, status: res.status, body: await res.json() };
}

export default function HandoverClient({ trades }: { trades: Trade[] }) {
  const [listingId, setListingId] = useState(trades[0]?.listing_id ?? "");
  const [state, setState] = useState<Fulfilment | null>(null);
  const [seller, setSeller] = useState("");
  const [buyer, setBuyer] = useState("");

  const [code, setCode] = useState<string | null>(null);
  const [typed, setTyped] = useState("");
  const [outcome, setOutcome] = useState("accepted");
  const [qty, setQty] = useState("");

  const [codeOut, setCodeOut] = useState<Out>(null);
  const [enrouteOut, setEnrouteOut] = useState<Out>(null);
  const [verifyOut, setVerifyOut] = useState<Out>(null);
  const [inspectOut, setInspectOut] = useState<Out>(null);
  const [chargeOut, setChargeOut] = useState<Out>(null);
  const [proofBuyer, setProofBuyer] = useState<Out>(null);
  const [proofSeller, setProofSeller] = useState<Out>(null);

  const refresh = useCallback(async () => {
    if (!listingId) return;
    // Either party can read the state, so ask as whichever we know.
    const who = seller || buyer || "";
    const { ok, body } = await call(listingId, who);
    if (ok) {
      setState(body);
      setSeller(body.seller.name);
      setBuyer(body.buyer.name);
      if (!qty) setQty(body.qty);
    }
  }, [listingId, seller, buyer, qty]);

  /*
    Load the selected trade. Deliberately keyed on the LISTING only — refresh
    also reads seller/buyer/qty, but those are outputs of this fetch, and
    depending on them would refetch once for every answer.

    The ref dance keeps the effect honest about that: it always calls the
    LATEST refresh without listing refresh itself as a dependency.
  */
  const refreshRef = useRef(refresh);
  useEffect(() => {
    refreshRef.current = refresh;
  }, [refresh]);
  useEffect(() => {
    void refreshRef.current();
  }, [listingId]);

  if (!trades.length) {
    return (
      <p className="surface mt-6 px-6 py-10 text-center text-dim">
        No won auctions yet. Leave the market running for a minute — the brain
        finds something about to spoil, and a winner appears here.
      </p>
    );
  }

  const step = (done: boolean, now: boolean, n: number, label: string) => (
    <div
      key={label}
      className={`flex items-center gap-2 text-sm ${
        done ? "text-go" : now ? "text-ink" : "text-faint"
      }`}
    >
      <span
        className={`flex h-6 w-6 flex-none items-center justify-center rounded-full border text-[11px] font-semibold ${
          done
            ? "border-transparent bg-(--c-go-soft) text-go"
            : now
              ? "border-transparent bg-accent text-on-accent"
              : "border-edge"
        }`}
      >
        {done ? "✓" : n}
      </span>
      {label}
    </div>
  );

  const flags = [
    true,
    !!state?.code_issued,
    !!state?.enroute,
    !!state?.code_accepted,
    !!state?.outcome,
    state?.status === "settled",
  ];
  const nowIdx = flags.indexOf(false);

  return (
    <div className="mt-6">
      <div className="surface p-4 sm:p-5">
        <div className="flex flex-wrap items-center gap-3">
          <label htmlFor="trade" className="eyebrow">
            Trade
          </label>
          <select
            id="trade"
            value={listingId}
            onChange={(e) => setListingId(e.target.value)}
            className="field field-sm w-full min-w-0 sm:w-auto sm:min-w-72 sm:flex-none"
          >
            {trades.map((t) => (
              <option key={t.listing_id} value={t.listing_id}>
                {t.qty}
                {t.unit} · {money(t.price_minor)} · {t.kind}
              </option>
            ))}
          </select>
          <button onClick={() => void refresh()} className="btn btn-quiet btn-sm">
            refresh
          </button>
        </div>

        <div className="mt-4 flex flex-wrap gap-x-5 gap-y-2 border-t border-line pt-4">
          {["won", "code issued", "en route", "code checked", "inspected", "paid"].map(
            (label, i) => step(flags[i], i === nowIdx, i + 1, label),
          )}
        </div>
      </div>

      <div className="mt-5 grid gap-5 md:grid-cols-2">
        {/* ---------------- BUYER ---------------- */}
        <section className="surface overflow-hidden">
          <h2 className="flex items-center justify-between border-b border-line px-5 py-3.5">
            <span className="eyebrow">Buyer</span>
            <span className="font-semibold">{buyer || "—"}</span>
          </h2>
          <div className="space-y-6 p-5">
            <div>
              <button
                onClick={async () => {
                  const { ok, body } = await call(`${listingId}/code`, buyer);
                  if (!ok)
                    return setCodeOut({ tone: "bad", text: body.detail });
                  setCode(body.code);
                  setCodeOut({
                    tone: "ok",
                    text: "Now read it out to the driver.",
                  });
                  void refresh();
                }}
                className="btn btn-accent"
              >
                Show my delivery code
              </button>
              <p className="mt-2 text-sm text-dim">
                Only the buyer can ever see this. Saying it out loud is what
                proves the driver is really there.
              </p>
              {code && (
                <div className="surface-sunk tabular mt-3 rounded-2xl py-4 text-center font-mono text-4xl font-bold tracking-[0.3em] text-warn sm:text-5xl">
                  {code}
                </div>
              )}
              <Note out={codeOut} />
            </div>

            <div>
              <p className="font-semibold">What actually turned up?</p>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <select
                  value={outcome}
                  onChange={(e) => setOutcome(e.target.value)}
                  className="field field-sm w-auto"
                >
                  <option value="accepted">all of it</option>
                  <option value="partial">only some of it</option>
                  <option value="rejected">nothing usable</option>
                </select>
                <input
                  value={qty}
                  onChange={(e) => setQty(e.target.value)}
                  className="field field-sm tabular w-24"
                />
                <span className="text-xs text-faint">{state?.unit}</span>
                <button
                  disabled={!state?.code_accepted || !!state?.outcome}
                  onClick={async () => {
                    const { ok, body } = await call(
                      `${listingId}/inspect`,
                      buyer,
                      {
                        method: "POST",
                        body: {
                          outcome,
                          accepted_qty: outcome === "rejected" ? "0" : qty,
                        },
                      },
                    );
                    setInspectOut(
                      ok
                        ? {
                            tone:
                              body.outcome === "rejected" ? "warn" : "ok",
                            text: `Recorded: ${body.outcome}, ${body.accepted_qty} accepted.`,
                          }
                        : { tone: "bad", text: String(body.detail) },
                    );
                    void refresh();
                  }}
                  className="btn btn-accent btn-sm"
                >
                  Confirm
                </button>
              </div>
              <Note out={inspectOut} />
            </div>

            <div>
              <button
                onClick={async () => {
                  const { status, body } = await call(
                    `${listingId}/verify`,
                    buyer,
                    { method: "POST", body: { code: "ABC123" } },
                  );
                  setProofBuyer(
                    status === 403
                      ? {
                          tone: "ok",
                          text: `HTTP 403 — "${body.detail}". The buyer already knows the code, so letting them enter it would prove nothing.`,
                        }
                      : {
                          tone: "bad",
                          text: `Expected 403, got ${status}. THAT IS A BUG.`,
                        },
                  );
                }}
                className="a-quiet text-xs"
              >
                prove it: try to verify the code as the buyer
              </button>
              <Note out={proofBuyer} />
            </div>
          </div>
        </section>

        {/* ---------------- SELLER ---------------- */}
        <section className="surface overflow-hidden">
          <h2 className="flex items-center justify-between border-b border-line px-5 py-3.5">
            <span className="eyebrow">Seller</span>
            <span className="font-semibold">{seller || "—"}</span>
          </h2>
          <div className="space-y-6 p-5">
            <div>
              <button
                disabled={!!state?.enroute}
                onClick={async () => {
                  const { ok, body } = await call(
                    `${listingId}/enroute`,
                    seller,
                    { method: "POST" },
                  );
                  setEnrouteOut(
                    ok
                      ? {
                          tone: "ok",
                          text: `Window open until ${new Date(body.window_closes_at).toLocaleTimeString()}`,
                        }
                      : { tone: "bad", text: String(body.detail) },
                  );
                  void refresh();
                }}
                className="btn btn-accent"
              >
                On my way
              </button>
              <p className="mt-2 text-sm text-dim">
                Opens a two-hour window. Miss it and the code is dead.
              </p>
              <Note out={enrouteOut} />
            </div>

            <div>
              <p className="font-semibold">
                Type the code the buyer just told you
              </p>
              <div className="mt-2 flex flex-wrap gap-2">
                <input
                  value={typed}
                  onChange={(e) => setTyped(e.target.value.toUpperCase())}
                  maxLength={6}
                  placeholder="ABC123"
                  className="field w-36 font-mono tracking-[0.2em]"
                />
                <button
                  disabled={!state?.enroute || !!state?.code_accepted}
                  onClick={async () => {
                    const { ok, body } = await call(
                      `${listingId}/verify`,
                      seller,
                      { method: "POST", body: { code: typed } },
                    );
                    if (!ok)
                      return setVerifyOut({
                        tone: "bad",
                        text: String(body.detail),
                      });
                    setVerifyOut({
                      tone: body.ok ? "ok" : "bad",
                      text: body.ok
                        ? "Code accepted — the driver is genuinely here."
                        : `${body.reason} (${body.attempts_remaining} tries left)`,
                    });
                    void refresh();
                  }}
                  className="btn btn-accent btn-sm"
                >
                  Check
                </button>
              </div>
              <Note out={verifyOut} />
            </div>

            <div>
              <button
                disabled={!state?.outcome || state?.outcome === "rejected"}
                onClick={async () => {
                  const { ok, body } = await call(
                    `${listingId}/charge`,
                    seller,
                    { method: "POST" },
                  );
                  if (!ok)
                    return setChargeOut({
                      tone: "bad",
                      text:
                        typeof body.detail === "string"
                          ? body.detail
                          : JSON.stringify(body.detail),
                    });
                  const via =
                    body.payment_client === "prava-live"
                      ? "charged through Prava — real card"
                      : "recorded-fixture fake (Prava not configured)";
                  setChargeOut({
                    tone: "ok",
                    text: `${money(body.amount_minor, body.currency)} — ${body.status} · ${via}. ${
                      body.already_existed
                        ? "Already charged; this press called nothing."
                        : "Charged once. Press again and nothing more moves."
                    }`,
                  });
                  void refresh();
                }}
                className="btn btn-go"
              >
                Charge the card
              </button>
              <p className="mt-2 text-sm text-dim">
                Idempotent. Press it twice — the second press charges nothing
                and says so.
              </p>
              <Note out={chargeOut} />

              {/* ⚠️ THE TRADE IS NOT OVER WHEN THE CARD IS CHARGED. The money
                  is with Stockpot at this point, not with the seller. Saying
                  so here — and linking to where it actually lands — is the
                  difference between an honest flow and one that implies the
                  two kitchens paid each other. */}
              {chargeOut?.tone === "ok" && (
                <p className="note mt-3">
                  That money is with Stockpot now, not the seller. Their share,
                  less our fee, is waiting on{" "}
                  <a href="/earnings" className="a-accent">
                    the earnings screen
                  </a>{" "}
                  to be sent to their bank.
                </p>
              )}
            </div>

            <div>
              <button
                onClick={async () => {
                  const { status, body } = await call(
                    `${listingId}/code`,
                    seller,
                  );
                  setProofSeller(
                    status === 403
                      ? {
                          tone: "ok",
                          text: `HTTP 403 — "${body.detail}". No endpoint gives the seller the code; they have to be told it in person.`,
                        }
                      : {
                          tone: "bad",
                          text: `Expected 403, got ${status}. THAT IS A BUG.`,
                        },
                  );
                }}
                className="a-quiet text-xs"
              >
                prove it: try to read the buyer&apos;s code as the seller
              </button>
              <Note out={proofSeller} />
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}

function Note({ out }: { out: Out }) {
  if (!out) return null;
  const tone = {
    ok: "note-ok",
    bad: "note-bad",
    warn: "note-warn",
  }[out.tone];
  return <p className={`note mt-2 whitespace-pre-wrap ${tone}`}>{out.text}</p>;
}
