import Link from "next/link";

import { Check, Clock, Store } from "@/components/icons";
import {
  api,
  money,
  type Payout,
  type PayoutAccount,
  type PayoutBalance,
  type StatementLine,
  type Trade,
} from "@/lib/api";
import { tidyQty } from "@/lib/format";
import { requireKitchen, serviceHeaders } from "@/lib/session";
import CashOut from "./CashOut";
import MoneyFlow from "./MoneyFlow";

export const metadata = { title: "Your earnings" };
export const dynamic = "force-dynamic";

/*
  What a kitchen has earned, and where it is.

  ⚠️ THE HEADLINE IS WHAT THEY ARE OWED, NOT WHAT THEY SOLD. Gross sales is the
  flattering number and the wrong one — the figure an owner needs is the one
  that will actually land in their bank, after our cut.

  ⚠️ THE FEE IS NEVER HIDDEN. It has its own line on the statement and its own
  box in the diagram. A quietly reduced credit would net to the same number and
  be far harder to ask a question about.

  Everything is fetched on the server, so the kitchen's API key never reaches
  the browser.
*/

const KIND_LABEL: Record<string, string> = {
  sale_payable: "Sold",
  fee: "Stockpot fee",
  purchase: "Bought",
  adjustment: "Adjustment",
};

