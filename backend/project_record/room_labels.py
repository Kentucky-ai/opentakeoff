"""Item labels printed in a room on its plans (2026-10-28): "DROP DOWN BATTING CAGES (4)", "SAND PIT WITH COVER",
"BASE CABINETS AND COUNTERTOP", a fixture or equipment mark, so a room's answer carries what its plans print inside it
and not only its finishes, doors and notes.

Every plan sheet that prints room tags is read for its text blocks (the same phrases and blocks the detail reader
uses). A block that is a room tag or room name, a dimension, a sheet or detail reference, a door / room number, a
general note or legend paragraph, a schedule, a view title or title-block text is no label and is skipped. Each label
left is placed in a room, deterministically, by the first rule that decides it:

  1. room outline: the sheet's own linework (regions.py) puts the label in a closed region that holds exactly one
     room's tag (the composer also accepts a measured area outline drawn on the canvas, derive._printed_in_rooms). A
     region holding several rooms' tags decides nothing, and the label is left unassigned.
  2. nearest room tag (walls not traced): where no region decides (no linework, or the label sits in an untagged
     piece of the room), the label goes to the room whose tag is nearest it (Voronoi over the sheet's room tags), only
     when all of these hold:
       - the gap from the label's box to that tag is at most NEAREST_TAG_MAX of the page (0.10: about 3.6 in on a
         36 in sheet, about 29 ft at 1/8" = 1'-0"), so a label far from every tag stays unassigned;
       - the gap is at most NEAR_SHARE (0.6) of the gap from that room's tag to the next room's tag on the sheet: the
         wall between two rooms usually sits about halfway between their tags, so a label well past halfway towards a
         small room's neighbour is not claimed for it;
       - it is clearly nearer than the second-nearest room's tag (at most RATIO = 0.6 of that gap).
     Otherwise the label is left unassigned. A nearest-tag placement is a lead to check on the plan, never verified
     containment, and the answer says so.

Code tags drawn on a plan (a fixture or equipment mark) that no located_in link already ties to a room are placed by
the same rules. Nothing here makes a located_in link: the placements are carried as room facts (printed_in_room) with
their method and confidence, and the plans part hands the candidates to the composer as pending["room_labels"].
"""
from __future__ import annotations

import re
from collections import defaultdict

from .schema import canonical

NEAREST_TAG_MAX = 0.10      # normalized page units, edge-to-edge gap from the label's box to the room tag's box
NEAR_SHARE = 0.6            # share of the gap from the room's tag to the next room's tag a label may sit within
RATIO = 0.6                 # the nearest tag's gap must be at most this share of the second-nearest room's
CANDIDATE_MAX = 0.3         # a label farther than this from every tag is not even handed on (no rule can place it)
MAX_LABELS_PER_SHEET = 200
MAX_LINEWORK_SHEETS = 30    # sheets whose linework is read for rule 1 (most room tags first); others use rule 2 only
MAX_PER_ROOM = 30
MAX_LABEL_CHARS = 200

OUTLINE = "room outline"
NEAREST = "nearest room tag (walls not traced)"

_NUMBER_ONLY = re.compile(r"^(?:[A-Z]{0,3}[-.]?\d{1,4}[A-Z]{0,2}\s*)+$")       # door / room / key numbers: A124B A123A
_DETAIL_BUBBLE = re.compile(r"^\s*\d{1,2}[A-Z]?\s+[A-Z]{1,3}[-.]?\d{1,3}(?:\.\d{1,2})?[A-Z]?\s*$")
_NUMBERED_NOTE = re.compile(r"^\s*\(?\d{1,2}[.)]\s")
_NOTE_HEADING = re.compile(r"\b(?:GENERAL|KEYED|SHEET|PLAN|DEMOLITION|CONSTRUCTION)\s+NOTES?\b|\bNOTES?\s*:|"
                           r"\bLEGEND\b|\bABBREVIATIONS\b|\bSCHEDULE\b|\bKEY\s*PLAN\b|\bNORTH\b\s*$", re.I)
