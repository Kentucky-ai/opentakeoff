"""Unit types and their instances — the repetitive-building problem.

An apartment project draws ONE of each unit and stamps it forty times. The extraction answers
that the way a human would: a few real rooms plus "Two Bed Unit (typical — Living/Kitchen/Bdrm/
Bath/Closets)". Both are reasonable readings of the prompt, which is why the same planset parsed
twice gave 185 rooms one run and 18 the next — the run-to-run swing that made Everett Station's
counts unusable.

Two distinct problems live in that, and this module separates them.

1. **A "typical unit" row is not a room.** It has no room number, its area (when stated) is the
   whole unit rather than one space, and it names several finishes at once. Stored in `rooms` it
   pollutes the roster, and anything that sums room areas double-counts. So it is classified out
   into `unit_types` and never counted as a space.

2. **When the documents state the instances, the roster is derivable.** `A101-A105 / A201-A205`
   is an exact list, and the extraction usually enumerates ONE exemplar unit (A101A, A101B,
   A101G, A101H). Instances × the exemplar's rooms = the real roster, deterministically, with no
   second model call and no guessing: A102A, A102B, A102G, A102H, …

When no instance list is stated, nothing is invented. The type is recorded with `instances: []`
and the caller raises the gap — an unknown unit count is a question for the GC, not a number to
estimate. That is the whole difference between this and multiplying by a guess.
"""
from __future__ import annotations

import re

# A room NUMBER: an optional building letter, digits, an optional floor-room separator with more
# digits, an optional space-suffix letter. "A101G", "101", "B208N", "2-114A", "2 114". Strict
# enough that prose ("Two Bed Unit") never matches — that distinction is the whole job here.
_ROOM_NUM = re.compile(r"^[A-Z]{0,2}[-\s]?\d{1,4}(?:[-\s]?\d{1,4})?[A-Z]{0,2}$", re.I)

# A UNIT number: the same, minus the space suffix. "A101" not "A101G".
_UNIT_NUM = re.compile(r"^([A-Z]{0,2})[-\s]?(\d{1,4})$", re.I)

# Prose that marks a row as a type rather than a place.
_TYPE_WORDS = ("typical", "representative", "typ.", "(typ)", "unit type", "similar")

# One instance, or a RANGE of them: "A101", "A101-A105", "A101–105", "101 to 105".
_RANGE = re.compile(
    r"^([A-Z]{0,2})[-\s]?(\d{1,4})\s*(?:[-–—]|to|thru|through)\s*([A-Z]{0,2})[-\s]?(\d{1,4})$", re.I)


def is_type_row(row: dict) -> bool:
    """Is this raw room row a UNIT TYPE rather than a room?

    A row is a type when its name says so ("typical", "representative") or when its number is
    not a room number at all ("Two Bed Unit"). Both signals matter: the 18-room Everett pass
    used prose numbers, the 185-room pass used a real instance range as the number AND said
    "representative units" in the name.
    """
    num = str(row.get("room_number") or row.get("number") or "").strip()
    name = str(row.get("name") or "").strip().lower()
    if any(w in name for w in _TYPE_WORDS):
        return True
    return bool(num) and not _ROOM_NUM.match(num)


def parse_instances(spec: str) -> list[str]:
    """Unit numbers from an instance spec, in document order, de-duplicated.

    `"A101-A105 / A201-A205"` → A101..A105, A201..A205
    `"A106 / A108 / A206 / A208"` → exactly those four
    `"Two Bed Unit"` → [] (prose names no instances; the caller reports the gap)

    A range only expands when both ends share a building letter and the count is sane — a
    hyphen in a name must never turn into four hundred rooms.
    """
    out: list[str] = []
    seen: set[str] = set()
    for part in re.split(r"[/,;&]| and ", str(spec or "")):
        p = part.strip()
        if not p:
            continue
        m = _RANGE.match(p)
        if m:
            b1, n1, b2, n2 = m.group(1).upper(), int(m.group(2)), m.group(3).upper(), int(m.group(4))
            if (b2 and b1 and b1 != b2) or n2 < n1 or (n2 - n1) > 200:
                continue                      # not a unit range we can trust
            for n in range(n1, n2 + 1):
                u = f"{b1}{n}"
                if u not in seen:
                    seen.add(u)
                    out.append(u)
            continue
        m2 = _UNIT_NUM.match(p)
        if m2:
            u = f"{m2.group(1).upper()}{int(m2.group(2))}"
            if u not in seen:
                seen.add(u)
                out.append(u)
    return out


def unit_of(room_number: str) -> str:
    """The unit a room belongs to: "A101G" → "A101". "" when it isn't a room number."""
    num = str(room_number or "").strip().upper().replace(" ", "").replace("-", "")
    m = re.match(r"^([A-Z]{0,2}\d{1,4})[A-Z]{0,2}$", num)
    return m.group(1) if m else ""


