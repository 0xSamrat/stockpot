import Link from "next/link";

import { requireKitchen } from "@/lib/session";
import SetLimit from "./SetLimit";

export const metadata = { title: "Stockpot — spending limit" };
export const dynamic = "force-dynamic";

/*
  Not a numbered step. There is ALWAYS a limit — the question is only whether
  you want a different one — so this is reached from the "already handled"
  block on the hub, not from the walk-through.
*/
export default async function SpendingLimitPage() {
  const { state } = await requireKitchen({ allowUnfinished: true });
  const step = state.steps.find((s) => s.step === 6);

  return (
    <div className="mx-auto max-w-2xl px-6 py-12">
      <Link href="/onboarding" className="text-sm text-link underline">
        ← Back to setup
      </Link>
      <h1 className="mt-4 text-3xl font-bold">Spending limit</h1>
      <p className="mt-2 text-dim">
        How much your agent may spend on one trade without checking with you.
      </p>
      <p className="mt-2 text-sm text-dim">{step?.detail}</p>

      <SetLimit currentMinor={state.auto_threshold_minor} />
    </div>
  );
}