# a space's own tag printed as a name over a number ("STAIR A002", "ELEV AEV1", "MEN 203"), a stair's DN / UP arrow text
_SPACE_TAG = re.compile(r"^(?:(?:DN|UP|\d{1,2})\s+)?([A-Z][A-Z .&/'-]{1,30}?)\s+[A-Z]{0,4}\d{1,4}[A-Z]?$")
_SPACE_WORDS = {"STAIR", "STAIRS", "STAIRWAY", "ELEV", "ELEVATOR", "SHAFT", "CHASE", "DN", "UP", "RAMP"}
# note prose (a sentence of a general note that did not join its paragraph), not an item's label
_PROSE = re.compile(r"\b(?:SHALL|SHOULD|WILL|BEEN|ARE|IS|IF|UNLESS|WHERE)\b")
# scope annotations: the scope keys and hatches carry them, never a room's item
_SCOPE = re.compile(r"\bNOT\s+IN\s+(?:THE\s+)?(?:PROJECT\s+)?(?:SCOPE|CONTRACT)\b|\bN\.?\s?I\.?\s?C\.?\b|\bBY\s+OTHERS\b", re.I)
_TITLE_BLOCK_WORDS = re.compile(r"\bPROJECT\s+(?:NO|NUMBER|TITLE)\b|\bDRAWN\s+BY\b|\bCHECKED\s+BY\b|\bISSUE\s+DATE\b|"
                                r"\bSHEET\s+(?:NO|NUMBER|TITLE)\b|\bCOPYRIGHT\b|\bREVISIONS?\b|\bSEAL\b|\bCONSULTANTS?\b",
                                re.I)


def _rect_gap(a, b) -> float:
    dx = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0.0, max(a[1], b[1]) - min(a[3], b[3]))
    return (dx * dx + dy * dy) ** 0.5


def _overlap(a, b) -> bool:
    return bool(a) and bool(b) and a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def is_label(text: str, bbox, *, room_names=frozenset(), room_keys=frozenset(), sheet_numbers=frozenset(),
             tag_boxes=(), skip_boxes=(), room_words=frozenset()) -> bool:
    """Whether a printed block is an item label (not a room tag or name, a dimension, a reference, a note or title).
    room_names: canonical room names; room_words: the words of the room names."""
    from . import details
    t = " ".join(str(text or "").split())
    up = t.upper()
    if len(t) < 5 or len(t) > MAX_LABEL_CHARS or not re.search(r"[A-Z]{3,}", up):
        return False
    # room_names hold canonical names (letters and digits only): "MULTI - PURPOSE" is the room MULTI PURPOSE
    if canonical(t) in room_names:
        return False
    # a room tag: its name and number together ("MEN'S TOILET A128"), or the number with nothing else
    rest = " ".join(w for w in t.split() if canonical(w) not in room_keys)
    if not canonical(rest) or canonical(rest) in room_names:
        return False
    # a room's name with its tag's marks around it ("COLLABORATIVE WORKSTATIONS/ L", "42b A BOARDROOM"): nothing of
    # three letters is left once the room-name words are taken out
    left = [w for w in re.findall(r"[A-Z0-9]+", up) if w not in room_words]
    if not any(len(re.sub(r"[^A-Z]", "", w)) >= 3 for w in left):
        return False
    m = _SPACE_TAG.match(up)
    if m and set(re.findall(r"[A-Z]+", m.group(1))) <= (room_words | _SPACE_WORDS):
        return False            # another space's tag (a stair, an elevator, a room the record has no entity for)
    if _NUMBER_ONLY.match(up) or _DETAIL_BUBBLE.match(up) or _NUMBERED_NOTE.match(t):
        return False
    bare = re.sub(r"\s*\b(?:TYP(?:ICAL)?|SIM(?:ILAR)?|EQ|U\.?N\.?O)\b\.?", " ", t, flags=re.I).strip()
    if not bare or details._DIMENSION.match(bare) or details._LEVEL_MARK.search(t) or details._REF_ONLY.match(t) \
            or details._SCALE.match(t) or details._SHEET_NO.match(t) or details._HEADING.search(t):
        return False
    if _NOTE_HEADING.search(t) or _TITLE_BLOCK_WORDS.search(t) or _PROSE.search(up) or _SCOPE.search(t) \
            or re.search(r"\bNOTES?\b", up):
        return False
    # a sheet reference ("SEE A5.1", "ZONE 'A' A1.1A"): a token that is a sheet number of the set
    if any(canonical(w) in sheet_numbers for w in re.findall(r"[A-Z]{1,3}[-.]?\d{1,3}(?:\.\d{1,2})?[A-Z]?", t.upper())):
        return False
    if bbox[0] > details.TITLE_BLOCK_X:
        return False
    if bbox[3] - bbox[1] > 2.5 * (bbox[2] - bbox[0]) and len(t) > 6:
        return False            # rotated text: a margin note, a sheet border label
    if any(_overlap(bbox, b) for b in tag_boxes) or any(_overlap(bbox, b) for b in skip_boxes):
        return False
    return True


