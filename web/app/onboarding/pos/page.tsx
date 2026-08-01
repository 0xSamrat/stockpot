import Link from "next/link";

import { requireKitchen } from "@/lib/session";
import ConnectPos from "./ConnectPos";

export const metadata = { title: "Stockpot — connect your till" };
export const dynamic = "force-dynamic";

/*
  Step 1. `allowUnfinished` for the same reason as the checklist: this is the
  page that lets someone FINISH setup, so it cannot itself require setup.
*/

export default async function ConnectPosPage() {
  await requireKitchen({ allowUnfinished: true });

  return (
    <div className="mx-auto max-w-2xl px-6 py-12">
      <Link href="/onboarding" className="text-sm text-link underline">
        ← Back to setup
      </Link>
      <h1 className="mt-4 text-3xl font-bold">Where do your sales come from?</h1>
      <p className="mt-2 text-dim">
        Stockpot works out what you use, and what you waste, from what you
        actually sell. It needs somewhere to read that from.
      </p>
      <ConnectPos />
    </div>
  );
}
