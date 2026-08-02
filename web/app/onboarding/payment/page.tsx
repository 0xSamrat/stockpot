import Link from "next/link";

import { ArrowLeft } from "@/components/icons";
import { api } from "@/lib/api";
import { requireKitchen, serviceHeaders } from "@/lib/session";
import AuthoriseCard, { type Status } from "./AuthoriseCard";
import PaymentEmail from "./PaymentEmail";

export const metadata = { title: "Paying for what you buy" };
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
    <div className="wrap wrap-narrow py-8 sm:py-12">
      <Link href="/onboarding" className="a-quiet inline-flex items-center gap-1.5 text-sm">
        <ArrowLeft className="h-3.5 w-3.5" />
        Back to setup
      </Link>

      <div className="surface mt-4 p-6 sm:p-9">
        <h1 className="h1">Paying for what you buy</h1>
        <p className="lede mt-2">
          You only ever pay for food that actually turned up, and only after it
          does.
        </p>
        <p className="mt-3 text-sm leading-relaxed text-faint">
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
    </div>
  );
}
