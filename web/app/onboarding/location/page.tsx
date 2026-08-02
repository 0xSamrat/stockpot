import Link from "next/link";

import RangeMap from "@/components/RangeMap";
import {
  api,
  type DemoArea,
  type KitchenLocation,
  type Neighbours,
} from "@/lib/api";
import { requireKitchen, serviceHeaders } from "@/lib/session";
import StepFrame from "../StepFrame";
import SetLocation from "./SetLocation";

export const metadata = { title: "Where your kitchen is" };
export const dynamic = "force-dynamic";

/*
  Step 2, and on the main path — see the ⚠️ against step 9 in lib/steps.ts for
  why it was moved there.

  ⚠️ THIS PAGE USED TO SIT OUTSIDE THE WALK-THROUGH and say so: its own header,
  its own "Optional, but worth it" eyebrow, no progress track, no way onward.
  So the one flow broke in the middle — you finished step 2 and the screen had
  nothing to hand you, while the hub behind it was still counting to five. It
  now wears the same frame as every other step.
*/
export default async function LocationPage() {
  const { user, state } = await requireKitchen({ allowUnfinished: true });

  const location = await api<KitchenLocation>("/kitchens/location", {
    headers: serviceHeaders(user.id),
  }).catch((): KitchenLocation => ({
    lat: null,
    lng: null,
    deliver_radius_m: 5000,
    accept_radius_m: 5000,
    located: false,
    detail: "Could not read your current setting just now.",
  }));

  const nearby = await api<Neighbours>("/kitchens/nearby", {
    headers: serviceHeaders(user.id),
  }).catch(() => null);

  const area = await api<DemoArea>("/kitchens/demo-area", {
    headers: serviceHeaders(user.id),
  }).catch(() => null);

  return (
    <StepFrame
      step={9}
      title="How far will your food travel?"
      intro="Somebody has to drive it. Telling us where you are keeps kitchens that are too far away out of your auctions entirely."
      why="It fails open: until you set this, a kitchen at any distance may trade with you."
      state={state}
    >
      <SetLocation current={location} area={area} />

      {/* Only worth drawing once there is something true to draw. */}
      {nearby?.located && nearby.neighbours.length > 0 && (
        <section className="mt-9 border-t border-line pt-7">
          <h2 className="h2">Who you can reach</h2>
          <p className="mt-1.5 text-sm text-dim">{nearby.detail}</p>
          <div className="mt-4 flex flex-col gap-6 lg:flex-row lg:items-start">
            <RangeMap
              neighbours={nearby.neighbours}
              deliverRadiusM={nearby.deliver_radius_m}
              acceptRadiusM={nearby.accept_radius_m}
              className="mx-auto lg:mx-0"
            />
            <ul className="rows min-w-0 flex-1 text-sm">
              {nearby.neighbours.map((n) => (
                <li
                  key={n.restaurant_id}
                  className="flex items-baseline justify-between gap-3 py-2.5 first:pt-0"
                >
                  <span className={n.in_range ? "" : "text-faint"}>
                    {n.name}
                  </span>
                  <span
                    className={`tabular shrink-0 text-xs ${n.in_range ? "text-go" : "text-faint"}`}
                  >
                    {n.distance_m === null
                      ? "location not set"
                      : `${(n.distance_m / 1000).toFixed(1)} km`}
                    {n.distance_m !== null && !n.in_range && " · too far"}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </section>
      )}

      <p className="mt-6 text-sm">
        <Link href="/rules" className="a-accent">
          All the distance rules, in plain English →
        </Link>
      </p>
    </StepFrame>
  );
}
