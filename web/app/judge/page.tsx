"use client";

import { useState } from "react";

import { ArrowRight, Chat, Check, Spark } from "@/components/icons";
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
    <div className="wrap wrap-narrow py-10 sm:py-14">
      <div className="text-center">
        <div className="chip mx-auto">
          <Spark className="h-3.5 w-3.5 text-accent" />
          No account needed — this is the live market
        </div>
        {/* ⚠️ WAS "You are Judge's Cafe." Nobody outside a competition knows
            what that means, and this is the screen a stranger meets first.
            The kitchen is still called Judge's Cafe underneath — judge.py
            looks it up BY NAME — but nobody has to read that to use it. */}
        <h1 className="display mt-5">
          What have you <span className="text-accent">run out of?</span>
        </h1>
        <p className="lede mx-auto mt-4 max-w-lg">
          Type it in plain English. Kitchens near you decide for themselves
          whether to help — and tell you why, either way. You are borrowing a
          demo kitchen, so this costs nothing.
        </p>
      </div>

      <form
        className="surface mt-8 flex flex-col gap-2 p-2.5 sm:flex-row"
        onSubmit={(e) => {
          e.preventDefault();
          if (text.trim()) void ask(text.trim());
        }}
      >
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="I just ran out of paneer"
          className="min-w-0 flex-1 rounded-full border-none bg-transparent px-4 py-2.5 text-base outline-none placeholder:text-faint"
        />
        <button
          type="submit"
          disabled={busy || !text.trim()}
          className="btn btn-accent"
        >
          {busy ? "Asking…" : "Ask the market"}
          {!busy && <ArrowRight className="h-4 w-4" />}
        </button>
      </form>

      <div className="mt-3 flex flex-wrap justify-center gap-2">
        {EXAMPLES.map((e) => (
          <button
            key={e}
            onClick={() => {
              setText(e);
              void ask(e);
            }}
            className="chip"
          >
            {e}
          </button>
        ))}
      </div>

      {error && <p className="note note-warn mt-6">{error}</p>}

      {result && (
        <div className="rise mt-10">
          <p className="text-center text-sm text-dim">
            Understood as{" "}
            <strong className="text-ink">
              {result.qty}
              {result.unit} of {result.item}
            </strong>
            {typeof result.considered === "number" &&
              ` · ${result.considered} kitchens considered it`}
          </p>

          {bids.length > 0 && (
            <section className="surface mt-5 overflow-hidden">
              <h2 className="flex items-center gap-2 border-b border-line px-5 py-3.5 text-sm font-semibold text-go">
                <Check className="h-4 w-4" />
                {bids.length} offered to help
              </h2>
              <div className="rows">
                {bids.map((b, i) => (
                  <article key={`${b.restaurant_id}-${i}`} className="px-5 py-4">
                    <div className="flex items-baseline justify-between gap-3">
                      <span className="font-semibold">{b.restaurant}</span>
                      <span className="tabular text-lg font-bold text-go">
                        {money(b.price_minor ?? 0)}
                      </span>
                    </div>
                    <p className="mt-1 text-sm leading-relaxed text-dim">
                      {b.reasoning}
                    </p>
                  </article>
                ))}
              </div>
            </section>
          )}

          {passes.length > 0 && (
            <section className="surface-sunk mt-4 overflow-hidden rounded-3xl">
              <h2 className="flex items-center gap-2 border-b border-line px-5 py-3.5 text-sm font-semibold text-dim">
                <Chat className="h-4 w-4" />
                {passes.length} said no — and why
              </h2>
              <div className="rows">
                {passes.map((b, i) => (
                  <article key={`${b.restaurant_id}-${i}`} className="px-5 py-4">
                    <span className="text-sm font-semibold">{b.restaurant}</span>
                    <p className="mt-1 text-sm leading-relaxed text-dim">
                      {b.reasoning}
                    </p>
                  </article>
                ))}
              </div>
            </section>
          )}
        </div>
      )}
    </div>
  );
}
