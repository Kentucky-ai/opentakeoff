"""The plans part of the record: sheets, schedules, rows, rooms, codes, openings, hardware sets, notes, legends and
scope keys from the plan index (graph + graph.source_links, re-scoped) and the legend index.

`backend/reading/` is read, never edited: its source_links edges are re-scoped here, and every edge a rule drops is
counted by rule in the build report.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

from . import classify, sheets as sheetmeta
from .schema import (add_source, canonical, link_source, new_entity, new_link, printed, source as make_source)

_FALLBACK_ROOM_KEY = re.compile(r"^[A-Z]{0,2}\d{3,4}[A-Z]?$")
_AREA = re.compile(r"^\s*(\d[\d,]*(?:\.\d+)?)\s*(?:SF|S\.F\.|SQ\.?\s*FT\.?|FT2|FT²)\s*$", re.I)
TITLE_BLOCK_X = 0.88            # tags right of this on a sheet sit in the title-block strip


def _center(b):
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def _inside(box, region, pad=0.002) -> bool:
    return bool(box and region and len(box) == 4 and len(region) == 4 and region[0] - pad <= box[0]
                and region[1] - pad <= box[1] and box[2] <= region[2] + pad and box[3] <= region[3] + pad)


def _overlap(a, b) -> bool:
    return bool(a and b) and a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _union(boxes):
    boxes = [b for b in boxes if isinstance(b, (list, tuple)) and len(b) == 4]
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)] if boxes else None


class Part:
    """Entities and links under construction, with the build report's counters."""

    def __init__(self):
        self.entities: dict[str, dict] = {}
        self.links: dict[str, dict] = {}
        self.dropped = Counter()          # source_links (edge, target) pairs dropped, by rule
        self.dropped_edges = Counter()    # source_links edges with every target dropped, by first rule
        self.skipped = Counter()          # other observations not turned into entities, by reason
        self.kept = Counter()
        self.pending: dict[str, list] = defaultdict(list)

    def entity(self, kind, key, label="", **kw) -> dict:
        e = self.entities.get(f"{kind}:{key}")
        if e is None:
            e = new_entity(kind, key, label, **kw)
            self.entities[e["id"]] = e
        return e

    def link(self, frm, to, rel, method, confidence, src=None) -> dict | None:
        if not frm or not to or frm == to:
            return None
        lk = new_link(frm, to, rel, method, confidence, src)
        prior = self.links.get(lk["id"])
        if prior is None:
            self.links[lk["id"]] = lk
            return lk
        prior["confidence"] = max(prior["confidence"], lk["confidence"])
        return prior


# ── sheets ──────────────────────────────────────────────────────────────────


# ── schedules and rows ──────────────────────────────────────────────────────


def _shape(text) -> str:
    return re.sub(r"\d+", "9", re.sub(r"[A-Za-z]+", "A", " ".join(str(text).split())))


OVERFLOW_TIMES, OVERFLOW_MARGIN = 3.0, 0.08    # a cell this much wider than its column's median cell is not one


# ── schedules as the page's vector grid prints them ─────────────────────────


TOTAL_ROW = re.compile(r"^\s*(?:GRAND\s*)?TOTAL|\bTOTALS?\b", re.I)


def label_row(key, cells: dict) -> bool:
    """A row that is a label printed across merged cells ("TOTAL POWER DRAW FOR BOTH SYSTEMS" in every column but
    the value's), or a TOTAL line: a summary under the schedule, not one of its rows."""
    k = canonical(key)
    return bool(TOTAL_ROW.search(str(key or ""))) or (bool(k) and sum(1 for v in cells.values() if canonical(v) == k) >= 3)


# ── civil and site tables printed as aligned text (no ruled grid read) ───────


