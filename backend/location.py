"""
Relative location helpers.

When GPS and online maps are down, rescuers still know where the landmarks
are (towers, shelters, other phones). So every SOS carries a description of
where it was sent from, relative to the nearest landmarks, e.g.
"~695 m SW of West Tower (Down); 585 m W of Flooded Phone 2".

The simulation canvas works in pixels; METRES_PER_PX turns that into metres.
"""

import math
from typing import Iterable, Optional

from .schemas import NodeModel

# Map scale used everywhere distances are shown to people.
METRES_PER_PX = 5

_COMPASS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


def px_to_m(px: float) -> int:
    """Convert a canvas distance to metres, rounded to the nearest 5 m."""
    return int(round(px * METRES_PER_PX / 5.0) * 5)


def compass_direction(from_x: float, from_y: float, to_x: float, to_y: float) -> str:
    """
    8-point compass direction of (to_x, to_y) as seen from (from_x, from_y).
    Canvas y grows downwards, so north is negative y.
    """
    dx = to_x - from_x
    dy = from_y - to_y  # flip so that "up" on the map is north
    if dx == 0 and dy == 0:
        return "at"
    bearing = (math.degrees(math.atan2(dx, dy)) + 360) % 360  # 0 = N, 90 = E
    return _COMPASS[int((bearing + 22.5) // 45) % 8]


def _nearest(x: float, y: float, candidates: Iterable[NodeModel]) -> Optional[NodeModel]:
    best, best_d = None, float("inf")
    for n in candidates:
        d = math.hypot(n.x - x, n.y - y)
        if d < best_d:
            best, best_d = n, d
    return best


def _phrase(x: float, y: float, landmark: NodeModel) -> str:
    dist = px_to_m(math.hypot(landmark.x - x, landmark.y - y))
    direction = compass_direction(landmark.x, landmark.y, x, y)
    if direction == "at" or dist == 0:
        return f"at {landmark.label}"
    return f"{dist} m {direction} of {landmark.label}"


def describe_location(
    x: float, y: float, nodes: Iterable[NodeModel], exclude_id: Optional[int] = None
) -> str:
    """
    Human-readable position of (x, y) relative to the nearest tower and the
    nearest other device. Towers count as landmarks even when offline,
    because the physical structure is still there.
    """
    others = [n for n in nodes if n.id != exclude_id]
    parts = []

    tower = _nearest(x, y, (n for n in others if n.type == "tower"))
    if tower:
        parts.append("~" + _phrase(x, y, tower))

    device = _nearest(x, y, (n for n in others if n.type != "tower"))
    if device:
        parts.append(_phrase(x, y, device))

    return "; ".join(parts) if parts else "location unknown (no landmarks)"
