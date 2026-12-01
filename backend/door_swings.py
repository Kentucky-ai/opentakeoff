"""Door swings as the Plan Indexer reads them, and what the app does with a read: the hand of a leaf, a width's label and
whether two sheets draw the same doors. Finding the swings in a page's linework is plan reading, served by the Plan
Indexer (served_reading.door_swings_doors / door_swings_swings; the reader runs in the Plan Indexer's service).
Points in page space."""
from __future__ import annotations

import math
import re

ROUND_IN = 2                    # leaf widths round to this many inches (36", 34", 42")
DOOR_TAG = re.compile(r"^\d{2,4}[A-Z]?(?:-\d)?$|^D-?\d{1,3}[A-Z]?$", re.I)   # "101B", "105", "D3"; never "SS-358"


def hand(hinge, open_tip, closed_tip) -> str:
    """LH or RH, as seen standing on the push side (the side the leaf swings away from) facing the door: hinges on the
    left are LH. Page space, y down. Ordering states the hand from the outside (corridor, exterior or key side); a door
    that swings toward that side is the reverse of the other hand (LH seen from its push side is RHR from the other)."""
    cx, cy = closed_tip[0] - hinge[0], closed_tip[1] - hinge[1]
    ox, oy = open_tip[0] - hinge[0], open_tip[1] - hinge[1]
    L = math.hypot(cx, cy) or 1.0
    ux, uy = cx / L, cy / L
    dot = ox * ux + oy * uy
    fx, fy = ox - dot * ux, oy - dot * uy          # facing: from the push side toward where the leaf swings
    return "LH" if -cx * fy + cy * fx > 0 else "RH"   # the hinge (back along closed) on the facing direction's left


def width_label(width_in: int, leaves: int) -> str:
    ft, inch = divmod(int(width_in), 12)
    one = f"{ft}'-{inch}\""
    return f"PR {one}" if leaves == 2 else one


def same_doors(a: list[dict], b: list[dict], W: float, H: float, tol: float = 0.01) -> float:
    """Share of a's doors that b has at the same place on the page (page fractions within ``tol``): a drawing drawn twice."""
    if not a or not b:
        return 0.0
    hit = sum(1 for d in a if any(abs(d["at"][0] - e["at"][0]) / W <= tol and abs(d["at"][1] - e["at"][1]) / H <= tol for e in b))
    return hit / len(a)
