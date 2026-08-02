"use client";

import { useState } from "react";

import { Check } from "@/components/icons";

/*
  The sandbox test card, on screen, tappable.

  ⚠️ IT ONLY EVER RENDERS IN SANDBOX. A test card printed next to a real
  payment form is how somebody eventually types it into one. The flag comes
  from the API, which decides it from the Prava base URL and key prefix.

  ⚠️ THESE NUMBERS ARE SAFE TO SHIP. Prava's shared sandbox test cards, from
  `tests/fixtures/prava/test-cards.json` — vendor test values, not anybody's
  credential, and no money can move on them. Same reasoning as the copy at the
  top of that file.

  ⚠️ THE OTP IS THE POINT OF THIS WHOLE COMPONENT.

  Sandbox asks for "the 6-digit code sent to your phone" and NOTHING EVER
  ARRIVES — it is a fixed test value. That cost a blocked demo run on 30 Jul,
  and it is written in the fixture where nobody reading a payment screen would
  ever find it. Now it is on the screen at the moment you need it.
*/

const NUMBER = "4622943123137888";
const CVV = "408";
const EXPIRY = "12/27";
const OTP = "456789";

function Field({
  label,
  value,
  mono = true,
  wide = false,
}: {
  label: string;
  value: string;
  mono?: boolean;
  wide?: boolean;
}) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(value.replace(/\s/g, ""));
      setCopied(true);
      setTimeout(() => setCopied(false), 1400);
    } catch {
      /* clipboard refused — the number is on screen to read anyway */
    }
  }

  return (
    <button
      type="button"
      onClick={copy}
      title={`Copy ${label}`}
      className={`group text-left ${wide ? "col-span-3" : ""}`}
    >
      <span className="block text-[0.5625rem] font-semibold tracking-[0.14em] text-white/45 uppercase">
        {label}
      </span>
      <span
        className={`flex items-center gap-1.5 text-white/95 transition-opacity group-hover:opacity-80 ${
          mono ? "font-mono" : ""
        } ${wide ? "text-[1.0625rem] tracking-[0.14em]" : "text-sm tracking-wider"}`}
      >
        {value}
        {copied ? (
          <Check className="h-3.5 w-3.5 text-emerald-300" />
        ) : (
          <span className="text-[0.625rem] text-white/35 opacity-0 transition-opacity group-hover:opacity-100">
            copy
          </span>
        )}
      </span>
    </button>
  );
}

export default function TestCard({ sandbox }: { sandbox: boolean }) {
  // ⚠️ GUARDED ON `sandbox`, NOT ON `live`. `live` means "the real Prava
  // client rather than the fake" and is TRUE against sandbox.api.prava.space
  // — guarding on it hid this card on the one environment that wants it.
  // Never on a real deployment: not styled differently, absent.
  if (!sandbox) return null;

  return (
    <div className="mt-5">
      <div
        className="relative overflow-hidden rounded-2xl p-5 shadow-lg"
        style={{
          background:
            "linear-gradient(135deg, #2b2b52 0%, #3d2f6b 45%, #1f1f3d 100%)",
        }}
      >
        {/* a bit of shine, so it reads as a card rather than a box */}
        <div
          className="pointer-events-none absolute -top-16 -right-10 h-44 w-44 rounded-full opacity-25"
          style={{
            background:
              "radial-gradient(circle, rgba(255,255,255,0.55), transparent 65%)",
          }}
          aria-hidden
        />

        <div className="relative flex items-start justify-between">
          <div>
            <p className="text-[0.5625rem] font-semibold tracking-[0.14em] text-white/45 uppercase">
              Sandbox test card
            </p>
            <p className="mt-0.5 text-sm font-semibold text-white/90">
              No real money can move
            </p>
          </div>
          {/* the little gold chip */}
          <svg viewBox="0 0 34 26" className="h-6 w-8" aria-hidden>
            <rect width="34" height="26" rx="4" fill="#e6c477" />
            <path
              d="M0 9h11M0 17h11M23 9h11M23 17h11M11 3v20M23 3v20"
              stroke="#b3944e"
              strokeWidth="1.2"
            />
          </svg>
        </div>

        <div className="relative mt-5 grid grid-cols-3 gap-y-4">
          <Field label="Card number" value={NUMBER} wide />
          <Field label="CVV" value={CVV} />
          <Field label="Expiry" value={EXPIRY} />
          <Field label="OTP code" value={OTP} />
        </div>
      </div>

      {/* ⚠️ THE LINE THAT SAVES THE DEMO. */}
      <p className="mt-2.5 text-xs leading-relaxed text-faint">
        Tap any field to copy it. When the checkout asks for the{" "}
        <span className="text-dim">six-digit code sent to your phone</span>,
        nothing is ever sent in sandbox — type{" "}
        <span className="font-mono text-dim">{OTP}</span>.
      </p>
    </div>
  );
}
