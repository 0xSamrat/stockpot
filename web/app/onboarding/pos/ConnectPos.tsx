"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

/*
  Step 1, the one gate. Two ways through it.

  ⚠️ THE TOKEN NEVER GOES ANYWHERE BUT OUR OWN SERVER. It is posted to the
  route handler at /api/onboarding/pos, which adds the caller's identity and
  forwards it. It is encrypted before it is stored — see app/clients/pos_store.py.
*/

export default function ConnectPos({
  connected,
}: {
  /** The provider already connected, if any. */
  connected: string | null;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState<"square" | "sample" | null>(null);
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<string | null>(null);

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
    <div className="mt-8 space-y-6">
      {result && (
        <div className="rounded border border-go/40 bg-go/10 px-5 py-4">
          <p className="font-medium text-go">Connected</p>
          <p className="mt-1 text-sm text-dim">{result}</p>
          <a
            href="/onboarding"
            className="mt-3 inline-block rounded bg-link px-4 py-2 text-sm font-medium text-bg"
          >
            Back to setup
          </a>
        </div>
      )}

      {connected && !result && (
        <div className="rounded border border-go/40 bg-go/10 px-5 py-4">
          <p className="font-medium text-go">
            Connected{connected === "square" ? " to Square" : ""}
          </p>
          <p className="mt-1 text-sm text-dim">
            {connected === "square"
              ? "Sales will appear as they are rung up. Square cannot backdate, so an account made today starts empty."
              : "Running on sample sales. Connect Square below whenever you are ready and it will use your real figures instead."}
          </p>
        </div>
      )}

      <section className="rounded border border-line bg-panel p-5">
        <h2 className="font-medium">Connect Square</h2>
        <p className="mt-1 text-sm text-dim">
          Your real sales. Paste an access token from your Square account.
        </p>
        <input
          type="password"
          value={token}
          onChange={(e) => setToken(e.target.value)}
          placeholder="Square access token"
          autoComplete="off"
          className="mt-3 w-full rounded border border-line bg-bg px-3 py-2 font-mono text-sm"
        />
        <button
          onClick={() => connect("square")}
          disabled={busy !== null || token.trim() === ""}
          className="mt-3 rounded bg-link px-4 py-2 text-sm font-medium text-bg disabled:opacity-40"
        >
          {busy === "square" ? "Connecting…" : "Connect Square"}
        </button>
      </section>

      <section className="rounded border border-line bg-panel p-5">
        <h2 className="font-medium">Or start with sample sales</h2>
        <p className="mt-1 text-sm text-dim">
          Gives your kitchen a few weeks of made-up sales so you can see how it
          all works. It is clearly marked as sample data everywhere it appears,
          and connecting Square later replaces it with your real figures.
        </p>
        <button
          onClick={() => connect("sample")}
          disabled={busy !== null}
          className="mt-3 rounded border border-line px-4 py-2 text-sm font-medium disabled:opacity-40"
        >
          {busy === "sample" ? "Setting up…" : "Use sample sales"}
        </button>
      </section>

      {error && (
        <p className="rounded border border-stop/40 bg-stop/10 px-4 py-3 text-sm text-stop">
          {error}
        </p>
      )}
    </div>
  );
}