def _text_lines(items):
    """A page's text items grouped into rows (vertical overlap), each row's items left to right."""
    rows = []
    for it in sorted((it for it in items if isinstance(it, (list, tuple)) and len(it) >= 5 and str(it[0]).strip()
                      and float(it[4]) - float(it[2]) < 0.015),       # a rotated title-block line spans many rows
                     key=lambda r: (float(r[2]), float(r[1]))):
        t, x0, y0, x1, y1 = str(it[0]).strip(), float(it[1]), float(it[2]), float(it[3]), float(it[4])
        h = max(y1 - y0, 0.001)
        for row in rows[-8:]:
            if min(y1, row["y1"]) - max(y0, row["y0"]) > 0.5 * min(h, row["y1"] - row["y0"]):
                row["items"].append((t, x0, y0, x1, y1))
                row["y0"], row["y1"] = min(row["y0"], y0), max(row["y1"], y1)
                break
        else:
            rows.append({"items": [(t, x0, y0, x1, y1)], "y0": y0, "y1": y1})
    for row in rows:
        row["items"].sort(key=lambda i: i[1])
    return sorted(rows, key=lambda r: r["y0"])


# ── type grids: partition / wall type tags defined by small tables and tag lists ─────


_NUMBERED = re.compile(r"^\s*\(?(\d{1,2})[.)]\s+(\S.*)$")


def hw_key(value) -> str:
    """A hardware set number: "1.0", "01", "SET 1" and "HW-1" are set 1; "1.1" stays 1.1."""
    v = re.sub(r"^(?:HW|HDW|HDWR|SET|GROUP)[\s.#-]*", "", printed(value))
    v = re.sub(r"[^A-Z0-9.]", "", v).strip(".")
    m = re.fullmatch(r"0*(\d+)(?:\.0+)?", v)
    return m.group(1) if m else v


TYPE_KINDS = ("door_type", "frame_type")


def is_type_code(entity) -> bool:
    """A door or frame type read from a door schedule column: a schedule value, never a drawn tag's definition."""
    return (entity.get("facts") or {}).get("type_kind") in TYPE_KINDS


def _cell(row, pattern):
    for col, text in row["facts"]["cells"].items():
        if pattern.search(col):
            return col, text
    return None, ""


# ── rooms ───────────────────────────────────────────────────────────────────


# ── source_links, re-scoped ─────────────────────────────────────────────────

BARE = re.compile(r"^(?:\d+|[A-Z]{1,2})$")


def _owner(node, nodes, tables, part, notes):
    kind = node.get("kind")
    if kind == "cell":
        row = tables["row_by_src"].get(node.get("row_id") or "")
        return tables["row_owner"].get(row) or row
    if kind == "row":
        row = tables["row_by_src"].get(node["id"])
        return tables["row_owner"].get(row) or row
    if kind == "note":
        return notes.get(node["id"])
    if kind == "table":
        return tables["by_src"].get(node["id"])
    if kind == "reference" and node.get("table_id"):
        return tables["by_src"].get(node["table_id"])
    return f"sheet:{node.get('sheet')}" if node.get("sheet") else None


def _code_for(part, key, disc, printed_text, tables):
    """The code entity a drawn key names on a sheet of `disc` (a homonym by the sheet's discipline)."""
    if f"code:{key}" in part.entities:
        return part.entities[f"code:{key}"]
    homonyms = [e for k, e in part.entities.items() if k.startswith(f"code:{key}@") and not is_type_code(e)]
    if not homonyms:
        return None
    fitting = [e for e in homonyms if disc in sheetmeta.FAMILY_DISCIPLINES.get(e["facts"].get("family"), ())]
    return fitting[0] if len(fitting) == 1 else None


_ARCH = {"architectural", "interiors", ""}


def _undefined_code(text, key, disc, known_prefixes) -> bool:
    """A drawn mark with no definition is kept as a code (code_without_row / near_key) only when it reads as one in
    this discipline: its prefix is a finish family's on an architectural sheet, a schedule in the set uses its prefix
    for codes drawn in this discipline, or it is one letter from a defined code. Circuit numbers (A-10 on a lighting
    plan), elevation keys (K18) and keynote marks (D5) on other disciplines' sheets stay observations."""
    if not classify.code_like(text, set(k for k, d in known_prefixes.items() if disc in d)):
        return False
    if _FALLBACK_ROOM_KEY.match(key) and "-" not in str(text):
        return False     # A113: a room, detail or grid number far more often than a code
    p = classify.prefix(key)
    if p in known_prefixes.get("__defined__", set()) and re.fullmatch(r"[A-Z]+-\d+[A-Z]?", printed(text).replace(" ", "")) \
            and disc not in _ARCH:
        return False     # a fixture type with its circuit ("AE-30", "L-40D" on a lighting plan), not a code
    if disc in known_prefixes.get(p, set()):
        return True
    if disc in _ARCH and p in classify._PREFIX_INDEX and len(p) >= 2:
        return True
    from .schema import near_keys
    return disc in _ARCH and bool(near_keys(key, known_prefixes.get("__defined__", set())))