def suffix_of(room_number: str) -> str:
    """The space suffix within a unit: "A101G" → "G"."""
    num = str(room_number or "").strip().upper().replace(" ", "").replace("-", "")
    m = re.match(r"^[A-Z]{0,2}\d{1,4}([A-Z]{0,2})$", num)
    return m.group(1) if m else ""


def expand(rows: list[dict]) -> dict:
    """Split raw room rows into real rooms + unit types, and expand what the documents state.

    Returns {"rooms", "unit_types", "expanded", "notes"}:
      rooms      real rooms — the enumerated ones plus every room cloned from an exemplar unit
      unit_types [{name, instances, exemplar, member_count, expanded}] — one per type row
      expanded   how many rooms this produced that the extraction did not enumerate
      notes      what could NOT be derived, in words, for the caller to surface

    The clone rule: a type's instances each take the exemplar unit's member rooms, keeping the
    suffix and every finish tag, with the number rebuilt as instance+suffix. The exemplar is the
    enumerated unit whose member rooms best match the type (most members, first in document
    order) — an instance that IS the exemplar is skipped rather than duplicated.
    """
    real: list[dict] = []
    types: list[dict] = []
    for row in rows or []:
        (types if is_type_row(row) else real).append(row)

    # enumerated units → their member rooms, in document order
    members: dict[str, list[dict]] = {}
    for r in real:
        u = unit_of(r.get("room_number") or r.get("number") or "")
        if u:
            members.setdefault(u, []).append(r)

    notes: list[str] = []
    out_types: list[dict] = []
    added: list[dict] = []
    for t in types:
        name = str(t.get("name") or t.get("number") or "unit type").strip()
        # The NUMBER field alone carries the instance spec. The name must not be appended: it is
        # prose ("ONE BED UNIT TYPE (representative units)"), and gluing it on left a trailing
        # phrase on the last range so "A101-A105 / A201-A205" parsed as five instances instead of
        # ten — half the units silently missing. The name is a fallback only when the number
        # yields nothing, and its parentheticals are stripped first.
        num_field = str(t.get("room_number") or t.get("number") or "")
        instances = parse_instances(num_field)
        if not instances:
            instances = parse_instances(re.sub(r"\([^)]*\)", " ", name))
        # The exemplar to clone: an enumerated unit named among the instances is ideal. Failing
        # that, prefer one in the SAME building — cloning building B's units off building A's
        # exemplar assumes the unit types are drawn identically, which is usually true on an
        # apartment project and is still an assumption, so it gets said out loud.
        exemplar = next((u for u in instances if u in members), "")
        borrowed = ""
        if not exemplar and members:
            bldg = next((re.match(r"^([A-Z]{0,2})", u).group(1) for u in instances if u), "")
            same = [u for u in members if u.startswith(bldg)] if bldg else []
            pool = same or list(members)
            exemplar = max(pool, key=lambda u: (len(members[u]), -pool.index(u)))
            if bldg and not same:
                borrowed = bldg
        made = 0
        for u in instances:
            if u == exemplar or u in members:
                continue                       # already enumerated — never duplicate a room
            for m in members.get(exemplar, []):
                num = f"{u}{suffix_of(m.get('room_number') or m.get('number') or '')}"
                clone = {k: v for k, v in m.items() if k not in ("area_sf", "perimeter_lf", "wall_sf")}
                clone["room_number"] = num
                clone.pop("number", None)
                clone["derived_from"] = f"{exemplar}{suffix_of(m.get('room_number') or m.get('number') or '')}"
                clone["unit_type"] = name
                added.append(clone)
                made += 1
        out_types.append({
            "name": name, "instances": instances, "exemplar": exemplar,
            "member_count": len(members.get(exemplar, [])), "expanded": made,
            **({"exemplar_borrowed": True} if borrowed else {}),
        })
        # ANY borrowed exemplar is an assumption worth stating, and the dangerous one is
        # cross-TYPE, not cross-building: cloning a one-bed exemplar onto three-bed instances
        # gives each of them the one-bed's room set — one bath where the plans show two. The unit
        # COUNT is still right; the room set inside each unit is assumed. Say which unit it came
        # from so an estimator can check the one thing that actually needs checking.
        if made and exemplar not in instances:
            where = f" in building {borrowed}" if borrowed else ""
            notes.append(
                f'"{name}" ({len(instances)} unit(s){where}) took its room set from unit '
                f"{exemplar}, the only enumerated unit available — the unit COUNT is from the "
                f"documents, but the rooms inside each one are assumed. Verify the room count per "
                f"unit for this type (a larger unit typically has an extra bath and closets)")
        if not instances:
            notes.append(
                f'"{name}" is described as a typical/representative unit but the documents\' '
                f"instance list was not captured — its unit count is unknown, so its rooms are "
                f"NOT in the roster and its area is not counted")
        elif not members.get(exemplar):
            notes.append(
                f'"{name}" states {len(instances)} instance(s) but no unit was enumerated to '
                f"clone from — the rooms could not be derived")

    return {"rooms": real + added, "unit_types": out_types,
            "expanded": len(added), "notes": notes}
