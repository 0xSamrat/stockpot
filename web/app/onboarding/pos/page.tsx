import { requireKitchen } from "@/lib/session";
import { taskAfter } from "@/lib/steps";
import StepFrame from "../StepFrame";
import ConnectPos from "./ConnectPos";

export const metadata = { title: "Connect your till" };
export const dynamic = "force-dynamic";

/*
  Step 1, the one gate. `allowUnfinished` for the same reason as the hub: this
  is the page that lets someone FINISH setup, so it cannot itself require it.
*/

export default async function ConnectPosPage() {
  const { state } = await requireKitchen({ allowUnfinished: true });
  const step = state.steps.find((s) => s.step === 1);

  return (
    <StepFrame
      step={1}
      title="Where do your sales come from?"
      intro="Stockpot works out what you use, and what you waste, from what you actually sell."
      why="Nothing else in the app works until it has something to read. This is the only step that blocks the rest."
      state={state}
    >
      <ConnectPos
        connected={step?.done ? (step.detail ?? null) : null}
        lastSyncedAt={step?.last_synced_at}
        nextHref={taskAfter(1, state.steps)?.href ?? "/onboarding"}
        // Read on the server, so the value lives in the environment rather
        // than in this public repository. Unset -> the offer does not render.
        demoToken={process.env.SQUARE_DEMO_TOKEN}
      />
    </StepFrame>
  );
}
