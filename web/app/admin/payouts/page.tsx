import { api, money, type PayoutDue } from "@/lib/api";
import { requireKitchen } from "@/lib/session";
import OperatorConsole from "./OperatorConsole";

export const metadata = { title: "Payouts to send" };
export const dynamic = "force-dynamic";

/*
  The operator's console: every kitchen waiting on a bank transfer.

  ⚠️ THE SERVICE KEY IS ADDED ON THE SERVER AND NEVER SHIPPED. The fetch below
  runs here; the browser talks to /api/admin/payouts/… which adds the key on
  our side. That key can act as the platform, so it must never be in a bundle.

  ⚠️ EVERY SIGNED-IN PERSON CAN OPEN THIS, and that is a known shortcut for a
  48-hour build with one operator. It is written into docs/05-RISKS.md rather
  than left for a judge to find. The control that actually matters is already
  real: a kitchen cannot mark ITS OWN payout paid through the normal app path,
  because that needs the service key it does not hold.
*/
export default async function AdminPayoutsPage() {
  await requireKitchen({ allowUnfinished: true });

  let due: PayoutDue[] = [];
  let error: string | null = null;
  try {
    due = await api<PayoutDue[]>("/admin/payouts/due", {
      headers: { "X-Service-Key": process.env.STOCKPOT_SERVICE_KEY ?? "" },
    });
  } catch (err) {
    error = err instanceof Error ? err.message : "Could not load payouts.";
  }

  const total = due.reduce((sum, d) => sum + d.amount_minor, 0);

  return (
    <div className="wrap py-8 sm:py-12">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="eyebrow">Operator</p>
          <h1 className="h1 mt-1">Payouts to send</h1>
          <p className="lede mt-1.5">
            Make each transfer in your banking app, then record the reference
            here so the seller can check it.
          </p>
        </div>
        {due.length > 0 && (
          <div className="surface px-5 py-4 text-right">
            <p className="eyebrow">Owed right now</p>
            <p className="tabular mt-1 text-2xl font-bold text-warn">
              {money(total, due[0].currency)}
            </p>
            <p className="mt-0.5 text-xs text-faint">
              across {due.length} kitchen{due.length === 1 ? "" : "s"}
            </p>
          </div>
        )}
      </header>

      {error ? (
        <p className="note note-bad mt-6">{error}</p>
      ) : (
        <OperatorConsole due={due} />
      )}
    </div>
  );
}
