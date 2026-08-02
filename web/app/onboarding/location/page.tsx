import Link from "next/link";

import { ArrowLeft } from "@/components/icons";
import { api, type KitchenLocation } from "@/lib/api";
import { requireKitchen, serviceHeaders } from "@/lib/session";
import SetLocation from "./SetLocation";

export const metadata = { title: "Where your kitchen is" };
export const dynamic = "force-dynamic";

/*
  Not a numbered step. Like the card and the bank details, it matters to some
  kitchens and not others, and a walk-through every kitchen must finish is the
  wrong place for something optional.

  It IS the thing that makes the distance rules mean anything, though, so the
  setup hub says plainly when it is unset.
*/
export default async function LocationPage() {
  const { user } = await requireKitchen({ allowUnfinished: true });

  const location = await api<KitchenLocation>("/kitchens/location", {
    headers: serviceHeaders(user.id),
  }).catch(
    (): KitchenLocation => ({
      lat: null,
      lng: null,
      deliver_radius_m: 5000,
      accept_radius_m: 5000,
      located: false,
      detail: "Could not read your current setting just now.",
    }),
  );

  return (
    <div className="wrap wrap-narrow py-8 sm:py-12">
      <Link
        href="/onboarding"
        className="a-quiet inline-flex items-center gap-1.5 text-sm"
      >
        <ArrowLeft className="h-3.5 w-3.5" />
        Back to setup
      </Link>

      <div className="surface mt-4 p-6 sm:p-9">
        <p className="eyebrow">Optional, but worth it</p>
        <h1 className="h1 mt-2">How far will your food travel?</h1>
        <p className="lede mt-2">
          Somebody has to drive it. Telling us where you are keeps kitchens
          that are too far away out of your auctions entirely.
        </p>

        <SetLocation current={location} />

        <footer className="mt-9 border-t border-line pt-5 text-sm text-dim">
          <Link href="/rules" className="a-accent">
            All the distance rules, in plain English →
          </Link>
        </footer>
      </div>
    </div>
  );
}