def _box_key(b) -> tuple:
    return tuple(round(float(v), 4) for v in b)


def _vertical_item(page, key, bbox):
    """The page's word box (upright, taller than wide) that prints `key` nearest the flat box, within 0.02."""
    cx, cy = _center(bbox)
    best = None
    for it in page.get("items") or []:
        if not isinstance(it, (list, tuple)) or len(it) < 5 or key not in canonical(it[0]):
            continue
        b = [float(v) for v in it[1:5]]
        if b[3] - b[1] <= b[2] - b[0]:
            continue
        d = abs(_center(b)[0] - cx) + abs(_center(b)[1] - cy)
        if d < 0.02 and (best is None or d < best[0]):
            best = (d, b)
    return best[1] if best else None


def _same_box(a, b) -> bool:
    """Two reads of one printed tag: their boxes overlap by more than half the smaller one."""
    if not a or not b:
        return False
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return False
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return small > 0 and w * h > 0.5 * small


def _tag(part, src, kept, nodes, tables, notes, info, rooms, known_prefixes, sheet_numbers, occurrences):
    sheet = src.get("sheet") or ""
    disc = info["discipline"].get(sheet, "")
    key = src.get("key") or canonical(src.get("text"))
    text = src.get("text") or ""
    bbox = src.get("bbox")
    in_table = src.get("location") == "table"
    owners = []
    for target in kept:
        tnode = nodes.get(target) or {}
        if tnode.get("kind") == "legend":
            legend_id = notes.get(target)
            existing = _code_for(part, key, disc, text, tables)
            why = _legend_defines(part, part.entities[legend_id], existing) if legend_id in part.entities else "no_legend"
            if why:
                # an X for any keynote, "T-4" printed alone: the legend defines nothing; a code a row defines stays drawn
                part.skipped[f"tag_legend_{why}"] += 1
                if existing is not None:
                    owners.append(existing["id"])
                continue
            code = existing or part.entity(
                "code", key, text, facts={"family": classify.family(key), "aliases": [], "plan_sheets": []})
            part.link(code["id"], legend_id, "defined_by", "exact_key" if canonical(tnode.get("code")) == key else "normalized_key",
                      0.9, link_source(tnode.get("sheet"), tnode.get("bbox"), tnode.get("code") or key))
            owners.append(code["id"])
            continue
        row_id = tables["row_by_src"].get(target)
        owner = tables["row_owner"].get(row_id)
        if owner and owner.startswith("code:") and "@" in owner:
            pick = _code_for(part, key, disc, text, tables)     # a homonym: the one whose family fits the sheet
            if pick is None:
                # lighting type A1 and air device A1, and "A1" printed on an architectural sheet (a view number):
                # neither family is drawn there, so the mark names neither
                part.dropped["homonym_off_discipline"] += 1
                continue
            owner = pick["id"]
        if owner:
            owners.append(owner)
    owners = list(dict.fromkeys(owners))
    if not owners:
        if in_table or not bbox or bbox[0] > TITLE_BLOCK_X or key in rooms["keys"] or key in sheet_numbers:
            part.skipped["tag_without_definition"] += 1
            return
        if not _undefined_code(text, key, disc, known_prefixes):
            part.skipped["tag_without_definition"] += 1
            return
        code = part.entity("code", key, printed(text), facts={"family": classify.family(key), "aliases": [], "plan_sheets": []})
        owners = [code["id"]]
        part.kept["undefined_code_tag"] += 1
    else:
        part.kept["tag_definition"] += 1
    if in_table:
        for o in owners:
            part.entities[o]["facts"]["table_mentions"] = int(part.entities[o]["facts"].get("table_mentions") or 0) + 1
        return
    if bbox and _box_key(bbox) in info.get("rotated_tags", {}).get(sheet, ()):
        # a tag printed turned 90 degrees ("PTL-2 ACCENT" up a wall) comes with a box laid flat beside the text: the
        # page's own word box for it, when the page has words; a tag the page does not print there is no tag
        page = info.get("pages", {}).get(sheet) or {}
        fixed = _vertical_item(page, key, bbox)
        if fixed is None and page.get("items"):
            part.skipped["rotated_tag_not_on_page"] += 1
            return
        bbox = fixed or bbox
    if bbox and any(o in owners and _same_box(b, bbox) for o, b in occurrences.get(sheet, [])):
        part.skipped["tag_read_twice"] += 1      # one printed tag, two reads (flat and turned): one occurrence
        return
    exact = printed(text).replace(" ", "")
    for o in owners:
        e = part.entities[o]
        printed_key = e["facts"].get("number") or e["facts"].get("mark") or e["label"].split(" ")[0]
        same = exact == printed(printed_key).replace(" ", "")
        if not same and printed(text) not in e["facts"].setdefault("aliases", []):
            e["facts"]["aliases"].append(printed(text))
        add_source(e, make_source(sheet, bbox, text, "drawn_tag"))
        plan_sheets = e["facts"].setdefault("plan_sheets", [])
        if sheet not in plan_sheets:
            plan_sheets.append(sheet)
        part.link(o, f"sheet:{sheet}", "shown_on", "exact_key" if same else "normalized_key",
                  1.0 / len(owners), link_source(sheet, bbox, text))
        occurrences[sheet].append((o, bbox))


