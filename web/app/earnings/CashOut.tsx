"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { ArrowRight } from "@/components/icons";
import { money } from "@/lib/api";

/*
  The button that asks for the money.

  ⚠️ IT PROMISES A PERSON, NOT AN INSTANT TRANSFER. Prava has no way to send
  money out, so somebody at Stockpot makes the bank transfer by hand. The
  screen says exactly that. A spinner suggesting an API was working would be
  the dishonest version of the same button.

  ⚠️ "NOTHING OWED" IS NOT AN ERROR. Pressing this twice is the most likely
  thing a nervous owner does, and the second press must explain itself rather
  than turn red.
*/
export default function CashOut({
  owedMinor,
  currency,
  canCashOut,
  hasAccount,
}: {
  owedMinor: number;
  currency: string;
  canCashOut: boolean;
  hasAccount: boolean;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ bad: boolean; text: string } | null>(null);

  async function send() {
    setBusy(true);
    setNote(null);
    try {
      const res = await fetch("/api/payouts/cash-out", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(
          typeof body?.detail === "string"
            ? body.detail
            : `That did not work (${res.status}).`,
        );
      }
      setNote({ bad: false, text: body.detail });
      router.refresh();
    } catch (err) {
      setNote({
        bad: true,
        text: err instanceof Error ? err.message : "Something went wrong.",
      });
    } finally {
      setBusy(false);
    }
  }

  // ⚠️ NOTHING OWED MEANS NO CONTROL AT ALL, not a greyed-out one.
  //
  // A disabled "Nothing to send" button sat here as the loudest thing on the
  // page while doing nothing, and its explanatory line stretched across the
  // whole header. The three figures below already say the balance is zero.
  if (owedMinor <= 0 && !note) return null;

  if (!hasAccount) {
    return (
      <a href="/onboarding/payout" className="btn btn-accent">
        Tell us where to send it
        <ArrowRight className="h-4 w-4" />
      </a>
    );
  }

  return (
    <div className="w-full sm:max-w-xs">
      {owedMinor > 0 && (
        <>
          <button
            onClick={send}
            disabled={busy || !canCashOut}
            className="btn btn-accent"
          >
            {busy ? "Asking…" : `Send me ${money(owedMinor, currency)}`}
          </button>
          <p className="mt-2 text-xs leading-relaxed text-faint">
            A person makes the transfer, usually within one working day. The
            bank reference appears here when it has gone.
          </p>
        </>
      )}
      {note && (
        <p className={`note mt-3 ${note.bad ? "note-bad" : "note-ok"}`}>
          {note.text}
        </p>
      )}
    </div>
  );
}
