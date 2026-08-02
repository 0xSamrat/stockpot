import type { Neighbour } from "@/lib/api";

/**
 * Who is close enough to trade with, drawn.
 *
 * ⚠️ IT IS A RADAR, NOT A STREET MAP, AND THAT IS A PRIVACY DECISION.
 *
 * The location screen tells an owner that other kitchens "see a distance, not
 * an address". Plotting everyone at their true coordinates would break that
 * promise in the most visual way possible — anyone could read a competitor's
 * address straight off the picture. So only the distance is real here.
 *
 * ⚠️ ANGLES ARE SPREAD EVENLY, NOT DERIVED FROM ANYTHING.
 *
 * They started out hashed from the kitchen id, which clustered dots on top of
 * each other and made the labels unreadable. Even spacing is no less truthful
 * — direction was always meaningless — and it guarantees nothing collides.
 *
 * ⚠️ ANYTHING BEYOND YOUR RANGE IS PARKED AT THE EDGE.
 *
 * The first version scaled linearly to the furthest kitchen. One neighbour
 * 128km away then squashed five kitchens 5–17km away into an unreadable blob
 * in the middle. Now the scale is linear and honest INSIDE your range, where
 * the detail matters, and everything further sits on the rim with its real
 * distance written next to it. Aviation displays solve it the same way.
 *
 * ⚠️ NOTHING IS FETCHED. Plain SVG the app draws itself — no map library, no
 * tile server, no API key. A demo that dies because a map host is slow is a
 * demo that dies for no reason, and this one is on stage.
 */

const SIZE = 380;
const C = SIZE / 2;
const RIM = 138; // where "beyond range" dots sit

export default function RangeMap({
  neighbours,
  deliverRadiusM,
  acceptRadiusM,
  className = "",
}: {
  neighbours: Neighbour[];
  deliverRadiusM: number;
  acceptRadiusM: number;
  className?: string;
}) {
  // ⚠️ ONLY KITCHENS WE CAN ACTUALLY PLACE. One with no location has no
  // distance, and there is nothing truthful to draw for it — it belongs in
  // the list beside the map, not as a dot at an invented radius.
  const plottable = neighbours.filter(
    (n): n is Neighbour & { distance_m: number } => n.distance_m !== null,
  );

  const outer = Math.max(deliverRadiusM, acceptRadiusM);
  const inner = Math.min(deliverRadiusM, acceptRadiusM);

  // Your range fills most of the frame; the rim sits a little beyond it, and
  // anything past that is parked ON the rim rather than scaling the whole
  // picture down to fit one distant kitchen.
  const span = outer * 1.25;
  // ⚠️ A FLOOR, NOT JUST A SCALE. Two kitchens sharing a postcode are 0km
  // apart, which drew them exactly under the "You" dot where they could not
  // be seen or read. Nudged out to a readable ring instead.
  const NEAREST = 34;
  const radiusFor = (m: number) =>
    m >= span ? RIM : Math.max(NEAREST, (m / span) * RIM);

  const beyond = plottable.filter((n) => n.distance_m >= span).length;

  return (
    <figure className={`w-full max-w-[380px] ${className}`}>
      <svg
        viewBox={`0 0 ${SIZE} ${SIZE}`}
        className="w-full"
        role="img"
        aria-label={`Range chart: ${plottable.filter((n) => n.in_range).length} of ${plottable.length} kitchens are close enough to trade with.`}
      >
        {/* the rim — everything past your range sits on it */}
        <circle
          cx={C}
          cy={C}
          r={RIM}
          fill="none"
          stroke="var(--c-line)"
          strokeWidth="1"
          strokeDasharray="2 5"
        />

        {/* your two limits */}
        <circle
          cx={C}
          cy={C}
          r={radiusFor(outer)}
          fill="var(--c-accent-soft)"
          stroke="var(--c-accent)"
          strokeWidth="1.5"
          strokeDasharray="5 4"
        />
        {inner !== outer && (
          <circle
            cx={C}
            cy={C}
            r={radiusFor(inner)}
            fill="var(--c-accent-soft)"
            stroke="var(--c-accent)"
            strokeWidth="1.5"
          />
        )}
        <text
          x={C}
          y={C - radiusFor(outer) - 6}
          textAnchor="middle"
          fontSize="10"
          fontWeight="600"
          fill="var(--c-accent)"
        >
          your range · {(outer / 1000).toFixed(0)} km
        </text>

        {plottable.map((n, i) => {
          // Evenly spaced, starting at the top. Nothing can overlap.
          const a = (i / Math.max(plottable.length, 1)) * Math.PI * 2 - Math.PI / 2;
          const r = radiusFor(n.distance_m);
          const x = C + Math.cos(a) * r;
          const y = C + Math.sin(a) * r;
          const colour = n.in_range ? "var(--c-go)" : "var(--c-faint)";
          const off = n.distance_m >= span;
          // Keep the label inside the frame on the left and right edges.
          const anchor = x < C - 40 ? "end" : x > C + 40 ? "start" : "middle";
          const nudge = anchor === "end" ? -9 : anchor === "start" ? 9 : 0;

          return (
            <g key={n.restaurant_id}>
              <line
                x1={C}
                y1={C}
                x2={x}
                y2={y}
                stroke={colour}
                strokeWidth="1"
                strokeDasharray={n.in_range ? undefined : "3 4"}
                opacity="0.3"
              />
              <circle
                cx={x}
                cy={y}
                r={off ? 4 : 5.5}
                fill={colour}
                stroke={off ? "var(--c-faint)" : "none"}
                strokeWidth="1"
                opacity={n.in_range ? 1 : 0.7}
              />
              <text
                x={x + nudge}
                y={y - 8}
                textAnchor={anchor}
                fontSize="10.5"
                fill={n.in_range ? "var(--c-ink)" : "var(--c-faint)"}
              >
                {n.name.length > 13 ? `${n.name.slice(0, 12)}…` : n.name}
              </text>
              <text
                x={x + nudge}
                y={y + 15}
                textAnchor={anchor}
                fontSize="9.5"
                fill={n.in_range ? "var(--c-go)" : "var(--c-faint)"}
              >
                {(n.distance_m / 1000).toFixed(1)} km{off ? " →" : ""}
              </text>
            </g>
          );
        })}

        {/* you */}
        <circle cx={C} cy={C} r="7.5" fill="var(--c-accent)" />
        <circle cx={C} cy={C} r="13" fill="none" stroke="var(--c-accent)" strokeWidth="1" opacity="0.4" />
        <text
          x={C}
          y={C + 27}
          textAnchor="middle"
          fontSize="10.5"
          fontWeight="700"
          fill="var(--c-ink)"
        >
          You
        </text>
      </svg>

      <figcaption className="mt-2 text-xs leading-relaxed text-faint">
        Each dot is a kitchen, and{" "}
        <strong className="text-dim">the distance is real</strong> — the
        direction is not. We never share anyone&apos;s address, only how far
        away they are.
        {beyond > 0 && (
          <>
            {" "}
            Kitchens marked <span className="text-dim">→</span> are further out
            than the picture goes; their real distance is written beside them.
          </>
        )}
      </figcaption>
    </figure>
  );
}