export default async function EarningsPage() {
  const { user, kitchen } = await requireKitchen();
  const headers = serviceHeaders(user.id);

  // One failure must not blank the page — an owner looking for their money
  // should see everything that IS working.
  const [balance, account, payouts, lines, trades] = await Promise.all([
    api<PayoutBalance>("/payouts/balance", { headers }).catch(() => null),
    api<PayoutAccount>("/payouts/account", { headers }).catch(() => null),
    api<Payout[]>("/payouts", { headers }).catch(() => []),
    api<StatementLine[]>("/payouts/statement?limit=40", { headers }).catch(
      () => [],
    ),
    // ⚠️ THE SAME PER-ACCOUNT CALL THE DELIVERIES PAGE MAKES. Every one of
    // these resolves the kitchen from the caller's own credentials, so this
    // page can only ever be about the person reading it. Pinned by
    // tests/test_earnings_are_private.py.
    api<Trade[]>("/fulfilment", { headers }).catch(() => []),
  ]);

  if (!balance) {
    return (
      <div className="wrap wrap-narrow py-10">
        <div className="surface p-6 sm:p-9">
          <h1 className="h1">Your earnings</h1>
          <p className="note note-bad mt-4">
            We cannot reach the part of Stockpot that tracks your money right
            now. Nothing is lost — it is a display problem, not a missing
            payment. Try again in a moment.
          </p>
        </div>
      </div>
    );
  }

  const currency = balance.currency;

  /*
    ⚠️ AN EMPTY EARNINGS PAGE USED TO BE SIX EMPTY BOXES.

    Three ₹0.00 headline figures, a diagram of em-dashes, "None yet.",
    "Nothing yet.", and "We have nowhere to send your money yet." — five
    containers saying the same nothing in five different ways, and not one of
    them telling a new owner what to do about it.

    Nobody arrives here to admire a zero. They arrive asking "how do I get
    paid?". So until there is money to report, the page answers that question
    instead and shows nothing else.
  */
  /*
    ⚠️ "HAS NEVER SOLD" IS NOT THE SAME AS "HAS NO HISTORY".

    The guard was `lines.length === 0`, so a kitchen that had only ever BOUGHT
    fell straight through to the full statement: three ₹0.00 headline figures
    under the word "earnings", and beneath them a single line reading
    "Bought −₹801.32". Every number on it correct, and the page as a whole
    saying nothing a person could act on. Buying is not earning, and a purchase
    is not a reason to show an earnings dashboard.

    What matters is whether anything has ever been SOLD. Purchases still get
    shown — at the bottom, under their own heading, after the explanation.
  */
  const soldSomething = balance.earned_minor > 0 || payouts.length > 0;
  const purchases = lines.filter((l) => l.kind === "purchase");

  /*
    ⚠️ IN, OUT, AND THE DIFFERENCE — AND IT IS NOT "PROFIT".

    An owner wants to know whether trading here has left them up or down. But
    the food they buy gets cooked and sold to diners, so calling money-out a
    loss would be a lie dressed as an accounting term. This is the difference
    between what Stockpot has paid them and what Stockpot has charged them, on
    these trades only, and the page says exactly that underneath.

    `earned_minor` is GROSS. Ours comes out of it, so the figure an owner
    actually receives is earned minus fees — the same rule as the headline.
  */
  const inMinor = balance.earned_minor - balance.fees_minor;
  const outMinor = purchases.reduce((sum, l) => sum + l.amount_minor, 0);
  const netMinor = inMinor - outMinor;
  const sales = lines.filter((l) => l.kind === "sale_payable").length;

  /* Money lines say "Sold −₹801.32". A trade says "2.767kg of Paneer from
     Cafe Delta". Joined on the listing so history reads like the deliveries
     page rather than like a bank statement. */
  const tradeFor = new Map(trades.map((t) => [t.listing_id, t]));

  if (!soldSomething) {
    return (
      <div className="wrap wrap-narrow py-8 sm:py-12">
        <p className="eyebrow">{kitchen.name}</p>
        <h1 className="h1 mt-1">Your earnings</h1>
        <p className="lede mt-2 max-w-xl">
          {purchases.length > 0
            ? "You have bought, but not sold. Money lands here when a delivery you SOLD is confirmed — here is how."
            : "You have not been paid anything yet. Here is exactly how it will arrive."}
        </p>

        <ol className="mt-7 grid gap-3">
          {[
            {
              title: "Sell something",
              body: "Your agent offers food you will not get through, or bids for what you are short of. It only spends within the limit you set.",
              href: "/market",
              cta: "See the market",
            },
            {
              title: "Hand it over",
              body: "You deliver, and the buyer says what actually turned up. Nothing is charged until they do.",
              href: "/handover",
              cta: "See deliveries",
            },
            {
              title: `The money lands here, less our ${balance.fee_percent}`,
              body: "Their card is charged for what they accepted. Your share shows up on this page, ready to send to your bank.",
              href: null,
              cta: null,
            },
          ].map((step, i) => (
            <li key={step.title} className="surface flex gap-4 p-5">
              <span className="bg-accent text-on-accent flex h-7 w-7 flex-none items-center justify-center rounded-full text-sm font-semibold">
                {i + 1}
              </span>
              <div className="min-w-0">
                <p className="font-semibold">{step.title}</p>
                <p className="mt-1 text-sm leading-relaxed text-dim">
                  {step.body}
                </p>
                {step.href && (
                  <Link
                    href={step.href}
                    className="a-quiet mt-2 inline-block text-sm"
                  >
                    {step.cta} →
                  </Link>
                )}
              </div>
            </li>
          ))}
        </ol>

        <div className="mt-4">
          <MoneyFlow
            earnedMinor={balance.earned_minor}
            feesMinor={balance.fees_minor}
            netMinor={balance.earned_minor - balance.fees_minor}
            feePercent={balance.fee_percent}
            currency={currency}
          />
        </div>

        {/* The one thing they can usefully do today — and it is not urgent,
            so it does not shout. Buying needs no bank details at all. */}
        <section className="surface mt-4 p-5">
          <h2 className="h2">Where should we send it?</h2>
          {account?.configured ? (
            <>
              <p className="mt-2 flex items-center gap-2 font-semibold">
                <Store className="h-4 w-4 text-faint" />
                <span className="tabular">{account.masked}</span>
              </p>
              <p className="mt-1 text-sm text-dim">
                Ready. Your first sale will have somewhere to go.
              </p>
              <Link
                href="/onboarding/payout"
                className="btn btn-ghost btn-sm mt-4"
              >
                Change
              </Link>
            </>
          ) : (
            <>
              <p className="mt-2 text-sm leading-relaxed text-dim">
                Add your bank details whenever you like — there is no rush, and
                buying needs none of this. Your earnings wait for you either
                way.
              </p>
              <Link
                href="/onboarding/payout"
                className="btn btn-accent btn-sm mt-4"
              >
                Add your bank details
              </Link>
            </>
          )}
        </section>

        {/* What they HAVE done, after the explanation rather than instead of
            it. Money out, on a page about money in — so it says which. */}
        {purchases.length > 0 && (
          <section className="surface mt-4 overflow-hidden">
            <div className="flex items-baseline justify-between gap-3 border-b border-line px-5 py-4">
              <h2 className="h2">What you have bought</h2>
              <span className="text-xs text-faint">money out, not in</span>
            </div>
            <ul className="rows">
              {purchases.map((line) => (
                <li key={line.id} className="px-5 py-3.5">
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="text-sm font-medium">Bought</span>
                    <span className="tabular shrink-0 text-sm font-semibold">
                      −{money(line.amount_minor, line.currency)}
                    </span>
                  </div>
                  {line.memo && (
                    <p className="mt-0.5 text-xs text-dim">{line.memo}</p>
                  )}
                  <p className="mt-0.5 text-xs text-faint">
                    {new Date(line.at).toLocaleString()}
                  </p>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    );
  }

  return (
    <div className="wrap py-8 sm:py-12">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="eyebrow">{kitchen.name}</p>
          <h1 className="h1 mt-1">Your earnings</h1>
          <p className="lede mt-1.5">{balance.headline}</p>
        </div>
        <CashOut
          owedMinor={balance.owed_minor}
          currency={currency}
          canCashOut={balance.can_cash_out}
          hasAccount={Boolean(account?.configured)}
        />
      </header>

      {/* ⚠️ WHAT TRADING HERE HAS DONE TO THEM, BEFORE ANYTHING ELSE.
          The page opened on three payout figures — owed, on its way, paid —
          which answer "where is my money" and not "how am I doing". An owner
          asks the second one first. */}
      <section className="surface mt-7 p-5 sm:p-6">
        <div className="grid gap-5 sm:grid-cols-3">
          <div>
            <p className="eyebrow">Money in</p>
            <p className="tabular mt-1.5 text-3xl font-bold text-go">
              {money(inMinor, currency)}
            </p>
            <p className="mt-1 text-xs text-faint">
              {sales} sale{sales === 1 ? "" : "s"}, after our{" "}
              {balance.fee_percent}
            </p>
          </div>
          <div>
            <p className="eyebrow">Money out</p>
            <p className="tabular mt-1.5 text-3xl font-bold text-warn">
              {money(outMinor, currency)}
            </p>
            <p className="mt-1 text-xs text-faint">
              {purchases.length} purchase{purchases.length === 1 ? "" : "s"}
            </p>
          </div>
          <div>
            <p className="eyebrow">Difference</p>
            <p
              className={`tabular mt-1.5 text-3xl font-bold ${
                netMinor > 0 ? "text-go" : netMinor < 0 ? "text-warn" : ""
              }`}
            >
              {netMinor < 0 ? "−" : ""}
              {money(Math.abs(netMinor), currency)}
            </p>
            <p className="mt-1 text-xs text-faint">
              {netMinor >= 0 ? "ahead" : "behind"} on these trades
            </p>
          </div>
        </div>
        {/* ⚠️ NOT "PROFIT". The food they buy gets cooked and sold to diners,
            so calling money-out a loss would be a lie in accountant's
            clothing. Say what the number is and what it is not. */}
        <p className="mt-4 border-t border-line pt-4 text-xs leading-relaxed text-faint">
          Trades made through Stockpot only — not your whole kitchen&apos;s
          books. What you buy here still gets cooked and sold on, so
          &ldquo;behind&rdquo; is not a loss.
        </p>
      </section>

      {/* Where that money physically is. */}
      <p className="eyebrow mt-7">Getting it to your bank</p>
      <div className="mt-2 grid gap-3 sm:grid-cols-3">
        <div className="surface p-5">
          <p className="eyebrow">Owed to you</p>
          <p className="tabular mt-1.5 text-3xl font-bold text-go">
            {money(balance.owed_minor, currency)}
          </p>
          <p className="mt-1 text-xs text-faint">
            Yours, after our {balance.fee_percent}. Ready to send.
          </p>
        </div>
        <div className="surface p-5">
          <p className="eyebrow">On its way</p>
          <p className="tabular mt-1.5 text-3xl font-bold text-warn">
            {money(balance.pending_minor, currency)}
          </p>
          <p className="mt-1 text-xs text-faint">
            Asked for, waiting on the bank transfer.
          </p>
        </div>
        <div className="surface p-5">
          <p className="eyebrow">Paid to you</p>
          <p className="tabular mt-1.5 text-3xl font-bold">
            {money(balance.paid_minor, currency)}
          </p>
          <p className="mt-1 text-xs text-faint">
            All time, across {payouts.filter((p) => p.status === "paid").length}{" "}
            transfer(s).
          </p>
        </div>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <div className="grid gap-4">
          <MoneyFlow
            earnedMinor={balance.earned_minor}
            feesMinor={balance.fees_minor}
            netMinor={balance.earned_minor - balance.fees_minor}
            feePercent={balance.fee_percent}
            currency={currency}
          />
        </div>

        <div className="grid content-start gap-4">
          {/* Where it goes. */}
          <section className="surface p-5">
            <h2 className="h2">Your account</h2>
            {account?.configured ? (
              <>
                <p className="mt-3 flex items-center gap-2 text-lg font-semibold">
                  <Store className="h-4 w-4 text-faint" />
                  <span className="tabular">{account.masked}</span>
                </p>
                <p className="mt-1 text-sm text-dim">
                  {account.account_name}
                  {account.ifsc ? ` · ${account.ifsc}` : ""}
                </p>
                <p className="mt-3 text-xs leading-relaxed text-faint">
                  {account.note}
                </p>
                <Link
                  href="/onboarding/payout"
                  className="btn btn-ghost btn-sm mt-4"
                >
                  Change
                </Link>
              </>
            ) : (
              <>
                <p className="mt-2 text-sm leading-relaxed text-dim">
                  {balance.owed_minor > 0
                    ? `Your ${money(balance.owed_minor, currency)} is safe and waiting. Add a bank account and you can send it over.`
                    : "Add a bank account and your earnings will have somewhere to go."}
                </p>
                <p className="mt-2 text-xs text-faint">{account?.note}</p>
                <Link
                  href="/onboarding/payout"
                  className="btn btn-accent btn-sm mt-4"
                >
                  Add your bank details
                </Link>
              </>
            )}
          </section>

          {/* Every transfer and its real state. Absent until there is one:
              a panel containing the words "None yet." is not information. */}
          {payouts.length > 0 && (
            <section className="surface overflow-hidden">
              <h2 className="h2 border-b border-line px-5 py-4">Transfers</h2>
              <ul className="rows">
                {payouts.map((p) => (
                  <li key={p.id} className="px-5 py-4">
                    <div className="flex items-baseline justify-between gap-3">
                      <span className="tabular font-semibold">
                        {money(p.amount_minor, p.currency)}
                      </span>
                      <span
                        className={`chip gap-1 border-none shadow-none ${
                          p.status === "paid"
                            ? "bg-(--c-go-soft) text-go"
                            : p.status === "failed"
                              ? "bg-(--c-stop-soft) text-stop"
                              : "bg-(--c-warn-soft) text-warn"
                        }`}
                      >
                        {p.status === "paid" ? (
                          <Check className="h-3.5 w-3.5" />
                        ) : (
                          <Clock className="h-3.5 w-3.5" />
                        )}
                        {p.status === "paid"
                          ? "sent"
                          : p.status === "failed"
                            ? "did not go"
                            : "on its way"}
                      </span>
                    </div>
                    <p className="mt-1.5 text-xs leading-relaxed text-faint">
                      {p.detail}
                    </p>
                    {p.reference && (
                      <p className="mt-2 text-xs">
                        <span className="text-faint">Bank reference </span>
                        <span className="tabular font-semibold">
                          {p.reference}
                        </span>
                      </p>
                    )}
                    <p className="mt-1 text-xs text-faint">
                      {new Date(p.at).toLocaleString()}
                      {p.destination_masked && ` · to ${p.destination_masked}`}
                    </p>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      </div>

      {/* ⚠️ A TRADE, NOT A LEDGER LINE.
            This read "Sold +₹471.42 / paid to Stockpot on delivery
            confirmation" — true, and unrecognisable. What an owner remembers
            is the food and the kitchen it went to. The line still carries
            the exact money and the fee, because hiding either would be
            worse; it just leads with something human. */}
      <section className="surface overflow-hidden">
        <div className="flex items-baseline justify-between gap-3 border-b border-line px-5 py-4">
          <h2 className="h2">Your trades</h2>
          <span className="text-xs text-faint">newest first · only yours</span>
        </div>

        {lines.length === 0 ? (
          <p className="px-5 py-10 text-center text-sm text-dim">
            Nothing yet. A trade appears here the moment one of your deliveries
            is confirmed and the card is charged.
          </p>
        ) : (
          <ul className="rows">
            {lines.map((line) => {
              const isFee = line.kind === "fee";
              const isEarning = line.kind === "sale_payable";
              return (
                // Name and amount on one line, everything else beneath.
                // Letting the memo share the line pushed the amount onto
                // a row of its own as soon as it got long, so the column
                // of figures stopped lining up on a phone.
                <li key={line.id} className="px-5 py-3.5">
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="text-sm font-medium">
                      {(() => {
                        const t = line.listing_id
                          ? tradeFor.get(line.listing_id)
                          : undefined;
                        if (!t) return KIND_LABEL[line.kind] ?? line.kind;
                        const who = t.other_party
                          ? `${t.your_role === "buyer" ? "from" : "to"} ${t.other_party}`
                          : "";
                        return isFee
                          ? `Our ${balance.fee_percent} on ${t.item ?? "that sale"}`
                          : `${tidyQty(t.qty)}${t.unit} of ${t.item ?? "an ingredient"} ${who}`;
                      })()}
                    </span>
                    <span
                      className={`tabular shrink-0 text-sm font-semibold ${
                        isEarning ? "text-go" : isFee ? "text-warn" : ""
                      }`}
                    >
                      {isEarning ? "+" : "−"}
                      {money(line.amount_minor, line.currency)}
                    </span>
                  </div>
                  {line.memo && !line.listing_id && (
                    <p className="mt-0.5 text-xs text-dim">{line.memo}</p>
                  )}
                  <p className="mt-0.5 text-xs text-faint">
                    {isEarning ? "you sold" : isFee ? "our cut" : "you bought"}
                    {" · "}
                    {new Date(line.at).toLocaleString()}
                    {line.settled && " · sent to your bank"}
                  </p>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
