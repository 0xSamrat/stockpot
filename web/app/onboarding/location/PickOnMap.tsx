"use client";

import type { DemoArea } from "@/lib/api";

/**
 * Click to put your kitchen on the map.
 *
 * ⚠️ IT IS A REAL MAP, DRAWN FROM REAL COORDINATES — just not a street map.
 *
 * The demo kitchens sit at genuine Bengaluru positions, so their spacing here
 * is true: Koramangala really is a few km from MG Road. What is missing is
 * the streets, and streets need tiles from somebody else's server. Nothing in
 * this app is fetched from anywhere, and a demo that dies because a map host
 * is slow is a demo that dies for no reason.
 *
 * ⚠️ THIS IS THE ONE PLACE OTHER KITCHENS' PINS ARE SHOWN, and it is safe
 * because `/kitchens/demo-area` only ever returns the SEEDED kitchens. A real
 * signup's coordinates never leave the server — see the note on that endpoint
 * and the promise made on `/kitchens/nearby`.
 *
 * The projection is equirectangular with a cosine correction on longitude,
 * which is accurate enough over a city and wrong over a continent. It is only
 * ever used over a city.
 */

const W = 460;
const H = 300;
const PAD = 34;

export default function PickOnMap({
  area,
  pin,
  onPick,
}: {
  area: DemoArea;
  pin: { lat: number; lng: number } | null;
  onPick: (lat: number, lng: number) => void;
}) {
  /*
    ⚠️ THE FRAME IS THE CITY CLUSTER. NOTHING ELSE IS ALLOWED TO STRETCH IT.

    It first fitted the kitchens AND the pin: put the pin in London and the
    whole of Bengaluru collapsed into an unreadable smudge in one corner,
    exactly when somebody needed the map to move that pin somewhere sensible.
    Then Cafe Echo did the same thing from the other direction — it is 128km
    away in Mysore on purpose, and framing to include it squeezed the five
    city kitchens into one blob.

    So the frame is whatever sits near the centre. Anything outside it — a
    far-flung kitchen, or a pin on another continent — is pinned to the edge
    and labelled, rather than being allowed to ruin the scale for everyone.
  */
  const nearCentre = (a: { lat: number; lng: number }) =>
    Math.abs(a.lat - area.centre_lat) < 0.45 &&
    Math.abs(a.lng - area.centre_lng) < 0.45; // roughly 50km

  const framed = area.kitchens.filter(nearCentre);
  const points = [
    ...(framed.length ? framed : area.kitchens).map((k) => ({
      lat: k.lat,
      lng: k.lng,
    })),
    { lat: area.centre_lat, lng: area.centre_lng },
  ];

  const lats = points.map((p) => p.lat);
  const lngs = points.map((p) => p.lng);
  const midLat = (Math.min(...lats) + Math.max(...lats)) / 2;
  // A degree of longitude shrinks as you leave the equator. Without this the
  // map is stretched sideways and the distances look wrong.
  const squash = Math.cos((midLat * Math.PI) / 180);

  const minLat = Math.min(...lats);
  const maxLat = Math.max(...lats);
  const minLng = Math.min(...lngs);
  const maxLng = Math.max(...lngs);
  const spanLat = Math.max(maxLat - minLat, 0.01);
  const spanLng = Math.max((maxLng - minLng) * squash, 0.01);
  const scale = Math.min((W - PAD * 2) / spanLng, (H - PAD * 2) / spanLat);

  const toX = (lng: number) =>
    W / 2 + (lng - (minLng + maxLng) / 2) * squash * scale;
  const toY = (lat: number) => H / 2 - (lat - (minLat + maxLat) / 2) * scale;

  function place(e: React.MouseEvent<SVGSVGElement>) {
    const box = e.currentTarget.getBoundingClientRect();
    // The SVG is drawn at W×H but displayed at whatever width it has, so the
    // click has to be scaled back into drawing units before it means anything.
    const x = ((e.clientX - box.left) / box.width) * W;
    const y = ((e.clientY - box.top) / box.height) * H;
    const lng = (minLng + maxLng) / 2 + (x - W / 2) / (squash * scale);
    const lat = (minLat + maxLat) / 2 - (y - H / 2) / scale;
    onPick(Number(lat.toFixed(6)), Number(lng.toFixed(6)));
  }

  return (
    <div>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        onClick={place}
        role="img"
        aria-label="Map of the demo kitchens. Click to place your kitchen."
        className="surface-sunk w-full cursor-crosshair rounded-2xl"
      >
        {area.kitchens.map((k) => {
          const rawX = toX(k.lng);
          const rawY = toY(k.lat);
          const off = rawX < 12 || rawX > W - 12 || rawY < 16 || rawY > H - 12;
          const x = Math.min(Math.max(rawX, 34), W - 34);
          const y = Math.min(Math.max(rawY, 20), H - 14);
          return (
            <g key={k.name} pointerEvents="none" opacity={off ? 0.55 : 1}>
              <circle cx={x} cy={y} r={off ? 4 : 5} fill="var(--c-dim)" />
              <text
                x={x}
                y={y - 9}
                textAnchor="middle"
                fontSize="9.5"
                fill="var(--c-faint)"
              >
                {k.name}
                {off ? " →" : ""}
              </text>
            </g>
          );
        })}

        {pin &&
          (() => {
            const rawX = toX(pin.lng);
            const rawY = toY(pin.lat);
            const off = rawX < 10 || rawX > W - 10 || rawY < 14 || rawY > H - 10;
            // Wide enough for "You — off this map" to fit inside the frame;
            // clamped tighter, the label ran off the left edge.
            const x = Math.min(Math.max(rawX, 62), W - 62);
            const y = Math.min(Math.max(rawY, 24), H - 28);
            return (
              <g pointerEvents="none">
                <circle cx={x} cy={y} r="15" fill="var(--c-accent)" opacity="0.16" />
                <circle
                  cx={x}
                  cy={y}
                  r="7"
                  fill={off ? "var(--c-warn)" : "var(--c-accent)"}
                />
                <text
                  x={x}
                  y={y + 21}
                  textAnchor="middle"
                  fontSize="10"
                  fontWeight="700"
                  fill={off ? "var(--c-warn)" : "var(--c-ink)"}
                >
                  {off ? "You — off this map" : "You"}
                </text>
              </g>
            );
          })()}
      </svg>

      <p className="mt-2 text-xs leading-relaxed text-faint">
        Click anywhere to drop your pin. Spacing is real — these are the demo
        kitchens&apos; actual positions — but there are no streets, because
        that would mean loading a map from somewhere else.
      </p>
    </div>
  );
}
