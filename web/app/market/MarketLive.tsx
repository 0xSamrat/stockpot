"use client";

import { useEffect, useRef, useState } from "react";
import { API_URL, money } from "@/lib/api";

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

const LABELS: Record<string, string> = {
  "listing.published": "auction opened",
  "bid.placed": "bid",
  "listing.closed": "auction closed",
  "delivery.enroute": "driver set off",
  "delivery.verified": "code accepted",
  "delivery.inspected": "inspected",
  "charge.succeeded": "card charged",
};

const TONE: Record<string, string> = {
  "listing.published": "text-warn",
  "bid.placed": "text-link",
  "listing.closed": "text-go",
  "charge.succeeded": "text-go",
};

export default function MarketLive() {
  const [events, setEvents] = useState<Event[]>([]);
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

    source.onmessage = (raw) => {
      try {
        const parsed = JSON.parse(raw.data);
        const id: string =
          parsed.id ?? parsed.event_id ?? `${Date.now()}-${Math.random()}`;
        // The bus is at-least-once. Without this a redelivered event appears
        // twice on screen and the running total double-counts.
        if (seen.current.has(id)) return;
        seen.current.add(id);

        setEvents((prev) =>
          [
            {
              id,
              type: parsed.type ?? parsed.event_type ?? "event",
              at: parsed.at ?? new Date().toISOString(),
              data: parsed.data ?? parsed,
            },
            ...prev,
          ].slice(0, 60),
        );
      } catch {
        /* a malformed frame must not kill the stream */
      }
    };

    source.onerror = () => {
      setLive(false);
      setError(
        `Lost the feed from ${API_URL}. Retrying — is the API still running?`,
      );
    };

    return () => source.close();
  }, []);

  const charged = events
    .filter((e) => e.type === "charge.succeeded")
    .reduce((sum, e) => sum + (Number(e.data.amount_minor) || 0), 0);

  return (
    <div className="px-6 py-5">
      <div className="mb-5 flex flex-wrap items-center gap-4">
        <span className="flex items-center gap-2 text-sm">
          <span
            className={`h-2.5 w-2.5 rounded-full ${
              live ? "bg-go shadow-[0_0_10px_var(--color-go)]" : "bg-stop"
            }`}
          />
          {live ? "live" : "not connected"}
        </span>
        <span className="text-xs text-dim">{events.length} events</span>
        <div className="ml-auto text-right">
          <div className="tabular text-3xl font-bold text-go">
            {money(charged)}
          </div>
          <div className="text-[11px] uppercase tracking-wider text-dim">
            settled on screen
          </div>
        </div>
      </div>

      {error && (
        <p className="mb-4 rounded-lg border border-stop/40 bg-stop/10 px-4 py-3 text-sm text-stop">
          {error}
        </p>
      )}

      <section className="overflow-hidden rounded-xl border border-line bg-panel">
        <h2 className="border-b border-line px-4 py-3 text-xs uppercase tracking-widest text-dim">
          As it happens
        </h2>
        <div className="max-h-[62vh] overflow-y-auto">
          {events.length === 0 && !error && (
            <p className="px-4 py-8 text-center text-sm text-dim">
              Waiting for the market. Leave it a minute — a kitchen is sitting
              on paneer that dies in two days.
            </p>
          )}
          {events.map((e) => (
            <article
              key={e.id}
              className="flash border-b border-line px-4 py-3 last:border-b-0"
            >
              <div className="flex items-baseline justify-between gap-3">
                <span
                  className={`text-sm font-semibold ${TONE[e.type] ?? "text-ink"}`}
                >
                  {LABELS[e.type] ?? e.type}
                </span>
                <span className="tabular text-xs text-dim">
                  {new Date(e.at).toLocaleTimeString()}
                </span>
              </div>
              <Detail type={e.type} data={e.data} />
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
}: {
  type: string;
  data: Record<string, unknown>;
}) {
  const s = (k: string) => (data[k] == null ? null : String(data[k]));

  if (type === "bid.placed") {
    return (
      <p className="mt-1 text-sm text-dim">
        <span className="tabular font-semibold text-ink">
          {money(Number(data.price_minor) || 0, s("currency") ?? "INR")}
        </span>{" "}
        for {s("qty")} — {s("restaurant_id")?.slice(0, 8)}…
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
    return (
      <p className="mt-1 text-sm text-dim">
        {data.winner_bid_id
          ? `won at ${money(Number(data.winning_price_minor) || 0)}`
          : (s("reason") ?? "no winner")}
      </p>
    );
  }
  if (type === "charge.succeeded") {
    return (
      <p className="mt-1 text-sm text-go">
        {money(Number(data.amount_minor) || 0, s("currency") ?? "INR")} — paid
        for what arrived
      </p>
    );
  }
  return null;
}
