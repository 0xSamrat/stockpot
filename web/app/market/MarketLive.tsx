"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { API_URL, money } from "@/lib/api";
import { tidyQty } from "@/lib/format";

/*
  The live market, over Server-Sent Events.

  ⚠️ THIS IS THE ONE PIECE THAT CROSS-ORIGIN ACTUALLY CHANGES.

  `EventSource` sends an Origin header and obeys CORS like any other request.
  The API must allow this origin explicitly — a wildcard is not legal next to
  `allow_credentials`, which is why app/main.py lists origins from config.

  It also reconnects on its own, which is mostly a gift and occasionally a
  trap: if the API is down, the browser retries forever in silence. So the
  connection state is on screen. A dead feed that LOOKS alive is worse than
  one that admits it.
*/

type Event = {
  id: string;
  type: string;
  at: string;
  data: Record<string, unknown>;
};

/*
  ⚠️ THESE NAMES MUST MATCH `EventType` IN app/bus/events.py, EXACTLY.

  Three of them did not. The screen listened for "charge.succeeded",
  "delivery.verified" and "delivery.inspected"; the server has never had any of
  those. A named SSE listener for a name nobody sends is silent for ever, and
  silent in the way that looks like nothing is happening rather than like a
  bug — which is how "₹0.00 settled on screen" survived so long. Anything added
  here needs its twin in the enum, and a test that walks a real delivery.
*/
const LABELS: Record<string, string> = {
  "listing.published": "auction opened",
  "bid.placed": "bid",
  "listing.closed": "auction closed",
  "delivery.enroute": "driver set off",
  "delivery.confirmed": "delivery checked",
  "settlement.charged": "card charged",
  "judge.request": "someone asked the market",
};

const TONE: Record<string, string> = {
  "listing.published": "text-warn",
  "bid.placed": "text-accent",
  "listing.closed": "text-go",
  "delivery.enroute": "text-warn",
  "delivery.confirmed": "text-accent",
  "settlement.charged": "text-go",
};

/**
 * Who each kitchen is, and how far away, keyed by id.
 *
 * ⚠️ THE FEED CANNOT CARRY THIS. Every browser watching gets the SAME event,
 * and "3.2 km away" is different for each of them — so distance is looked up
 * here, against the viewer's own kitchen, rather than baked into a broadcast.
 */
export type Neighbourhood = Record<
  string,
  { name: string; distance_m: number | null; in_range: boolean }
>;

