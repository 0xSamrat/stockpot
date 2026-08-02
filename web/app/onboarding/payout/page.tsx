import Link from "next/link";

import { ArrowLeft } from "@/components/icons";
import { api, money, type PayoutAccount, type PayoutBalance } from "@/lib/api";
import { requireKitchen, serviceHeaders } from "@/lib/session";

export const metadata = { title: "Where your money goes" };
export const dynamic = "force-dynamic";

import PayoutDestination from "./PayoutDestination";

/*
  Not a numbered step, on purpose — the mirror image of the card page.

  One is money coming in (only buyers need it), this is money going out (only
  sellers need it). Neither belongs in a walk-through that every kitchen has to
  complete, because most kitchens will not need both. Reached from the setup
  hub and from the earnings screen.
*/
export default async function PayoutAccountPage() {
  const { user } = await requireKitchen({ allowUnfinished: true });
  const headers = serviceHeaders(user.id);

  const [account, balance] = await Promise.all([
    api<PayoutAccount>("/payouts/account", { headers }).catch(() => null),
    api<PayoutBalance>("/payouts/balance", { headers }).catch(() => null),
  ]);

  return (
    <div className="wrap wrap-narrow py-8 sm:py-12">
      <Link
        href="/onboarding"
        className="a-quiet inline-flex items-center gap-1.5 text-sm"
      >
        <ArrowLeft className="h-3.5 w-3.5" />
        Back to setup
      </Link>

      <div className="surface mt-4 p-6 sm:p-9">
        <p className="eyebrow">Only needed if you sell</p>
        <h1 className="h1 mt-2">Where should we send your money?</h1>
        <p className="lede mt-2">
          When a kitchen buys food from you, their card pays Stockpot. We pass
          it on to you by bank transfer.
        </p>

        {balance && balance.owed_minor > 0 && (
          <p className="note note-warn mt-5">
            You have{" "}
            <span className="tabular font-semibold">
              {money(balance.owed_minor, balance.currency)}
            </span>{" "}
            waiting. Add your details and you can ask for it straight away.
          </p>
        )}

        <PayoutDestination current={account} />

        <footer className="mt-9 border-t border-line pt-5 text-sm text-dim">
          <Link href="/earnings" className="a-accent">
            See what you have earned →
          </Link>
        </footer>
      </div>
    </div>
  );
}
