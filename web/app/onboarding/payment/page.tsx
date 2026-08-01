import Link from "next/link";

import { api } from "@/lib/api";
import { requireKitchen, serviceHeaders } from "@/lib/session";
import AuthoriseCard, { type Status } from "./AuthoriseCard";
import PaymentEmail from "./PaymentEmail";

export const metadata = { title: "Stockpot — paying for what you buy" };
export const dynamic = "force-dynamic";

/*
  ⚠️ NO LONGER A STEP IN THE WALK-THROUGH. Payment is offered on the go-live
  screen, where it explains itself. This page stays so the details can be
  CHANGED later without going through go-live again — reached from the hub,
  not from the sequence.

  So it uses no StepFrame: a "step 5 of 4" heading here would be a lie.
*/
export default async function PaymentPage() {
  const { user, state } = await requireKitchen({ allowUnfinished: true });

  const step = state.steps.find((s) => s.step === 8);
  const email = step?.done ? (step.detail ?? null) : null;

  const mandate = await api<Status>("/onboarding/mandate", {
    headers: serviceHeaders(user.id),
  }).catch(
    (): Status => ({
      authorised: false,
      unknown: true,
      live: false,
      detail: "Could not check with the card provider just now.",
    }),
  );

  return (
    <div className="mx-auto max-w-2xl px-6 py-12">
      <Link href="/onboarding" className="text-sm text-link underline">
        ← Back to setup
      </Link>
      <h1 className="mt-4 text-3xl font-bold">Paying for what you buy</h1>
      <p className="mt-2 text-dim">
        You only ever pay for food that actually turned up, and only after it
        does.
      </p>
      <p className="mt-2 text-sm text-dim">
        All of this is optional. A kitchen that only sells spare food never
        needs a card — the money comes to you.
      </p>

      <PaymentEmail current={email} />
      <AuthoriseCard
        initial={mandate}
        limitMinor={state.auto_threshold_minor}
        currency={state.currency}
        hasEmail={Boolean(email)}
      />
    </div>
  );
}