def sheet_labels(page, *, room_names=frozenset(), room_keys=frozenset(), sheet_numbers=frozenset(), tag_boxes=(),
                 skip_boxes=(), room_words=frozenset()) -> list[dict]:
    """A plan page's item labels: [{text, bbox}] (text blocks over the page, view titles and scales left out)."""
    from . import details
    rows = details.phrases(details._items(page))
    titles = [v["bbox"] for v in details.views(rows)] + [list(r[1:]) for r in rows if details._SCALE.match(r[0])]
    bls = details.blocks([r for r in rows if not any(_overlap(r[1:], tb) for tb in titles)])
    out = []
    for b in bls:
        if len(b["lines"]) > 6 or max(len(x) for x in b["lines"]) > 90:
            continue            # a paragraph: a general note, a legend entry, a spec excerpt
        if is_label(b["text"], b["bbox"], room_names=room_names, room_keys=room_keys, sheet_numbers=sheet_numbers,
                    tag_boxes=tag_boxes, skip_boxes=skip_boxes, room_words=room_words):
            out.append({"text": b["text"], "bbox": [round(x, 4) for x in b["bbox"]]})
    return out


def tag_spacing(tags) -> dict:
    """{room key: gap from its tag(s) to the nearest other room's tag on the sheet} (missing: the sheet's only room)."""
    by_room = defaultdict(list)
    for key, b in tags:
        if b:
            by_room[key].append(b)
    out = {}
    for k, boxes in by_room.items():
        gaps = [_rect_gap(a, b) for o, obs in by_room.items() if o != k for a in boxes for b in obs]
        if gaps:
            out[k] = min(gaps)
    return out


def nearest_tag(bbox, tags, spacing=None) -> dict:
    """Rule 2 for one label: {key, gap, second} when the nearest room tag decides it, else {key: None, why}."""
    by_room = defaultdict(list)
    for key, b in tags:
        if b:
            by_room[key].append(b)
    if not by_room:
        return {"key": None, "why": "no room tag on the sheet"}
    d = sorted((min(_rect_gap(bbox, b) for b in boxes), k) for k, boxes in by_room.items())
    d1, k1 = d[0]
    d2 = d[1][0] if len(d) > 1 else None
    spacing = tag_spacing(tags) if spacing is None else spacing
    bound = min(NEAREST_TAG_MAX, NEAR_SHARE * spacing[k1]) if k1 in spacing else NEAREST_TAG_MAX
    if d1 > bound:
        return {"key": None, "why": "too far from every room tag", "gap": round(d1, 4)}
    if d2 is not None and d1 > RATIO * d2:
        return {"key": None, "why": "two room tags about as near", "gap": round(d1, 4)}
    return {"key": k1, "gap": round(d1, 4), "second": round(d2, 4) if d2 is not None else None}


