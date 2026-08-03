"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { money, type Fulfilment, type Trade } from "@/lib/api";
import { tidyQty } from "@/lib/format";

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

/**
 * Server error -> something a cook can act on.
 *
 * ⚠️ THE SCREEN USED TO PRINT "a valid X-API-Key header is required" IN RED.
 * That is the plumbing talking. It is true, it is useless, and it looks like
 * the product is broken rather than the demo fixture being stale. Anything
 * that is really about wiring gets said as wiring, with the fix attached.
 */
function plain(detail: unknown): string {
  const raw = typeof detail === "string" ? detail : JSON.stringify(detail);
  if (/X-API-Key|api key/i.test(raw))
    return "This demo's keys have gone stale, so the app could not prove who is asking. Run `make seed` to reissue them.";
  if (/^only the (buyer|seller) can do this$/i.test(raw))
    return `${raw.replace(/^only/, "Only")} — that is the point of the two panels, not a fault.`;
  if (/not part of this trade/i.test(raw))
    return "That kitchen is not in this trade, so it cannot touch it.";
  return raw;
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

  const refresh = useCallback(
    async (fresh = false) => {
      if (!listingId) return;
      // Either party can read the state, so ask as whichever we know.
      // On a NEW listing there is nobody known yet, and asking as the previous
      // trade's kitchen would be asking as a stranger.
      const who = fresh ? "" : seller || buyer || "";
      const { ok, body } = await call(listingId, who);
      if (ok) {
        setState(body);
        setSeller(body.seller.name);
        setBuyer(body.buyer.name);
        // ⚠️ CARRYING THE QUANTITY ACROSS TRADES LETS THE BUYER SIGN FOR THE
        // WRONG AMOUNT. Switching from a 10kg trade to a 9.8kg one left "10.000"
        // sitting in the box, one press away from claiming more arrived than
        // was ever sold. A new listing always starts from its own quantity;
        // within one listing, whatever they have typed is left alone.
        if (fresh || !qty) setQty(body.qty);
      }
    },
    [listingId, seller, buyer, qty],
  );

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
    void refreshRef.current(true);
  }, [listingId]);

  /**
   * A different trade is a different delivery, so nothing carries over: not the
   * old code, not the old quantity, not the notes saying what happened last
   * time. Done here rather than in an effect because picking from the dropdown
   * is the only way the trade ever changes, and React would rather reset on the
   * event than re-render twice chasing it.
   */
  const pickTrade = (id: string) => {
    setListingId(id);
    setCode(null);
    setTyped("");
    setOutcome("accepted");
    setQty("");
    setCodeOut(null);
    setEnrouteOut(null);
    setVerifyOut(null);
    setInspectOut(null);
    setChargeOut(null);
    setProofBuyer(null);
    setProofSeller(null);
  };

  /* ⚠️ AN HONEST EMPTY STATE, NOT A BORROWED FULL ONE.
     This screen briefly showed the sample kitchens' deliveries when you had
     none of your own. It read as yours however it was labelled, and the money
     went to them. Nothing here belongs to anybody else now — so when there is
     nothing, it says so, and says how to get one. */
  if (!trades.length) {
    return (
      <section className="surface mt-6 p-6 sm:p-9">
        <h2 className="h2">No deliveries yet</h2>
        <p className="mt-2 max-w-xl leading-relaxed text-dim">
          A delivery appears here the moment you win an auction — either your
          agent buying something you are short of, or another kitchen buying
          what you can spare. Only your own trades are ever shown on this page.
        </p>
        <p className="mt-4 text-sm font-semibold">Two ways to get one:</p>
        <ul className="mt-2 space-y-2 text-sm text-dim">
          <li>
            <span className="font-medium text-ink">Ask for something.</span>{" "}
            Type what you have run out of and the other kitchens bid to supply
            it. You end up the buyer.
          </li>
          <li>
            <span className="font-medium text-ink">Leave it running.</span> Your
            agent lists food you will not get through, and somebody buys it. You
            end up the seller — and that is the one that pays you.
          </li>
        </ul>
        <div className="mt-6 flex flex-wrap items-center gap-4">
          <a href="/judge" className="btn btn-accent">
            Ask the market
          </a>
          <a href="/market" className="a-quiet text-sm">
            Watch the market instead
          </a>
        </div>
      </section>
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

  /*
    ⚠️ THE SCREEN USED TO SHOW SIX CONTROLS AND NEVER SAY WHICH ONE WAS YOURS.

    A handover is two people taking turns, and this page drives both from one
    browser so a demo needs only one screen. That is convenient and completely
    baffling on arrival: half the buttons are greyed with no reason given, the
    steps are named in shorthand nobody has been taught, and nothing anywhere
    says what to do next.

    So one thing is computed here and shown at the top: whose turn it is, what
    they press, and why. Everything below it is context.
  */
  const NEXT: {
    who: "buyer" | "seller" | null;
    title: string;
    detail: string;
    /** Only where the two-people instruction breaks down for one person. */
    solo?: string;
  }[] = [
    {
      who: "buyer",
      title: "Show the delivery code",
      detail:
        "You are the buyer. Reveal your six-character code — you will read it aloud to the driver when they arrive. Nobody else can see it.",
    },
    {
      who: "seller",
      title: "Set off with the food",
      detail:
        "You are the seller. Press \u201cOn my way\u201d when you leave. That opens a two-hour window; the code stops working after it.",
    },
    {
      who: "seller",
      title: "Type the code the buyer reads out",
      detail:
        "You have arrived. Ask the buyer for their code and type it in. Saying it out loud in person is what proves the delivery really happened. Three wrong tries and it locks.",
      // ⚠️ "ASK THE BUYER" IS ADVICE YOU CANNOT TAKE WHEN YOU ARE BOTH.
      // Driving the demo single-handed, the code is not something you can be
      // told — it is behind a button on the panel opposite, and nothing said
      // so. This is the one instruction that has to differ for one person at
      // one screen, so it is the one that gets a second line.
      solo: "Doing this on your own? Press \u201cShow it again\u201d on the buyer\u2019s side to read the code, then type it here.",
    },
    {
      who: "buyer",
      title: "Say what actually turned up",
      detail:
        "The food is in front of you. All of it, some of it, or nothing usable — you are only charged for what you accept.",
    },
    {
      who: "seller",
      title: "Take the payment",
      detail:
        "The buyer has accepted. Charge their card for what they actually took. Press it twice if you like — the second press moves no money.",
    },
    {
      who: null,
      title: "Done — the money has moved",
      detail:
        "Food changed hands and the card was charged for exactly what arrived. Nothing further to do.",
    },
  ];
  const next = NEXT[nowIdx === -1 ? 5 : Math.max(0, nowIdx - 1)];
  const turn = next.who;

  /** Why a button is greyed out, in words rather than silence. */
  const blocked = (ready: boolean, reason: string) =>
    ready ? null : (
      <p className="mt-2 text-xs text-faint">{reason}</p>
    );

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
            onChange={(e) => pickTrade(e.target.value)}
            className="field field-sm w-full min-w-0 sm:w-auto sm:min-w-72 sm:flex-none"
          >
            {/* ⚠️ "9.800kg · ₹2,673.44 · SHORTAGE" DESCRIBES A SHAPE, NOT A
                DELIVERY. Two trades of similar size were indistinguishable, and
                the one word anybody recognises their own trade by — what the
                food is — was not on the line at all. Food first, then who it is
                with, then the money. */}
            {trades.map((t) => (
              <option key={t.listing_id} value={t.listing_id}>
                {[
                  t.item ?? "Ingredient",
                  `${tidyQty(t.qty)}${t.unit}`,
                  t.other_party
                    ? `${t.your_role === "buyer" ? "from" : "to"} ${t.other_party}`
                    : null,
                  money(t.price_minor),
                  t.at
                    ? new Date(t.at).toLocaleString(undefined, {
                        day: "numeric",
                        month: "short",
                        hour: "2-digit",
                        minute: "2-digit",
                      })
                    : null,
                  t.settled ? "paid" : null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </option>
            ))}
          </select>
          <button onClick={() => void refresh()} className="btn btn-quiet btn-sm">
            refresh
          </button>
        </div>

        {/* The picked option is only readable while the dropdown is open, so
            the trade names itself here too: what, with whom, which way round. */}
        {state && (
          <p className="mt-3 text-sm text-dim">
            <span className="font-semibold text-ink">
              {tidyQty(state.qty)}
              {state.unit} of {state.item ?? "an ingredient"}
            </span>{" "}
            — {state.seller.name} delivering to {state.buyer.name}
            {state.winning_price_minor !== null &&
              `, for ${money(state.winning_price_minor)}`}
            .
          </p>
        )}

        <div className="mt-4 flex flex-wrap gap-x-5 gap-y-2 border-t border-line pt-4">
          {["won", "code issued", "en route", "code checked", "inspected", "paid"].map(
            (label, i) => step(flags[i], i === nowIdx, i + 1, label),
          )}
        </div>
      </div>

      {/* ⚠️ THE ONE THING A NEWCOMER NEEDS. Which of the six controls is
          theirs, and why. Without it this screen is a wall of half-disabled
          buttons in vocabulary nobody has been taught. */}
      <section
        className={`mt-5 rounded-3xl p-5 sm:p-6 ${
          turn ? "surface border-accent/40 shadow-lg" : "note note-ok"
        }`}
      >
        <p className="eyebrow">
          {turn ? `Now — over to the ${turn}` : "Finished"}
        </p>
        <h2 className="h2 mt-1.5">{next.title}</h2>
        <p className="mt-2 max-w-2xl text-sm leading-relaxed text-dim">
          {next.detail}
        </p>
        {next.solo && (
          <p className="note note-warn mt-3 max-w-2xl text-sm">{next.solo}</p>
        )}
        {turn && (
          <p className="mt-3 text-xs text-faint">
            In real life these are two different people in two different
            kitchens. Both are on this screen so you can drive the whole thing
            yourself — every request still proves who is asking.
          </p>
        )}
      </section>

      <div className="mt-5 grid gap-5 md:grid-cols-2">
        {/* ---------------- BUYER ---------------- */}
        <section
          className={`surface overflow-hidden transition-opacity md:order-none ${
            turn === "seller" ? "order-2 opacity-60" : "order-1"
          }`}
        >
          <h2 className="flex items-center justify-between border-b border-line px-5 py-3.5">
            <span className="eyebrow">
              Buyer{turn === "buyer" && " · your turn"}
            </span>
            <span className="font-semibold">{buyer || "—"}</span>
          </h2>
          <div className="space-y-6 p-5">
            <div>
              <button
                onClick={async () => {
                  const { ok, body } = await call(`${listingId}/code`, buyer);
                  if (!ok)
                    return setCodeOut({ tone: "bad", text: plain(body.detail) });
                  setCode(body.code);
                  setCodeOut({
                    tone: "ok",
                    text: "Now read it out to the driver.",
                  });
                  void refresh();
                }}
                className={`btn ${
                  state?.code_issued ? "btn-quiet" : "btn-accent"
                }`}
              >
                {state?.code_issued ? "Show it again" : "Show my delivery code"}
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
                        : { tone: "bad", text: plain(body.detail) },
                    );
                    void refresh();
                  }}
                  className="btn btn-accent btn-sm"
                >
                  Confirm
                </button>
              </div>
              {blocked(
                !!state?.code_accepted && !state?.outcome,
                !state?.code_accepted
                  ? "Waiting — the driver has to type your code in first. That is what proves the food actually arrived."
                  : "Already recorded. You cannot inspect the same delivery twice.",
              )}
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
                          text: `Refused. The buyer already knows their own code, so letting them type it in would prove nothing — only the seller, standing there, can. The server said "${body.detail}" and sent back a 403.`,
                        }
                      : {
                          text: state?.demo_mode
                            ? `Allowed, because this demo lets one person play both kitchens — so the buyer can act as the seller on their OWN trade. Switch demo mode off and this comes back 403. What never relaxes: a kitchen that is not in this trade still cannot touch it.`
                            : `That should have been refused and was not — it came back ${status}. THAT IS A BUG.`,
                          tone: state?.demo_mode ? "warn" : "bad",
                        },
                  );
                }}
                className="a-quiet text-xs"
              >
                Prove it → try to check the code as the buyer
              </button>
              <Note out={proofBuyer} />
            </div>
          </div>
        </section>

        {/* ---------------- SELLER ---------------- */}
        <section
          className={`surface overflow-hidden transition-opacity md:order-none ${
            turn === "buyer" ? "order-2 opacity-60" : "order-1"
          }`}
        >
          <h2 className="flex items-center justify-between border-b border-line px-5 py-3.5">
            <span className="eyebrow">
              Seller{turn === "seller" && " · your turn"}
            </span>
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
                      : { tone: "bad", text: plain(body.detail) },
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
              {blocked(
                !state?.enroute,
                "Already on the way — the window is open.",
              )}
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
                        text: plain(body.detail),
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
              {blocked(
                !!state?.enroute && !state?.code_accepted,
                !state?.enroute
                  ? "Waiting — press \u201cOn my way\u201d first. The code only works once you have set off."
                  : "Already checked. The code is single use.",
              )}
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
                        plain(body.detail),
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
                Press it twice — the second press charges nothing and says so.
              </p>
              {blocked(
                !!state?.outcome && state?.outcome !== "rejected",
                state?.outcome === "rejected"
                  ? "Nothing to charge. The buyer rejected the delivery, so no money moves at all."
                  : "Waiting — the buyer has to say what turned up first. You are only paid for what they accept.",
              )}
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
                          text: `Refused. There is no way for the seller to look the code up — they have to be told it out loud, in person. The server said "${body.detail}" and sent back a 403.`,
                        }
                      : {
                          text: state?.demo_mode
                            ? `Allowed, because this demo lets one person play both kitchens. Switch demo mode off and this comes back 403 — and a kitchen that is not in this trade is refused either way.`
                            : `That should have been refused and was not — it came back ${status}. THAT IS A BUG.`,
                          tone: state?.demo_mode ? "warn" : "bad",
                        },
                  );
                }}
                className="a-quiet text-xs"
              >
                Prove it → try to read the buyer&apos;s code as the seller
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