# ── legends, callouts, finish plan stacks ───────────────────────────────────

_PLACEHOLDER_CODES = {"X", "XX", "XXX", "N", "NN", "NNN"}
_PLACEHOLDER_DESC = re.compile(r"\bSUBSCRIPT\b|\bKEYED\s+NOTES?\b|\bDETAIL\s+REFERENCE\b|\bREFERENCE\s+(?:TAG|SYMBOL|MARK)\b|"
                               r"\b(?:TAG|MARK|NUMBER|TYPE)\s+(?:INDICATOR|DESIGNATION)\b|\bINDICATES\b.*\b(?:NUMBER|TAG|MARK|ITEM)\b",
                               re.I)


def legend_code_issue(code_printed, description) -> str:
    """Why a legend's printed code defines no code: "subscript" (a lower-case switch subscript "a"), "placeholder" (an
    X that stands for any keynote or detail number, "SUBSCRIPT INDICATES ITEM CONTROLLED"), "no_description" (a code
    printed alone, "T-4 "); "" when the entry defines its code."""
    raw = str(code_printed or "").strip()
    key = canonical(raw)
    if not key:
        return "no_code"
    if re.search(r"[a-z]", raw) and not re.search(r"[A-Z]", raw):
        return "subscript"
    if key in _PLACEHOLDER_CODES or _PLACEHOLDER_DESC.search(str(description or "")):
        return "placeholder"
    rest = canonical(str(description or "").replace(raw, "", 1))
    if len(rest) < 3:
        return "no_description"
    return ""


def _row_defined(part) -> set:
    if getattr(part, "_row_defined", None) is None:
        part._row_defined = {lk["from"] for lk in part.links.values() if lk["rel"] == "defined_by" and lk["to"].startswith("row:")}
    return part._row_defined


def _legend_defines(part, lg, code) -> str:
    """'' when the legend entry `lg` may define `code`; else the reason it may not (legend_code_issue, or a bare
    letter/number legend code whose code a schedule row already defines: "C" CLOCK RECEPTACLE is not lighting type C)."""
    f = lg.get("facts") or {}
    why = legend_code_issue(f.get("code"), f.get("description"))
    if why == "no_description" and ((f.get("swatch") or {}).get("signature") or {}).get("type"):
        why = ""        # a hatch swatch beside its code (A161A: CPT-2 and its carpet hatch) is the code's definition
    if why:
        return why
    if code is not None and BARE.match(canonical(f.get("code"))) and code["id"] in _row_defined(part):
        return "bare_code_defined_by_a_schedule_row"
    return ""