export default function MarketLive({
  neighbourhood = {},
  settledMinor = 0,
  settledCount = 0,
}: {
  neighbourhood?: Neighbourhood;
  /** What has actually settled, from the ledger. See market/page.tsx. */
  settledMinor?: number;
  settledCount?: number;
}) {
  const router = useRouter();
  const [events, setEvents] = useState<Event[]>([]);

  /*
    The feed is opened ONCE and must stay open. Listing `router` as a
    dependency of that effect would tear the connection down and rebuild it
    whenever the router identity changed, which is the one thing a live feed
    must not do. Same ref dance as HandoverClient: the handler always reaches
    the latest router without the effect depending on it.
  */
  const routerRef = useRef(router);
  useEffect(() => {
    routerRef.current = router;
  }, [router]);
  const [live, setLive] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const seen = useRef(new Set<string>());

  useEffect(() => {
    const source = new EventSource(`${API_URL}/events`, {
      withCredentials: false,
    });

    source.onopen = () => {
      setLive(true);
      setError(null);
    };

    /*
      ⚠️ THE SERVER SENDS **NAMED** EVENTS, AND THAT IS WHY THIS SCREEN WAS
      BLANK.

      app/api/events.py writes `event: bid.placed\ndata: {...}`. An
      EventSource only calls `onmessage` for frames with NO `event:` line, so
      every single named frame was dropped on the floor: the header said
      "live", the counter said 0 events, and nothing ever appeared.

      P10-01 was verified with two `curl` streams, and curl prints whatever
      arrives regardless of its name — so the bug survived a test that looked
      like a thorough one. Found on 2 Aug by opening the page in a browser.

      Each type is subscribed to by name. The name IS the type; the payload
      does not carry one, which is the other half of why the old code fell
      back to "event".
    */
    const TYPES = [
      "listing.published",
      "bid.placed",
      "listing.closed",
      "delivery.enroute",
      "delivery.confirmed",
      "settlement.charged",
      "judge.request",
    ];

    const take = (type: string) => (raw: MessageEvent) => {
      try {
        const parsed = JSON.parse(raw.data);
        const id: string =
          parsed.id ??
          parsed.event_id ??
          `${type}-${raw.lastEventId || `${Date.now()}-${Math.random()}`}`;
        // The bus is at-least-once. Without this a redelivered event appears
        // twice on screen and the running total double-counts.
        if (seen.current.has(id)) return;
        seen.current.add(id);

        setEvents((prev) =>
          [
            {
              id,
              type,
              at: parsed.at ?? new Date().toISOString(),
              data: parsed.data ?? parsed,
            },
            ...prev,
          ].slice(0, 60),
        );

        // Money moved. Ask the server for the new total rather than trying to
        // add it up here — see the note above `charged`.
        if (type === "settlement.charged") routerRef.current.refresh();
      } catch {
        /* a malformed frame must not kill the stream */
      }
    };

    const handlers = TYPES.map((t) => [t, take(t)] as const);
    for (const [t, fn] of handlers) source.addEventListener(t, fn);

    source.onerror = () => {
      setLive(false);
      setError(
        `Lost the feed from ${API_URL}. Retrying — is the API still running?`,
      );
    };

    return () => {
      for (const [t, fn] of handlers) source.removeEventListener(t, fn);
      source.close();
    };
  }, []);

  /*
    ⚠️ THE LEDGER IS THE TOTAL. THIS SCREEN DOES NOT DO THE ARITHMETIC.

    It used to add up the charge events it happened to see, which is ₹0.00 for
    anyone who opened the page after the fact — and that is everyone, because
    the replay window fills with auction churn within minutes.

    Summing the server figure AND the live events would double-count anything
    already inside the replay, and telling them apart by timestamp means
    reading a clock during render, which React rightly forbids. So the server
    keeps the count, and a charge landing simply asks it again — see the
    router.refresh() in the feed handler below.
    */
  const charged = settledMinor;
  const chargeCount = settledCount;

  return (
    <div className="mt-6">
      <div className="mb-5 flex flex-wrap items-center gap-4">
        <span className="chip">
          <span
            className={`h-2 w-2 rounded-full ${
              live ? "bg-go shadow-[0_0_8px_var(--c-go)]" : "bg-stop"
            }`}
          />
          {live ? "live" : "not connected"}
        </span>
        <span className="tabular text-xs text-faint">{events.length} events</span>
        <div className="ml-auto text-right">
          <div className="tabular text-3xl font-bold tracking-tight text-go">
            {money(charged)}
          </div>
          <div className="eyebrow mt-0.5">
            settled · {chargeCount} deliver{chargeCount === 1 ? "y" : "ies"} paid
          </div>
        </div>
      </div>

      {error && <p className="note note-bad mb-4">{error}</p>}

      <section className="surface overflow-hidden">
        <h2 className="eyebrow border-b border-line px-5 py-3.5">
          As it happens
        </h2>
        <div className="rows max-h-[62vh] overflow-y-auto">
          {events.length === 0 && !error && (
            <p className="px-5 py-10 text-center text-sm text-dim">
              Waiting for the market. Leave it a minute — a kitchen is sitting
              on paneer that dies in two days.
            </p>
          )}
          {events.map((e) => (
            <article key={e.id} className="flash px-5 py-3.5">
              <div className="flex items-baseline justify-between gap-3">
                <span
                  className={`text-sm font-semibold ${TONE[e.type] ?? "text-ink"}`}
                >
                  {LABELS[e.type] ?? e.type}
                </span>
                <span className="tabular text-xs text-faint">
                  {new Date(e.at).toLocaleTimeString()}
                </span>
              </div>
              <Detail
                type={e.type}
                data={e.data}
                neighbourhood={neighbourhood}
              />
            </article>
          ))}
        </div>
      </section>
    </div>
  );
}

