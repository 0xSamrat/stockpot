"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import type { PayoutAccount } from "@/lib/api";

/*
  Where a kitchen's money should be sent.

  ⚠️ THE ACCOUNT NUMBER GOES TO OUR OWN SERVER AND NOWHERE ELSE. It is posted
  to the route handler at /api/payouts/account, which adds the caller's
  identity and forwards it. It is encrypted before it is stored — see
  app/settlement/payouts.py — and only the masked form is ever read back.

  ⚠️ WE DO NOT PRETEND TO VERIFY IT. There is no rail that could check an
  account number belongs to anyone, so the screen asks the owner to read the
  last four digits back instead. A green "verified" tick would be the kind of
  reassurance that ends in a misdirected transfer.
*/
export default function PayoutDestination({
  current,
}: {
  current: PayoutAccount | null;
}) {
  const router = useRouter();
  const [method, setMethod] = useState<"bank" | "upi">(
    current?.method ?? "bank",
  );
  const [name, setName] = useState(current?.account_name ?? "");
  const [account, setAccount] = useState("");
  const [ifsc, setIfsc] = useState(current?.ifsc ?? "");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ bad: boolean; text: string } | null>(null);

  async function save() {
    setBusy(true);
    setNote(null);
    try {
      const res = await fetch("/api/payouts/account", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          method,
          account_name: name.trim(),
          account: account.trim(),
          ifsc: method === "bank" ? ifsc.trim() : null,
        }),
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(
          typeof body?.detail === "string"
            ? body.detail
            : `That did not save (${res.status}).`,
        );
      }
      // Never keep it in the browser a moment longer than needed.
      setAccount("");
      setNote({
        bad: false,
        text: `Saved. We will send your money to ${body.masked}.`,
      });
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

  return (
    <div className="mt-7">
      {current?.configured && (
        <div className="note note-ok">
          Sending to <span className="tabular font-semibold">{current.masked}</span>
          {current.account_name ? ` · ${current.account_name}` : ""}. Filling
          this in again replaces it.
        </div>
      )}

      <div className="mt-5 flex gap-2" role="group" aria-label="How to pay you">
        {(["bank", "upi"] as const).map((m) => (
          <button
            key={m}
            type="button"
            onClick={() => setMethod(m)}
            aria-pressed={method === m}
            className={`btn btn-sm ${method === m ? "btn-primary" : "btn-ghost"}`}
          >
            {m === "bank" ? "Bank account" : "UPI"}
          </button>
        ))}
      </div>

      <div className="mt-5 grid gap-4">
        <div>
          <label htmlFor="holder" className="label">
            Name on the account
          </label>
          <input
            id="holder"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Cafe Alpha"
            autoComplete="off"
            className="field mt-1.5"
          />
        </div>

        {method === "bank" ? (
          <>
            <div>
              <label htmlFor="account" className="label">
                Account number
              </label>
              <input
                id="account"
                value={account}
                onChange={(e) => setAccount(e.target.value)}
                placeholder={
                  current?.configured ? "Type it again to change it" : "50100412345678"
                }
                inputMode="numeric"
                autoComplete="off"
                className="field mt-1.5 font-mono"
              />
            </div>
            <div>
              <label htmlFor="ifsc" className="label">
                IFSC code
              </label>
              <input
                id="ifsc"
                value={ifsc}
                onChange={(e) => setIfsc(e.target.value.toUpperCase())}
                placeholder="HDFC0001234"
                autoComplete="off"
                className="field mt-1.5 font-mono"
              />
              <p className="mt-1.5 text-xs text-faint">
                On your chequebook, or in your banking app under account
                details.
              </p>
            </div>
          </>
        ) : (
          <div>
            <label htmlFor="upi" className="label">
              UPI id
            </label>
            <input
              id="upi"
              value={account}
              onChange={(e) => setAccount(e.target.value)}
              placeholder="yourname@okhdfc"
              autoComplete="off"
              className="field mt-1.5 font-mono"
            />
          </div>
        )}
      </div>

      <button
        onClick={save}
        disabled={busy || !name.trim() || !account.trim()}
        className="btn btn-accent mt-6"
      >
        {busy ? "Saving…" : current?.configured ? "Replace it" : "Save"}
      </button>

      {note && (
        <p className={`note mt-4 ${note.bad ? "note-bad" : "note-ok"}`}>
          {note.text}
        </p>
      )}

      <div className="surface-sunk mt-7 p-5">
        <p className="font-medium">What happens to these details</p>
        <ul className="mt-2.5 grid gap-2 text-sm text-dim">
          <li>
            <span className="text-ink">They are scrambled before they are stored</span>{" "}
            — the same way your till&apos;s password is. Nobody reads them out
            of the database.
          </li>
          <li>
            <span className="text-ink">Screens only ever show the last four digits.</span>{" "}
            Including ours.
          </li>
          <li>
            <span className="text-ink">We have not checked this with your bank.</span>{" "}
            Nothing we have can. Read the last four digits back before your
            first payout.
          </li>
        </ul>
      </div>
    </div>
  );
}
