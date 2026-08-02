"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { money, type PayoutDue } from "@/lib/api";

/*
  The worklist for whoever actually moves the money.

  ⚠️ THIS SCREEN IS THE HONEST HALF OF THE MANUAL RAIL. The seller's page says
  "a person sends this". This is that person. Marking one paid without having
  made the transfer would put a bank reference on screen that matches nothing —
  which is why the reference is required rather than optional.

  ⚠️ IT NEVER SHOWS A FULL ACCOUNT NUMBER. The operator gets the masked digits,
  the holder's name and the IFSC, and looks the rest up in the banking portal
  where the transfer is actually made. A list of account numbers on a web page
  is a list of account numbers on a web page.
*/
export default function OperatorConsole({ due }: { due: PayoutDue[] }) {
  const router = useRouter();
  const [openId, setOpenId] = useState<string | null>(null);
  const [reference, setReference] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ bad: boolean; text: string } | null>(null);

  async function act(payoutId: string, action: "mark-paid" | "mark-failed") {
    setBusy(true);
    setNote(null);
    try {
      const res = await fetch(`/api/admin/payouts/${payoutId}/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(
          action === "mark-paid"
            ? { reference: reference.trim() }
            : { reason: reason.trim() || "no reason given" },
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
      setNote({
        bad: false,
        text:
          action === "mark-paid"
            ? `Recorded as sent, reference ${body.reference}.`
            : "Recorded as failed. The money went back into their balance.",
      });
      setOpenId(null);
      setReference("");
      setReason("");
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

  if (due.length === 0) {
    return (
      <div className="surface mt-6 px-6 py-12 text-center">
        <p className="font-medium">Nobody is waiting.</p>
        <p className="mt-1.5 text-sm text-dim">
          Payouts appear here the moment a kitchen asks for its money.
        </p>
      </div>
    );
  }

  return (
    <>
      {note && (
        <p className={`note mt-5 ${note.bad ? "note-bad" : "note-ok"}`}>
          {note.text}
        </p>
      )}

      <ul className="mt-5 grid gap-3">
        {due.map((d) => (
          <li key={d.payout_id} className="surface p-5">
            <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
              <div>
                <p className="font-semibold">{d.restaurant}</p>
                <p className="mt-0.5 text-sm text-dim">
                  {d.destination_method === "upi" ? "UPI" : "Bank"} ·{" "}
                  <span className="tabular">{d.destination_masked}</span>
                  {d.destination_name ? ` · ${d.destination_name}` : ""}
                </p>
                <p className="mt-0.5 text-xs text-faint">
                  Asked for {new Date(d.raised_at).toLocaleString()}
                </p>
              </div>
              <p className="tabular text-2xl font-bold">
                {money(d.amount_minor, d.currency)}
              </p>
            </div>

            {openId === d.payout_id ? (
              <div className="mt-4 border-t border-line pt-4">
                <label htmlFor={`ref-${d.payout_id}`} className="label">
                  Bank reference from the transfer you just made
                </label>
                <div className="mt-1.5 flex flex-wrap gap-2">
                  <input
                    id={`ref-${d.payout_id}`}
                    value={reference}
                    onChange={(e) => setReference(e.target.value)}
                    placeholder="SBIN0428817"
                    autoComplete="off"
                    className="field field-sm min-w-56 flex-1 font-mono"
                  />
                  <button
                    onClick={() => act(d.payout_id, "mark-paid")}
                    disabled={busy || !reference.trim()}
                    className="btn btn-go btn-sm"
                  >
                    {busy ? "Saving…" : "It has been sent"}
                  </button>
                  <button
                    onClick={() => setOpenId(null)}
                    className="btn btn-quiet btn-sm"
                  >
                    Cancel
                  </button>
                </div>
                <p className="mt-2 text-xs text-faint">
                  The seller sees this reference, so it has to match their
                  statement. Only fill it in after the transfer has actually
                  gone.
                </p>

                <div className="mt-4 flex flex-wrap gap-2 border-t border-line pt-4">
                  <input
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    placeholder="…or why it could not be sent"
                    className="field field-sm min-w-56 flex-1"
                  />
                  <button
                    onClick={() => act(d.payout_id, "mark-failed")}
                    disabled={busy}
                    className="btn btn-ghost btn-sm"
                  >
                    It failed
                  </button>
                </div>
                <p className="mt-2 text-xs text-faint">
                  Marking it failed puts the money straight back into their
                  balance. Nothing is lost.
                </p>
              </div>
            ) : (
              <button
                onClick={() => {
                  setOpenId(d.payout_id);
                  setReference("");
                  setReason("");
                  setNote(null);
                }}
                className="btn btn-primary btn-sm mt-4"
              >
                Record the transfer
              </button>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}
