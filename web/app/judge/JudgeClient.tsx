"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { ArrowRight, Bolt, Chat, Check, Phone, Spark, Truck } from "@/components/icons";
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

/** What `GET /judge/listing/{id}` reports once the timer has run. */
type Closed = {
  status: string;
  winner: string | null;
  price_minor: number | null;
};

const EXAMPLES = [
  "I just ran out of paneer",
  "need 10kg tomato for tomorrow",
  "we're short on butter",
];

export default function JudgeClient({ signedIn }: { signedIn: boolean }) {
  const [text, setText] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  /*
    ⚠️ THE PAGE USED TO SHOW THE BIDS AND THEN JUST STOP.

    You typed what you had run out of, watched kitchens answer, and that was
    the end of it — no sign the auction was still running, when it would
    close, who won, or that a delivery was now waiting for you on another
    screen entirely. The most interesting part of the product happened after
    the part you could see.

    So the auction is followed to its end here: a live countdown while it is
    open, then the winner, then where to go next.
  */
  /* ⚠️ THE FOLLOW-ON CARDS ARE FOR THE OWNER, NOT FOR A PASSER-BY.
     Signed out you are borrowing a demo kitchen — the auction is not yours,
     /handover would bounce you to a login, and no phone of yours is linked.
     Telling a stranger to "go and take the delivery" sends them somewhere they
     cannot go, about food that is not theirs. */
  const [closed, setClosed] = useState<Closed | null>(null);
  const [secondsLeft, setSecondsLeft] = useState<number | null>(null);

  async function ask(sentence: string) {
    setBusy(true);
    setError(null);
    setResult(null);
    setClosed(null);
    setSecondsLeft(null);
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

  /*
    Count down to the close, then ask the server who won.

    The ref dance keeps the interval from being rebuilt on every tick — the
    effect depends on the LISTING, which is the only thing that should restart
    it. Polling stops the moment the auction is no longer open, so an
    abandoned tab is not sitting on the API for ever.
  */
  const closedRef = useRef(closed);
  useEffect(() => {
    closedRef.current = closed;
  }, [closed]);

  useEffect(() => {
    if (!result || !signedIn) return;
    const closesAt = new Date(result.closes_at).getTime();
    const listingId = result.listing_id;
    let stop = false;

    const tick = async () => {
      if (stop) return;
      const left = Math.max(0, Math.round((closesAt - Date.now()) / 1000));
      setSecondsLeft(left);
      if (left > 0 || closedRef.current) return;

      try {
        const res = await fetch(`/api/judge/listing/${listingId}`);
        if (!res.ok) return;
        const body = await res.json();
        if (body.status === "open") return;
        const won = (body.bids ?? []).find(
          (b: { won?: boolean }) => b.won,
        );
        setClosed({
          status: body.status,
          winner: won?.restaurant ?? null,
          price_minor: won?.price_minor ?? null,
        });
      } catch {
        /* a failed poll is not worth showing — the next tick tries again */
      }
    };

    void tick();
    const timer = setInterval(tick, 1500);
    return () => {
      stop = true;
      clearInterval(timer);
    };
  }, [result, signedIn]);

  const decisions = result?.decisions ?? [];
  const bids = decisions.filter((d) => d.price_minor);
  const passes = decisions.filter((d) => !d.price_minor);

  return (
    <div className="wrap wrap-narrow py-10 sm:py-14">
      <div className="text-center">
        <div className="chip mx-auto">
          <Spark className="h-3.5 w-3.5 text-accent" />
          {signedIn
            ? "Your kitchen, asking the live market"
            : "No account needed — this is the live market"}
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
          whether to help — and tell you why, either way.{" "}
          {signedIn
            ? "Win one and it becomes a real delivery you take."
            : "You are borrowing a demo kitchen, so this costs nothing."}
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

          {/* ⚠️ SAY WHAT IS HAPPENING AND WHERE IT IS HAPPENING.
              Bids landing on this screen look like the end of the story. They
              are the middle of it: the auction is still open, it closes on a
              timer, and afterwards there is food to hand over on a different
              page. Neither was said anywhere. */}
          {!signedIn && (
            <p className="note note-warn mt-5 text-sm leading-relaxed">
              You asked as a demo kitchen, so this trade is not yours to take —
              nothing here costs you anything.{" "}
              <Link href="/onboarding" className="a-accent">
                Set up your own kitchen
              </Link>{" "}
              and the next one will be, delivery and all.
            </p>
          )}

          {signedIn && !closed && (
            <section className="surface mt-5 border-accent/40 p-5 shadow-lg sm:p-6">
              <p className="eyebrow flex items-center gap-2 text-accent">
                <Bolt className="h-4 w-4" />
                Your auction is live
              </p>
              <h2 className="h2 mt-2">
                {secondsLeft && secondsLeft > 0
                  ? `Closing in ${secondsLeft} second${secondsLeft === 1 ? "" : "s"}`
                  : "Closing now…"}
              </h2>
              <p className="mt-2 max-w-xl leading-relaxed text-dim">
                The bids below are already in — the kitchens decided while you
                waited. The auction stays open until the timer runs out, and
                then the best price wins. It is all on the live market too,
                alongside everything else trading right now.
              </p>
              {/* ⚠️ A NEW TAB, OR THE FOLLOW-UP IS LOST.
                  Everything below is client state. Navigating away and coming
                  back gives a fresh page with no auction on it — so anyone who
                  took this link never saw who won, and never got told there
                  was a delivery waiting. The market opens alongside, and this
                  tab keeps counting down. */}
              <a
                href="/market"
                target="_blank"
                rel="noopener noreferrer"
                className="btn btn-accent mt-4"
              >
                See it on the live market
                <ArrowRight className="h-4 w-4" />
              </a>
            </section>
          )}

          {signedIn && closed && (
            <section className="surface mt-5 border-go/40 p-5 shadow-lg sm:p-6">
              <p className="eyebrow flex items-center gap-2 text-go">
                <Check className="h-4 w-4" />
                Auction finished
              </p>
              {closed.winner ? (
                <>
                  <h2 className="h2 mt-2">
                    {closed.winner} won it
                    {closed.price_minor !== null &&
                      ` for ${money(closed.price_minor)}`}
                  </h2>
                  <p className="mt-2 max-w-xl leading-relaxed text-dim">
                    Now the food has to actually change hands — and nothing is
                    charged until it does. Head to Deliveries to walk it
                    through: the code, the hand-over, and the payment.
                  </p>
                  <div className="mt-4 flex flex-wrap items-center gap-4">
                    <Link href="/handover" className="btn btn-accent">
                      <Truck className="h-4 w-4" />
                      Go to Deliveries
                    </Link>
                    <a
                      href="/market"
                      target="_blank"
                      rel="noopener noreferrer"
                      className="a-quiet text-sm"
                    >
                      Or see it on the market
                    </a>
                  </div>
                  {/* Only worth saying because it is genuinely where the next
                      thing arrives — the delivery code is texted, not shown. */}
                  <p className="mt-4 flex items-start gap-2 border-t border-line pt-4 text-sm text-faint">
                    <Phone className="mt-0.5 h-4 w-4 flex-none" />
                    Check your phone too — if you have linked a number, the
                    delivery code and the updates are sent there.
                  </p>
                </>
              ) : (
                <>
                  <h2 className="h2 mt-2">Nobody bid this time</h2>
                  <p className="mt-2 max-w-xl leading-relaxed text-dim">
                    Every kitchen that looked had a reason not to, and each one
                    is listed below. Nothing was charged and nothing is owed.
                  </p>
                </>
              )}
            </section>
          )}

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
