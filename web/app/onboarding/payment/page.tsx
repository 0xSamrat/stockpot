import { requireKitchen } from "@/lib/session";
import StepFrame from "../StepFrame";
import PaymentEmail from "./PaymentEmail";

export const metadata = { title: "Stockpot — paying for what you buy" };
export const dynamic = "force-dynamic";

export default async function PaymentPage() {
  const { state } = await requireKitchen({ allowUnfinished: true });

  const step = state.steps.find((s) => s.step === 8);
  const current = step?.done ? (step.detail ?? null) : null;

  return (
    <StepFrame
      step={8}
      title="Paying for what you buy"
      intro="You only ever pay for food that actually turned up, and only after it does."
      why="Optional — you can set this later. Without it, the request to pay goes to whoever runs this deployment rather than to you."
      state={state}
    >
      <PaymentEmail current={current} />
    </StepFrame>
  );
}
