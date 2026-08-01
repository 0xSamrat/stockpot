import { requireKitchen } from "@/lib/session";
import StepFrame from "../StepFrame";
import LinkPhone from "./LinkPhone";

export const metadata = { title: "Stockpot — link your phone" };
export const dynamic = "force-dynamic";

export default async function PhonePage() {
  const { state } = await requireKitchen({ allowUnfinished: true });

  const step = state.steps.find((s) => s.step === 7);
  // Once linked, `detail` is the handle itself. Before that it is a prompt.
  const linked = step?.done ? (step.detail ?? null) : null;

  return (
    <StepFrame
      step={7}
      title="Link your phone"
      intro="So you hear about a trade without having to watch a screen."
      why="Small trades go through on their own. Anything over your spending limit sends you a message, and nothing happens until you reply."
      state={state}
    >
      <LinkPhone linked={linked} />
    </StepFrame>
  );
}
