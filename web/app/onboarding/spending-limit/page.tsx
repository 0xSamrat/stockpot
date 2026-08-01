import Link from "next/link";

import { ArrowLeft } from "@/components/icons";
import { requireKitchen } from "@/lib/session";
import SetLimit from "./SetLimit";

export const metadata = { title: "Spending limit" };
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
    <div className="wrap wrap-narrow py-8 sm:py-12">
      <Link href="/onboarding" className="a-quiet inline-flex items-center gap-1.5 text-sm">
        <ArrowLeft className="h-3.5 w-3.5" />
        Back to setup
      </Link>

      <div className="surface mt-4 p-6 sm:p-9">
        <h1 className="h1">Spending limit</h1>
        <p className="lede mt-2">
          How much your agent may spend on one trade without checking with you.
        </p>
        <p className="mt-3 text-sm leading-relaxed text-faint">{step?.detail}</p>

        <SetLimit currentMinor={state.auto_threshold_minor} />
      </div>
    </div>
  );
}
