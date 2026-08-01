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
}: {
  /** The provider already connected, if any. */
  connected: string | null;
  /** When the till was last read. */
  lastSyncedAt?: string | null;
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
      if (!res.ok) throw new Error(body?.detail ?? `Could not refresh (${res.status}).`);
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

      router.push("/onboarding");
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
      setBusy(null);
    }
  }

  return (
    <div className="mt-8 space-y-5">
      {result && (
        <div className="note note-ok rounded-3xl p-5">
          <p className="flex items-center gap-2 font-semibold">
            <Check className="h-4 w-4" />
            Connected
          </p>
          <p className="mt-1 text-dim">{result}</p>
          <a href="/onboarding" className="btn btn-primary btn-sm mt-3">
            Back to setup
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

      {error && <p className="note note-bad">{error}</p>}
    </div>
  );
}
