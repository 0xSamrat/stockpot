import { requireKitchen } from "@/lib/session";
import StepFrame from "../StepFrame";
import GoLive from "./GoLive";

export const metadata = { title: "Stockpot — let your agent trade" };
export const dynamic = "force-dynamic";

export default async function GoLivePage() {
  const { state } = await requireKitchen({ allowUnfinished: true });

  const stockCounted = state.steps.find((s) => s.step === 5)?.done ?? false;

  return (
    <StepFrame
      step={4}
      title="Let your agent trade for real"
      intro="The last step. Until you do this, nothing your agent decides costs you anything."
      why="Watch it work on real auctions first, then hand it the keys. Trust earned rather than asked for."
      state={state}
    >
      <GoLive live={!state.shadow_mode} stockCounted={stockCounted} />
    </StepFrame>
  );
}
