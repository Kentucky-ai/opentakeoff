"""Which measures a condition takes, and the save's refusal of a takeoff moved to one that does not take it (W2).

The table is frontend/src/lib/measurePolicy.js policyFor, kept in step by hand: a trade condition takes what its
measure_kind names; a flooring condition made as a count takes counts; base and transitions are runs (LF); LVT is an
area; the floor finishes are measured, never counted; any other type takes any measure. An area outline moved under a
linear condition summed on the rail as "768 SF · 175 LF": the canvas refuses that move (reassignBlock), and this
refuses it on save for a client that did not. Only a shape whose condition CHANGED in the save is checked: an old record
that already disagrees keeps saving, as drawing never re-checked it either.
"""
from __future__ import annotations

_LINEAR = ({"linear"}, "LF")
_AREA = ({"floor_area", "deduct"}, "SF")
_NO_COUNT = ({"floor_area", "deduct", "linear", "surface_area"}, "SF or LF")
_COUNT = ({"count"}, "EA")
_FLOORING = {"base": _LINEAR, "transition": _LINEAR, "lvt": _AREA,
             **{t: _NO_COUNT for t in ("unknown", "carpet_tile", "carpet", "vct", "sheet_vinyl", "hardwood", "epoxy",
                                       "terrazzo", "polished_concrete")}}
_GENERIC = {"linear": _LINEAR, "area": ({"floor_area", "surface_area", "deduct"}, "SF"), "volume": _AREA,
            "count": _COUNT, "each": _COUNT}
ROLE_UNIT = {"floor_area": "SF", "deduct": "SF", "surface_area": "SF", "linear": "LF", "count": "EA"}


def policy(cond) -> tuple[set, str] | None:
    """(the measure roles the condition takes, its unit words), or None when it takes any."""
    if not isinstance(cond, dict):
        return None
    if cond.get("trade"):
        return _GENERIC.get(cond.get("measure_kind"))
    if cond.get("measure_kind") == "count":
        return _COUNT
    return _FLOORING.get(cond.get("flooring_type"))


def role_of(shape: dict) -> str:
    return shape.get("measure_role") or "floor_area"


def refuse_move(shapes, cond) -> str:
    """Why these shapes cannot all move to `cond` (one sentence), or "" when they can: a bulk move server-side (a
    question's answer, an addendum's retag) is refused whole, never half-applied."""
    p = policy(cond)
    off = [s for s in shapes or [] if isinstance(s, dict) and s.get("condition_id") != (cond or {}).get("id")
           and p and role_of(s) not in p[0]]
    if not off:
        return ""
    have = " / ".join(sorted({ROLE_UNIT.get(role_of(s), role_of(s)) for s in off}))
    return (f"{cond.get('finish_tag') or cond.get('id')} is measured in {p[1]} only, and "
            + ("this takeoff is" if len(off) == 1 else f"{len(off)} of these takeoffs are")
            + f" measured in {have}: a takeoff moves only to a condition that measures it.")


def moved_off_measure(before_shapes, after_shapes, conditions) -> list[str]:
    """One sentence per shape the save moves to a condition that does not take its measure; [] when there is none."""
    was = {s.get("id"): s.get("condition_id") for s in before_shapes or [] if isinstance(s, dict) and s.get("id")}
    conds = {c.get("id"): c for c in conditions or [] if isinstance(c, dict)}
    out = []
    for s in after_shapes or []:
        if not isinstance(s, dict) or s.get("id") not in was or was[s.get("id")] == s.get("condition_id"):
            continue
        cond = conds.get(s.get("condition_id"))
        p = policy(cond)
        role = role_of(s)
        if p and role not in p[0]:
            out.append(f"{s.get('id')}: {cond.get('finish_tag') or cond.get('id')} is measured in {p[1]} only, and this "
                       f"takeoff is measured in {ROLE_UNIT.get(role, role)}; it was not moved")
    return out
