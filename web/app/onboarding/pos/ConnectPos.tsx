"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Check, Store } from "@/components/icons";

/*
  Step 1, the one gate. Two ways through it.

  ⚠️ THE TOKEN NEVER GOES ANYWHERE BUT OUR OWN SERVER. It is posted to the
  route handler at /api/onboarding/pos, which adds the caller's identity and
  forwards it. It is encrypted before it is stored — see app/clients/pos_store.py.
*/

function agoText(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 1) return "just now";
  if (mins === 1) return "1 minute ago";
  if (mins < 60) return `${mins} minutes ago`;
  const hrs = Math.round(mins / 60);
  return hrs === 1 ? "1 hour ago" : `${hrs} hours ago`;
}

export default function ConnectPos({
  connected,
  lastSyncedAt,
  nextHref,
  demoToken,
}: {
  /** The provider already connected, if any. */
  connected: string | null;
  /** When the till was last read. */
  lastSyncedAt?: string | null;
  /**
   * Where finishing this step leads. Computed on the server, which is the only
   * place that knows what is still outstanding — and passed in so that
   * succeeding here carries you onward instead of dropping you back on the hub
   * to work out your own next move.
   */
  nextHref: string;
  /**
   * A shared Square SANDBOX token, offered so somebody with no Square account
   * can still get through setup — a judge, mostly.
   *
   * ⚠️ IT COMES FROM THE ENVIRONMENT, NEVER FROM THE REPO. Unlike the Prava
   * test card next door, this is not a published vendor value — it is a real
   * OAuth token for a real sandbox account, and this repository is public.
   * `SQUARE_DEMO_TOKEN` keeps it out of git history and lets it be rotated
   * without a commit. Unset, this whole block does not render.
   *
   * ⚠️ IT IS SHARED, so everyone who uses it writes into the SAME Square
   * account. Sample sales gives each person their own clean data, which is why
   * that is still offered first for anyone who just wants to look around.
   */
  demoToken?: string;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState<"square" | "sample" | null>(null);
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<string | null>(null);
  const [refreshed, setRefreshed] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  /*
    Your idea, kept where it belongs. The 30-minute worker keeps things
    current on its own; this is the button for someone who does not want to
    wait. It is deliberately NOT on page load — a sync is a round trip to
    Square, and no screen should sit waiting on a third party to render.
  */
  async function refresh() {
    setRefreshing(true);
    setError(null);
    try {
      const res = await fetch("/api/onboarding/sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      const body = await res.json().catch(() => null);
      if (!res.ok)
        throw new Error(body?.detail ?? `Could not refresh (${res.status}).`);
      setRefreshed(body?.detail ?? "Up to date.");
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setRefreshing(false);
    }
  }

  async function connect(provider: "square" | "sample") {
    setBusy(provider);
    setError(null);
    try {
      const res = await fetch("/api/onboarding/pos", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(
          provider === "square"
            ? { provider, access_token: token.trim() }
            : { provider },
        ),
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(
          typeof body?.detail === "string"
            ? body.detail
            : `That did not work (${res.status}).`,
        );
      }

      // ⚠️ SAY WHAT ARRIVED. Connecting a real till used to end on a silent
      // tick, so you could not tell whether anything had come across — and
      // for a brand new Square account the honest answer is "your menu, but
      // no sales yet", which is worth reading rather than guessing at.
      if (provider === "square") {
        setResult(body?.detail ?? "Connected.");
        setBusy(null);
        return;
      }

      router.push(nextHref);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
      setBusy(null);
    }
  }

  /* The two ways in. Written once; where they appear depends on whether the
     step is already finished. */
  const ways = (
    <>
      <section className="surface-sunk rounded-3xl p-5 sm:p-6">
        <h2 className="flex items-center gap-2 font-semibold">
          <Store className="h-4 w-4 text-accent" />
          Connect Square
        </h2>
        <p className="mt-1 text-sm text-dim">
          Your real sales. Paste an access token from your Square account.
        </p>
        <input
          type="password"
          value={token}
          onChange={(e) => setToken(e.target.value)}
          placeholder="Square access token"
          autoComplete="off"
          className="field mt-3 font-mono text-sm"
        />
        {demoToken && !token && (
          <div className="note note-warn mt-3 rounded-2xl p-4">
            <p className="text-sm font-semibold">
              No Square account? Use our sandbox one.
            </p>
            <p className="mt-1 text-xs leading-relaxed text-dim">
              A shared test account with real Square data in it. Nothing here is
              real money. Everyone using it shares the same sales — for your own
              clean data, use sample sales below instead.
            </p>
            <button
              onClick={() => setToken(demoToken)}
              className="btn btn-quiet btn-sm mt-3 max-w-full"
            >
              <span className="truncate font-mono text-xs">
                {demoToken.slice(0, 12)}…{demoToken.slice(-4)}
              </span>
            </button>
            <p className="mt-2 text-xs text-faint">
              Tap to fill it in, then press Connect Square.
            </p>
          </div>
        )}
        <button
          onClick={() => connect("square")}
          disabled={busy !== null || token.trim() === ""}
          className="btn btn-accent btn-sm mt-3"
        >
          {busy === "square" ? "Connecting…" : "Connect Square"}
        </button>
      </section>

      <section className="surface-sunk rounded-3xl p-5 sm:p-6">
        <h2 className="font-semibold">Or start with sample sales</h2>
        <p className="mt-1 text-sm text-dim">
          Gives your kitchen a few weeks of made-up sales so you can see how it
          all works. It is clearly marked as sample data everywhere it appears,
          and connecting Square later replaces it with your real figures.
        </p>
        <button
          onClick={() => connect("sample")}
          disabled={busy !== null}
          className="btn btn-ghost btn-sm mt-3"
        >
          {busy === "sample" ? "Setting up…" : "Use sample sales"}
        </button>
      </section>
    </>
  );

  return (
    <div className="mt-8 space-y-5">
      {result && (
        <div className="note note-ok rounded-3xl p-5">
          <p className="flex items-center gap-2 font-semibold">
            <Check className="h-4 w-4" />
            Connected
          </p>
          <p className="mt-1 text-dim">{result}</p>
          <a href={nextHref} className="btn btn-accent btn-sm mt-3">
            Next step
          </a>
        </div>
      )}

      {connected && !result && (
        <div className="note note-ok rounded-3xl p-5">
          <p className="flex items-center gap-2 font-semibold">
            <Check className="h-4 w-4" />
            Connected{connected === "square" ? " to Square" : ""}
          </p>
          <p className="mt-1 text-dim">
            {connected === "square"
              ? "Sales will appear as they are rung up. Square cannot backdate, so an account made today starts empty."
              : "Running on sample sales. Connect Square below whenever you are ready and it will use your real figures instead."}
          </p>

          {connected === "square" && (
            <div className="mt-3 flex flex-wrap items-center gap-3 border-t border-line pt-3">
              <span className="text-sm text-dim">
                {agoText(lastSyncedAt)
                  ? `Last updated ${agoText(lastSyncedAt)}`
                  : "Not read yet"}
                {" · checks itself every 30 minutes"}
              </span>
              <button
                onClick={refresh}
                disabled={refreshing}
                className="btn btn-quiet btn-sm"
              >
                {refreshing ? "Refreshing…" : "Refresh now"}
              </button>
            </div>
          )}

          {refreshed && <p className="mt-2 text-sm text-go">{refreshed}</p>}
        </div>
      )}

      {/* ⚠️ ONCE YOU ARE CONNECTED THESE GO AWAY.
          They used to sit open underneath the green "Connected" banner, so a
          finished step still showed two forms asking to be filled in and a
          second option asking to be chosen. Folded up, they are one click from
          anyone who genuinely wants to switch — which is rare — and invisible
          to everyone else, which is the common case. */}
      {connected && !result ? (
        <details className="group">
          <summary className="a-quiet cursor-pointer list-none text-sm">
            <span className="inline-block transition-transform group-open:rotate-90">
              ▸
            </span>{" "}
            Change how sales come in
          </summary>
          <div className="mt-3 space-y-5">{ways}</div>
        </details>
      ) : (
        !result && <div className="space-y-5">{ways}</div>
      )}

      {error && <p className="note note-bad">{error}</p>}
    </div>
  );
}