def legend_code(code_printed) -> str:
    """A legend code read twice over its symbol ("FAA FAA", "DN DN") is the code once."""
    raw = " ".join(str(code_printed or "").split())
    half = raw.split(" ")
    if len(half) % 2 == 0 and len(half) >= 2 and half[: len(half) // 2] == half[len(half) // 2:]:
        return " ".join(half[: len(half) // 2])
    return raw


def _callouts(part, graph, info):
    missing = defaultdict(lambda: {"count": 0, "source": None})
    for c in graph.get("callouts") or []:
        host, target = c.get("sheet") or "", str(c.get("target_sheet") or "")
        text = f"{c.get('detail') or ''}/{target}"
        if c.get("example"):
            part.skipped["callout_legend_example"] += 1
            continue
        if c.get("same_sheet"):
            part.skipped["callout_same_sheet"] += 1      # the view title under the detail itself: not a reference
            continue
        if "resolved" in c:
            # the graph resolved it against the set's sheet numbers (A1): target_key is the sheet that carries it
            if c.get("resolved") and c.get("target_key"):
                part.link(f"sheet:{host}", f"sheet:{c['target_key']}", "references", "printed_reference", 0.95,
                          link_source(host, c.get("bbox"), text))
                part.kept["callout_resolved"] += 1
                continue
            slot = missing[(host, target)]
            slot["count"] += 1
            slot["source"] = slot["source"] or link_source(host, c.get("bbox"), text)
            continue
        hits = info["by_number"].get(canonical(target), [])
        if len(hits) == 1:
            part.link(f"sheet:{host}", f"sheet:{hits[0]}", "references", "printed_reference", 0.95, link_source(host, c.get("bbox"), text))
            continue
        if len(hits) > 1:
            for h in hits:
                part.link(f"sheet:{host}", f"sheet:{h}", "references", "printed_reference", 1.0 / len(hits), link_source(host, c.get("bbox"), text))
            continue
        slot = missing[(host, target)]
        slot["count"] += 1
        slot["source"] = slot["source"] or link_source(host, c.get("bbox"), text)
    for (host, target), slot in missing.items():
        near = [f"sheet:{k}" for number, keys in info["by_number"].items() for k in keys
                if number.startswith(canonical(target)) and 0 < len(number) - len(canonical(target)) <= 2]
        part.pending["callouts_missing"].append({"host": f"sheet:{host}", "target": target, "count": slot["count"],
                                                 "source": slot["source"], "candidates": near[:5]})


# ── electrical service: panel headers and one-line / riser diagram text ─────

_PANEL_TITLE = re.compile(r"^\s*(?:(?:NEW|EXISTING|\(E\)|\(N\))\s+)?(?:(?:DISTRIB(?:UTION|\.)?\s+|MAIN\s+|BRANCH\s+)?PANEL(?:BOARD)?|"
                          r"SWITCHBOARD|SWBD|MAIN\s+DISTRIBUTION\s+PANEL|MDP|MSB|MCC)\s*[:#]?\s*['\"]?([A-Z0-9][A-Z0-9().\-/]{0,10}?)['\"]?"
                          r"(?:\s+(?:SCHEDULE|\(EXISTING\)|\(NEW\)|\(E\)))?\s*$", re.I)


STACK_GAP = 0.012               # and boxes following one another with at most this vertical gap


def _rect_gap(a, b) -> float:
    dx = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0.0, max(a[1], b[1]) - min(a[3], b[3]))
    return (dx * dx + dy * dy) ** 0.5


LEADER_NEAR_PT = 12.0           # a leader starts this close to the stack's printed codes (its frame and a gap)
LEADER_MIN_PT = 40.0            # and runs a straight diagonal at least this long (door leaves and arcs run shorter)
LEADER_SHOULDER_PT = 40.0       # or, after at most this much horizontal or vertical shoulder,
LEADER_AFTER_SHOULDER_PT = 20.0  # a diagonal at least this long
LEADER_MID_PT = 18.0            # leaving the stack's side about its middle (a wall or a door leaf touches it anywhere)


def _stack_leaders(project_dir, sheet, boxes, ink=None) -> dict:
    """{stack box key: [x, y] or False}: where a dark straight leader line running away from each stack ends
    (normalized), or False when none does (Office Building A161A: the REF-ELEV / PBT-1 / PTF-1 callouts printed inside office
    A105 point at the restrooms beside it). A stack with a leader describes the area the leader points at, never the
    room it is printed in. {} when the sheet's linework cannot be read (no source PDF): nothing is vetoed then."""
    if not boxes or not project_dir:
        return {}
    try:
        import numpy as np
        if ink is None:
            from . import regions
            ink = regions.read_ink(project_dir, sheet)
        if ink is None:
            return {}
    except Exception:   # noqa: BLE001 - a linework read is evidence when it works, never a failure of the record
        return {}
    W, H = ink.W, ink.H
    dark = (ink.lum <= 80) & ((ink.flags & 1) == 0) & (ink.len > 2)
    idx = np.nonzero(dark)[0]
    S = ink.segs[idx]
    out = {}

    def axis(a):
        return min(a % 90, 90 - a % 90) < 8

    for box in boxes:
        x0, y0 = box[0] * W - LEADER_NEAR_PT, box[1] * H - LEADER_NEAR_PT
        x1, y1 = box[2] * W + LEADER_NEAR_PT, box[3] * H + LEADER_NEAR_PT
        near = lambda x, y: x0 <= x <= x1 and y0 <= y <= y1   # noqa: E731
        mid = (box[1] + box[3]) / 2 * H
        found = False
        cand = np.nonzero(((S[:, 0] >= x0) & (S[:, 0] <= x1) & (S[:, 1] >= y0) & (S[:, 1] <= y1))
                          | ((S[:, 2] >= x0) & (S[:, 2] <= x1) & (S[:, 3] >= y0) & (S[:, 3] <= y1)))[0]
        for k in cand:
            ax, ay, bx, by = (float(v) for v in S[k])
            for px, py, qx, qy in ((ax, ay, bx, by), (bx, by, ax, ay)):
                if not near(px, py) or near(qx, qy) or abs(py - mid) > LEADER_MID_PT:
                    continue
                length = math.hypot(qx - px, qy - py)
                ang = math.degrees(math.atan2(qy - py, qx - px)) % 180
                if not axis(ang):
                    found = [round(qx / W, 5), round(qy / H, 5)] if length >= LEADER_MIN_PT else False
                elif length <= LEADER_SHOULDER_PT:
                    d = np.minimum(np.hypot(S[:, 0] - qx, S[:, 1] - qy), np.hypot(S[:, 2] - qx, S[:, 3] - qy))
                    for j in np.nonzero(d < 1.5)[0]:
                        if j == k:
                            continue
                        a2 = math.degrees(math.atan2(S[j, 3] - S[j, 1], S[j, 2] - S[j, 0])) % 180
                        if not axis(a2) and math.hypot(S[j, 2] - S[j, 0], S[j, 3] - S[j, 1]) >= LEADER_AFTER_SHOULDER_PT:
                            # the diagonal's far end (from the shoulder) is where the leader points
                            far = ((S[j, 2], S[j, 3]) if math.hypot(S[j, 2] - qx, S[j, 3] - qy) > math.hypot(S[j, 0] - qx, S[j, 1] - qy)
                                   else (S[j, 0], S[j, 1]))
                            found = [round(float(far[0]) / W, 5), round(float(far[1]) / H, 5)]
                            break
                break
            if found:
                break
        out[_box_key(box)] = found
    return out


_FLOOR_WORDS = re.compile(r"CARPET|\bTILE\b|VINYL|\bFLOOR|\bLVT\b|\bVCT\b|TERRAZZO|PLANK|\bSHEET\b|RESILIENT|EPOXY|"
                          r"POLISHED|CONCRETE", re.I)


_DESC_COL = re.compile(r"DESCRIPTION|\bNAME\b|\bITEM\b|\bFIXTURE\b", re.I)


