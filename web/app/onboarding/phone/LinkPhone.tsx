"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Check, Phone } from "@/components/icons";

type Code = {
  code: string;
  expires_in_seconds: number;
  sms_link: string;
  instructions: string;
};

/*
  Step 7. Binding a phone to this kitchen.

  ⚠️ THE PERSON SENDS THE MESSAGE, NOT US. Sending them a code proves nothing
  about who holds the phone; their message arriving proves it. It also means
  we never take a phone number on a form and hope it was typed correctly.

  The code is single-use and short-lived — see app/onboarding/linking.py.
*/
export default function LinkPhone({ linked }: { linked: string | null }) {
  const router = useRouter();
  const [code, setCode] = useState<Code | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [waiting, setWaiting] = useState(false);

  // Once a code is out, watch for the text landing so the page moves on by
  // itself. Nobody should have to guess whether it worked and hit refresh.
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(() => router.refresh(), 3000);
    return () => clearInterval(timer);
  }, [waiting, router]);

  // The text landed and the server now knows the phone. Stop polling.
  // Adjusted during render, not in an effect: it converges immediately and
  // spares the extra render-with-stale-state an effect would produce.
  if (linked && waiting) setWaiting(false);

  async function getCode() {
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/onboarding/link-code", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(
          typeof body?.detail === "string"
            ? body.detail
            : `Could not get a code (${res.status}).`,
        );
      }
      setCode(await res.json());
      setWaiting(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  if (linked) {
    return (
      <div className="note note-ok mt-8 rounded-3xl p-5">
        <p className="flex items-center gap-2 font-semibold">
          <Check className="h-4 w-4" />
          Phone linked
        </p>
        <p className="mt-1 font-mono text-sm">{linked}</p>
        <p className="mt-2 text-dim">
          You will get a message here when a trade is too big to go through on
          its own. Reply with a thumbs up to approve it.
        </p>
      </div>
    );
  }

  return (
    <div className="mt-8">
      {!code ? (
        <button onClick={getCode} disabled={busy} className="btn btn-accent">
          <Phone className="h-4 w-4" />
          {busy ? "Getting a code…" : "Get my code"}
        </button>
      ) : (
        <div className="surface-sunk rounded-3xl p-6">
          <p className="text-sm text-dim">
            Text this, from the phone you want alerts on:
          </p>
          <p className="tabular mt-3 font-mono text-3xl font-bold tracking-[0.25em]">
            {code.code}
          </p>
          <p className="mt-3 text-sm text-dim">{code.instructions}</p>

          <a href={code.sms_link} className="btn btn-accent btn-sm mt-4">
            Open Messages
          </a>

          {waiting && (
            <p className="mt-4 flex items-center gap-2 text-sm text-dim">
              <span className="inline-block h-2 w-2 animate-pulse rounded-full bg-warn" />
              Waiting for your message…
            </p>
          )}
        </div>
      )}

      {error && <p className="note note-bad mt-4">{error}</p>}
    </div>
  );
}
