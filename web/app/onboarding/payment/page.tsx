import { api } from "@/lib/api";
import { requireKitchen, serviceHeaders } from "@/lib/session";
import StepFrame from "../StepFrame";
import AuthoriseCard from "./AuthoriseCard";
import PaymentEmail from "./PaymentEmail";

export const metadata = { title: "Stockpot — paying for what you buy" };
export const dynamic = "force-dynamic";

type MandateStatus = {
  authorised: boolean;
  unknown?: boolean;
  live: boolean;
  cap_minor?: number;
  remaining_minor?: number;
  currency?: string;
  detail: string;
};

/*
  Step 8. Two things under one idea — paying for what you buy.

  ⚠️ THE CARD STATUS IS FETCHED HERE, NEVER IN `/onboarding/state`. That
  endpoint runs on every page load and gates every protected page; putting a
  third-party call in it would put Prava in the path of the whole website.
*/
export default async function PaymentPage() {
  const { user, state } = await requireKitchen({ allowUnfinished: true });

  const step = state.steps.find((s) => s.step === 8);
  const current = step?.done ? (step.detail ?? null) : null;

  // A card provider being down must not take this page down with it.
  const mandate = await api<MandateStatus>("/onboarding/mandate", {
    headers: serviceHeaders(user.id),
  }).catch(
    (): MandateStatus => ({
      authorised: false,
      unknown: true,
      live: false,
      detail: "Could not check with the card provider just now.",
    }),
  );

  return (
    <StepFrame
      step={8}
      title="Paying for what you buy"
      intro="You only ever pay for food that actually turned up, and only after it does."
      why="Optional — you can set all of this later. Nothing here stops you trading."
      state={state}
    >
      <PaymentEmail current={current} />
      <AuthoriseCard
        initial={mandate}
        limitMinor={state.auto_threshold_minor}
        currency={state.currency}
        hasEmail={Boolean(step?.done)}
      />
    </StepFrame>
  );
}
