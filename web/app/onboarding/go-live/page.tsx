import { api } from "@/lib/api";
import { requireKitchen, serviceHeaders } from "@/lib/session";
import StepFrame from "../StepFrame";
import type { Status } from "../payment/AuthoriseCard";
import GoLive from "./GoLive";

export const metadata = { title: "Stockpot — start trading" };
export const dynamic = "force-dynamic";

/*
  The last step, and the only one about money.

  ⚠️ THE CARD MOVED HERE FROM ITS OWN STEP. Asking for payment details before
  anyone had agreed to trade meant asking before there was any reason to give
  them. Here it explains itself — and a card approval lapses in about two
  hours, so one taken at this moment is far likelier to still be good when the
  first trade lands.
*/
export default async function GoLivePage() {
  const { user, state } = await requireKitchen({ allowUnfinished: true });

  const stockCounted = state.steps.find((s) => s.step === 5)?.done ?? false;
  const payment = state.steps.find((s) => s.step === 8);
  const email = payment?.done ? (payment.detail ?? null) : null;

  // A card provider being down must not take this page down with it — least
  // of all this page, which is how a kitchen starts trading at all.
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
    <StepFrame
      step={4}
      title="Start trading for real"
      intro="The last step. Until you do this, nothing your agent decides costs you anything."
      why="Watch it work on real auctions first, then hand it the keys. Trust earned rather than asked for."
      state={state}
    >
      <GoLive
        live={!state.shadow_mode}
        stockCounted={stockCounted}
        email={email}
        mandate={mandate}
        limitMinor={state.auto_threshold_minor}
        currency={state.currency}
      />
    </StepFrame>
  );
}