function Detail({
  type,
  data,
  neighbourhood,
}: {
  type: string;
  data: Record<string, unknown>;
  neighbourhood: Neighbourhood;
}) {
  const s = (k: string) => (data[k] == null ? null : String(data[k]));

  if (type === "bid.placed") {
    // ⚠️ IT USED TO PRINT EIGHT CHARACTERS OF A UUID. "a3f2b1c9…" told a
    // viewer nothing and looked like a bug on a screen meant for stage.
    const id = s("restaurant_id") ?? "";
    const who = neighbourhood[id];
    const km =
      who?.distance_m != null ? (who.distance_m / 1000).toFixed(1) : null;

    return (
      <p className="mt-1 flex flex-wrap items-baseline gap-x-2 text-sm text-dim">
        <span className="tabular font-semibold text-ink">
          {money(Number(data.price_minor) || 0, s("currency") ?? "INR")}
        </span>
        {/* ⚠️ "for 10.000" was what this said. The bid event carries no unit
            (see BidPlaced in app/bus/events.py) and Decimal serialises with
            its full scale, so a tidy 10kg arrived looking like a machine
            reading. Trim the zeros and fall back gracefully. */}
        <span>for {tidyQty(s("qty"))}{s("unit") ?? ""}</span>
        <span className="text-ink">{who?.name ?? "a kitchen"}</span>
        {km && (
          <span className="tabular text-xs text-faint" title="how far the food would travel">
            {km} km away
          </span>
        )}
      </p>
    );
  }
  if (type === "judge.request") {
    return (
      <p className="mt-1 text-sm text-dim">
        &ldquo;{s("text")}&rdquo; — understood as {s("qty")}
        {s("unit")} of {s("item")}
      </p>
    );
  }
  if (type === "listing.published") {
    return (
      <p className="mt-1 text-sm text-dim">
        {s("item_name") ?? s("item_sku")} · {s("qty")}
        {s("unit")} · {s("kind")}
      </p>
    );
  }
  if (type === "listing.closed") {
    const winner = neighbourhood[s("winner_restaurant_id") ?? ""];
    if (data.winner_bid_id) {
      return (
        <p className="mt-1 flex flex-wrap items-baseline gap-x-2 text-sm text-dim">
          <span>won at</span>
          <span className="tabular font-semibold text-go">
            {money(Number(data.winning_price_minor) || 0, s("currency") ?? "INR")}
          </span>
          {winner && <span className="text-ink">{winner.name}</span>}
        </p>
      );
    }
  }
  if (type === "listing.closed") {
    return (
      <p className="mt-1 text-sm text-dim">
        {data.winner_bid_id
          ? `won at ${money(Number(data.winning_price_minor) || 0)}`
          : (s("reason") ?? "no winner")}
      </p>
    );
  }
  if (type === "delivery.enroute") {
    return (
      <p className="mt-1 text-sm text-dim">
        on the way — the buyer&apos;s code works for the next two hours
      </p>
    );
  }
  if (type === "delivery.confirmed") {
    const outcome = s("outcome");
    return (
      <p className="mt-1 text-sm text-dim">
        {outcome === "rejected"
          ? "nothing usable turned up — nothing to pay"
          : `${s("accepted_qty") ?? ""} accepted${outcome === "partial" ? " (short)" : ""}`}
      </p>
    );
  }
  if (type === "settlement.charged") {
    return (
      <p className="mt-1 text-sm text-go">
        {money(Number(data.amount_minor) || 0, s("currency") ?? "INR")} — paid
        for what arrived
      </p>
    );
  }
  return null;
}
