"""How far apart two kitchens are, and whether that is close enough.

⚠️ NO NEW DEPENDENCY, ON PURPOSE. This is the haversine formula out of
`math` — about ten lines. A geo library would pull in a compiled wheel to
answer "is this within 5km", which is not a question that needs one.

Accurate to well under a percent over city distances, because it treats the
Earth as a sphere rather than the slightly squashed shape it really is. That
error is metres over a 5km delivery. It does not matter here and it would
matter for a flight path, so do not reuse this for one.

⚠️ TWO RADII, NOT ONE. Each kitchen says how far it will DRIVE to deliver, and
how far it will ACCEPT a delivery from. A trade needs both sides happy. One
shared number quietly forces every kitchen into the same size van — the corner
shop that will walk 500m and the caterer with a refrigerated lorry cannot be
described by the same figure.

⚠️ AN UNKNOWN LOCATION IS ALLOWED. Every kitchen has an empty location today,
so refusing would empty the market the moment this shipped. Unknown means
"we cannot judge this", and the screens say so rather than pretending.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import asin, cos, radians, sin, sqrt

# Mean radius, metres. The value the haversine formula is normally quoted with.
EARTH_RADIUS_M = 6_371_000


@dataclass(frozen=True, slots=True)
class Point:
    lat: float
    lng: float


def distance_m(a: Point | None, b: Point | None) -> float | None:
    """Metres between two points, or None if either is unknown.

    None is a real answer meaning "cannot say", NOT zero. Returning zero for a
    missing location would read as "they are in the same building" and let
    anything through.

    Two points in Bengaluru, about 5km apart:

    >>> round(distance_m(Point(12.9716, 77.5946), Point(12.9352, 77.6245)))
    5185

    And a distance anyone can check — London to Paris, published as ~344km:

    >>> round(distance_m(Point(51.5074, -0.1278), Point(48.8566, 2.3522)) / 1000)
    344
    """
    if a is None or b is None:
        return None

    lat1, lng1, lat2, lng2 = map(radians, (a.lat, a.lng, b.lat, b.lng))
    dlat = lat2 - lat1
    dlng = lng2 - lng1
    h = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlng / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(sqrt(h))


def point_for(lat: float | None, lng: float | None) -> Point | None:
    """A Point, or None when either half is missing.

    ⚠️ (0, 0) IS TREATED AS UNKNOWN. That spot is in the Atlantic off Ghana —
    "null island", where every row with a defaulted-to-zero coordinate lands.
    A real restaurant is not there, and letting it through would make two
    unconfigured kitchens look like next-door neighbours.
    """
    if lat is None or lng is None:
        return None
    if lat == 0 and lng == 0:
        return None
    if not (-90 <= lat <= 90) or not (-180 <= lng <= 180):
        return None
    return Point(float(lat), float(lng))


def shelf_life_cap_m(days_of_life: int | None) -> int | None:
    """How far food this perishable should travel, whatever the radii say.

    Food that dies tomorrow should not spend two hours in a warm van. This is
    a CAP — it only ever shortens the distance allowed, never lengthens it, so
    a kitchen willing to drive 2km is never talked into driving 10.

    None means no opinion, which is also what an unknown shelf life gives.
    """
    if days_of_life is None:
        return None
    if days_of_life <= 1:
        return 5_000
    if days_of_life <= 3:
        return 15_000
    return None


def within_reach(
    *,
    seller: Point | None,
    buyer: Point | None,
    seller_deliver_radius_m: int,
    buyer_accept_radius_m: int,
    days_of_life: int | None = None,
) -> tuple[bool, float | None, str]:
    """Can these two trade? Returns (allowed, metres, reason for a human).

    The reason is written to be shown, not logged — it turns up next to a
    refused bid and on the market screen.
    """
    metres = distance_m(seller, buyer)
    if metres is None:
        return True, None, "distance unknown — one of you has not set a location"

    limit = min(seller_deliver_radius_m, buyer_accept_radius_m)
    cap = shelf_life_cap_m(days_of_life)
    if cap is not None:
        limit = min(limit, cap)

    km = metres / 1000
    if metres <= limit:
        return True, metres, f"{km:.1f} km apart"

    if cap is not None and cap < min(seller_deliver_radius_m, buyer_accept_radius_m):
        return (
            False,
            metres,
            f"{km:.1f} km apart — too far for food this close to its date "
            f"({cap / 1000:.0f} km limit)",
        )
    return False, metres, f"{km:.1f} km apart — further than {limit / 1000:.1f} km"