def region_verdict(R, bbox) -> tuple[str, object]:
    """Rule 1 for one label: ("one", key) in a region holding one room's tag, ("several", keys) in one holding more,
    ("none", None) when the linework decides nothing (no region, or a region holding no tag)."""
    if R is None:
        return "none", None
    try:
        got = R.locate((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2)
    except Exception:   # noqa: BLE001 - linework is evidence when it reads
        return "none", None
    keys = (got or {}).get("keys") or set()
    if len(keys) == 1:
        return "one", next(iter(keys))
    if len(keys) > 1:
        return "several", sorted(keys)
    return "none", None


def _plan_sheet(sheet: dict | None) -> bool:
    """A sheet whose labels describe rooms: a plan, or a sheet the inventory types as nothing. A sheet typed only as
    sections, elevations, details or schedules prints room tags beside assembly callouts, which are not room items."""
    if not sheet:
        return True
    types = (sheet.get("facts") or {}).get("plan_types") or []
    if not types or any(t.endswith("plan") for t in types):
        return True
    return bool(re.search(r"\bPLANS?\b", str(sheet.get("label") or ""), re.I))


def build(part, info, rooms, tables) -> None:
    """pending["room_labels"]: every label (and unplaced code tag) printed on a sheet with room tags, with what the
    linework and the nearest room tag say of its room; the composer decides (derive._printed_in_rooms)."""
    positions = (rooms or {}).get("positions") or {}
    pages = info.get("pages") or {}
    pdir = info.get("project_dir")
    if not positions:
        return
    from .classify import FINISH_FAMILIES
    room_names, room_keys, room_words = set(), set(), set()
    for e in part.entities.values():
        if e["kind"] != "room":
            continue
        room_keys.add(canonical(e["key"].split("@")[0]))
        for n in [e["facts"].get("name"), *((e["facts"].get("names") or {}).keys())]:
            if n and canonical(n):
                room_names.add(canonical(n))
                room_words.update(re.findall(r"[A-Z0-9]+", str(n).upper()))
    # a finish plan's codes and callouts are the finish-plan reader's (stacks, hatches, outlines; never by nearness)
    finish_sheets = set(info.get("finish_plan") or ())
    sheet_numbers = {k for k in (info.get("by_number") or {}) if k}
    skip = defaultdict(list)
    for e in part.entities.values():
        if e["kind"] in ("legend", "note", "scope_key", "abbreviation", "schedule", "row"):
            for s in e.get("sources") or []:
                b = s.get("bbox_norm")
                if s.get("sheet_id") and b and (b[2] - b[0]) * (b[3] - b[1]) > 0.0004 and s.get("via") != "drawn_tag":
                    skip[s["sheet_id"]].append(b)
    for sheet, regs in ((tables or {}).get("regions") or {}).items():
        skip[sheet] += [r for r in regs if r and len(r) == 4]
    # code tags drawn on a plan that no located_in already ties to a room
    tied = {lk["from"] for lk in part.links.values() if lk["rel"] == "located_in"}
    codes = defaultdict(list)
    for e in part.entities.values():
        if e["kind"] != "code" or e["id"] in tied or e["facts"].get("family") in FINISH_FAMILIES | {"other"}:
            continue
        for s in e.get("sources") or []:
            if s.get("via") == "drawn_tag" and s.get("bbox_norm") and positions.get(s.get("sheet_id")):
                codes[s["sheet_id"]].append((e, s["bbox_norm"]))
    from . import regions as regions_mod
    order = sorted(positions, key=lambda s: -len(positions[s]))
    linework = set(order[:MAX_LINEWORK_SHEETS])
    out = []
    for sheet in order:
        tags = [(k, b) for k, b in positions[sheet] if b]
        page = pages.get(sheet)
        if not tags or not page or sheet in finish_sheets or not _plan_sheet(part.entities.get(f"sheet:{sheet}")):
            continue
        try:
            labels = sheet_labels(page, room_names=frozenset(room_names), room_keys=frozenset(room_keys),
                                  sheet_numbers=frozenset(sheet_numbers), tag_boxes=[b for _, b in tags],
                                  skip_boxes=skip.get(sheet, []), room_words=frozenset(room_words))
        except Exception:   # noqa: BLE001 - one unreadable page never fails the plans part
            part.skipped["room_labels_page_unreadable"] += 1
            continue
        items = [{"kind": "label", **x} for x in labels]
        items += [{"kind": "code tag", "text": e["label"], "code": e["id"], "bbox": [round(x, 4) for x in b]}
                  for e, b in codes.get(sheet, [])]
        items = [x for x in items if min(_rect_gap(x["bbox"], b) for _, b in tags) <= CANDIDATE_MAX][:MAX_LABELS_PER_SHEET]
        if not items:
            continue
        R = None
        if pdir and sheet in linework:
            ink = regions_mod.read_ink(pdir, sheet)
            if ink is not None:
                try:
                    R = regions_mod.build(ink, [it[1:5] for it in page.get("items") or []
                                                if isinstance(it, (list, tuple)) and len(it) >= 5])
                    if R is not None:
                        R.set_tags(tags)
                except Exception:   # noqa: BLE001
                    R = None
        spacing = tag_spacing(tags)
        for x in items:
            verdict, key = region_verdict(R, x["bbox"])
            near = nearest_tag(x["bbox"], tags, spacing)
            out.append([sheet, x["kind"], x["text"], x["bbox"], x.get("code") or "", verdict,
                        key if verdict == "one" else (key or []) if verdict == "several" else None,
                        near.get("key"), near.get("gap"), bool(R is not None)])
            part.kept["room_label_candidate"] += 1
    part.pending["room_labels"] = out
