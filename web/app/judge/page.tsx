"use client";

import { useState } from "react";
import { money } from "@/lib/api";

/*
  Judge mode. A stranger types a shortage in plain English and six kitchens
  bid on it.

  The text is matched by KEYWORD on the server, not by a model: instant,
  offline, and impossible to prompt-inject. See app/api/judge.py.

  Posts to our own route handler, never straight to FastAPI, so the kitchen's
  API key stays on the server.
*/

/** One agent's decision. `price_minor` is null when it passed. */
type Decision = {
  restaurant_id: string;
  restaurant: string;
  act: "bid" | "abstain" | string;
  reasoning: string;
  price_minor: number | null;
};

/** The real shape of POST /judge/shortage — checked against a live response,
 *  not assumed. `bids` and `considered` are COUNTS; the list is `decisions`. */
type Result = {
  listing_id: string;
  item: string;
  qty: string;
  unit: string;
  closes_at: string;
  considered: number;
  bids: number;
  decisions: Decision[];
};

const EXAMPLES = [
  "I just ran out of paneer",
  "need 10kg tomato for tomorrow",
  "we're short on butter",
];

export default function JudgePage() {
  const [text, setText] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function ask(sentence: string) {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const res = await fetch("/api/judge", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: sentence }),
      });
      const body = await res.json();
      if (!res.ok) {
        // The API fails helpfully here — it lists items you could ask for
        // instead — so show that rather than a generic error.
        setError(
          typeof body.detail === "string"
            ? body.detail
            : JSON.stringify(body.detail),
        );
        return;
      }
      setResult(body);
    } catch {
      setError("Could not reach the market. Is the API running?");
    } finally {
      setBusy(false);
    }
  }

  const decisions = result?.decisions ?? [];
  const bids = decisions.filter((d) => d.price_minor);
  const passes = decisions.filter((d) => !d.price_minor);

  return (
    <div className="mx-auto max-w-3xl px-6 py-10">
      <h1 className="text-3xl font-bold">You are Judge&apos;s Cafe.</h1>
      <p className="mt-2 text-dim">
        Tell the market what you have run out of. Six kitchens will decide for
        themselves whether to help.
      </p>

      <form
        className="mt-6 flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (text.trim()) void ask(text.trim());
        }}
      >
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="I just ran out of paneer"
          className="min-w-64 flex-1 rounded-lg border border-line bg-panel px-4 py-3 text-lg"
        />
        <button
          type="submit"
          disabled={busy || !text.trim()}
          className="rounded-lg bg-link px-5 py-3 font-semibold text-bg disabled:opacity-40"
        >
          {busy ? "asking…" : "Ask the market"}
        </button>
      </form>

      <div className="mt-3 flex flex-wrap gap-2 text-xs">
        {EXAMPLES.map((e) => (
          <button
            key={e}
            onClick={() => {
              setText(e);
              void ask(e);
            }}
            className="rounded-full border border-line px-3 py-1 text-dim hover:border-link hover:text-link"
          >
            {e}
          </button>
        ))}
      </div>

      {error && (
        <p className="mt-6 rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm text-warn">
          {error}
        </p>
      )}

      {result && (
        <div className="mt-8">
          <p className="text-sm text-dim">
            Understood as{" "}
            <strong className="text-ink">
              {result.qty}
              {result.unit} of {result.item}
            </strong>
            {typeof result.considered === "number" &&
              ` · ${result.considered} kitchens considered it`}
          </p>

          {bids.length > 0 && (
            <section className="mt-4 overflow-hidden rounded-xl border border-line bg-panel">
              <h2 className="border-b border-line px-4 py-2 text-xs uppercase tracking-widest text-dim">
                {bids.length} offered to help
              </h2>
              {bids.map((b, i) => (
                <article
                  key={`${b.restaurant_id}-${i}`}
                  className="border-b border-line px-4 py-3 last:border-b-0"
                >
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="font-semibold">{b.restaurant}</span>
                    <span className="tabular font-bold text-go">
                      {money(b.price_minor ?? 0)}
                    </span>
                  </div>
                  <p className="mt-1 text-sm text-dim">{b.reasoning}</p>
                </article>
              ))}
            </section>
          )}

          {passes.length > 0 && (
            <section className="mt-4 overflow-hidden rounded-xl border border-line">
              <h2 className="border-b border-line px-4 py-2 text-xs uppercase tracking-widest text-dim">
                {passes.length} said no — and why
              </h2>
              {passes.map((b, i) => (
                <article
                  key={`${b.restaurant_id}-${i}`}
                  className="border-b border-line px-4 py-3 last:border-b-0"
                >
                  <span className="text-sm font-semibold text-dim">
                    {b.restaurant}
                  </span>
                  <p className="mt-1 text-sm text-dim">{b.reasoning}</p>
                </article>
              ))}
            </section>
          )}
        </div>
      )}
    </div>
  );
}
