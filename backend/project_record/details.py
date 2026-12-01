"""Details, sections and assemblies as printed (2026-10-28): every titled view of a sheet (a wall section, a roof or
canopy detail, a floor / ceiling section, a sign type, a transition strip, an accessory mounting detail) with the
callout text printed inside it, tied to the items it names before any model sees a question.

A view is found by its printed title: the title line with the scale printed under it ("1  WALL SECTION @ STAIR" over
"SCALE: 3/4" = 1'-0""), or a title beside its detail number bubble ("H-3  ALUM FRAME HEAD @ EXT. STAIR DOOR"). Its
callouts are the sheet's text blocks (lines stacked on one left or right edge) above the title and nearer to it than to
any other title of that row of views. Each callout keeps its sheet, box and text, so an answer quotes it with its source.

    detail entity    detail:<sheet>:<n>    a titled view and its callouts (facts.callouts in printed order)
    assembly entity  assembly:<sheet>:<n>  a view whose title names a construction (wall / roof / canopy / floor /
                                           ceiling / foundation / parapet section or detail): facts.layers are its
                                           printed callouts in printed order (top to bottom, left to right)

Links: shown_on its sheet; `references` from every sheet that prints a callout bubble to it (n/<its sheet>) and from the
view to every code, wall / roof type mark and keynote its title or callouts name; a code its title names
(SIGN TYPE A, TRANSITION STRIP TS-1) is `defined_by` the view. Nothing is read from linework: a layer drawn but not
labelled is not in the record, and an answer says only what is printed.
"""
from __future__ import annotations

import re
from collections import defaultdict

from .schema import add_source, canonical, digest, link_source, printed, source as make_source

# ── what a title names ──────────────────────────────────────────────────────

ASSEMBLY_KINDS = (
    ("canopy", re.compile(r"\bCANOP(?:Y|IES)\b|\bAWNINGS?\b|\bPORTE\s+COCHERE\b|\bCOVERED\s+(?:ENTRY|WALK)", re.I)),
    ("parapet", re.compile(r"\bPARAPETS?\b|\bCOPING\b", re.I)),
    ("roof", re.compile(r"\bROOF(?:ING)?\b|\bEAVES?\b|\bRIDGE\b|\bGUTTERS?\b|\bRAKE\b|\bCRICKET\b|\bSKYLIGHTS?\b", re.I)),
    ("wall", re.compile(r"\bWALL\s+(?:SECTIONS?|DETAILS?|ASSEMBL(?:Y|IES)|TYPES?|CONSTRUCTION)\b|\bWALLS?\b.*\b(?:SECTION|DETAIL)S?\b|"
                        r"\bEXTERIOR\s+WALLS?\b|\bVENEER\b|\bCAVITY\s+WALL\b|\bPARTITION\s+(?:TYPES?|DETAILS?|SECTIONS?)\b|"
                        r"\bCURTAIN\s*WALL\b|\bSTOREFRONT\b|\bPANEL\s+(?:SYSTEM|DETAIL|SECTION)|"
                        r"\bHEAD\s+(?:TO|AT|ABOVE|@)\s+(?:THE\s+)?(?:DECK|STRUCTURE|CEILING)", re.I)),
    ("ceiling", re.compile(r"\bCEILINGS?\b|\bSOFFITS?\b|\bBULKHEADS?\b", re.I)),
    ("floor", re.compile(r"\bFLOOR\s+(?:SECTION|ASSEMBLY|DETAIL|CONSTRUCTION)|\bSLAB\b.*\b(?:SECTION|DETAIL|EDGE)S?\b|"
                         r"\bFLOOR/CEILING\b|\bSTOOP\b|\bBALCONY\b", re.I)),
    ("foundation", re.compile(r"\bFOOTINGS?\b|\bFTG\b|\bFOUNDATIONS?\b|\bGRADE\s+BEAM\b|\bSTEM\s+WALL\b", re.I)),
    ("stair", re.compile(r"\bSTAIRS?\s+(?:SECTION|DETAIL)S?\b|\bRAILING\s+DETAIL", re.I)),
    ("section", re.compile(r"\b(?:BUILDING|LONGITUDINAL|CROSS|TRANSVERSE)\s+SECTIONS?\b|\bSECTION\s+(?:THRU|THROUGH|AT|@)\b", re.I)),
)
# a construction the title names in other words: "TURF TO CONCRETE" is a floor transition, not an assembly section
_NOT_ASSEMBLY = re.compile(r"\bELEVATIONS?\b|\bPLAN\b(?!\s+(?:SECTION|DETAIL))|\bSCHEDULE\b|\bLEGEND\b|\bDIAGRAM\b|\bRISER\b|"
                           r"\bTITLE\b|\bKEY\s*PLAN\b", re.I)
_SCALE = re.compile(r"^\s*(?:SCALE\s*(?:[:=]|\s\d|\s*$)|N\.?\s?T\.?\s?S\.?\s*$|NOT\s+TO\s+SCALE\b|NO\s+SCALE\s*$|NONE\s*$|\d+(?:\s\d+)?(?:/\d+)?\"\s*=\s*1'?\s*-?\s*0\"?\s*$|\d+(?:\s\d+)?/\d+\"?\s*=\s*1'?\s*-?\s*0\"?\s*$)", re.I)
# a detail's printed number in its bubble: 1, 12, A, A3, H-3, J-12, S-1, 3A
_DETAIL_NO = re.compile(r"^\s*(?:\d{1,2}[A-Z]?|[A-Z]{1,2}-?\d{1,2}[A-Z]?|[A-Z])\s*\.?\s*$")
_SHEET_NO = re.compile(r"^\s*[A-Z]{1,3}[-.]?\d{1,3}(?:\.\d{1,2})?[A-Z]?\s*$")
_EXAMPLE_TITLE = re.compile(r"^\s*(?:DETAIL|SECTION|ELEVATION|VIEW|DRAWING|SHEET|PLAN)\s+(?:TITLE|NAME|NUMBER)\b", re.I)
# a block that is not a callout: dimensions, elevation markers, grid bubbles, sheet refs, "SIM.", "TYP."
_DIMENSION = re.compile(r"^[\d\s'\"\-/.±+@xX()]+$")
_LEVEL_MARK = re.compile(r"\bEL\.?\s*=|\bELEV\.?\s*=|^\s*(?:T/O|B/O|TOP\s+OF|BOTTOM\s+OF)\b.*\d'", re.I)
_REF_ONLY = re.compile(r"^\s*(?:SIM(?:ILAR)?\.?|TYP(?:ICAL)?\.?|OPP(?:OSITE)?\.?|EQ\.?|U\.?N\.?O\.?|UP|DN|N|NORTH)\s*$", re.I)
_KEYNOTE_TOKEN = re.compile(r"^\s*(\d{1,3}[A-Z]?|\d{2}\s?\d{2}\s?\d{2}(?:\.[A-Z0-9]{1,3})?)\s*$")
# a mark printed with a hyphen, a space before or around the hyphen, or none (ACT-1, ACT -1, EUH 1, EUH1); not a
# number continued by another (A-1-1 is not A-1)
_CODE_IN = re.compile(r"(?<![A-Z0-9-])([A-Z]{1,5}(?:\s?[-\u2013]\s?|\s)?\d{1,3}[A-Z]?)(?![A-Z0-9]|\s?-\s?\d)")
_TYPE_IN = re.compile(r"\b(?:WALL|PARTITION|ROOF|FLOOR|CEILING|SIGN|PANEL|ASSEMBLY|DETAIL|CANOPY)\s+TYPE\s+['\"]?([A-Z0-9]{1,4}(?:-?[A-Z0-9]{1,3})?)['\"]?",
                      re.I)

_HEADING = re.compile(r"\b(?:LEGEND|NOTES|SCHEDULE|ABBREVIATIONS|SYMBOLS)\s*:?\s*$", re.I)
_LIST_ITEM = re.compile(r"^\s*\(?\d{1,2}[.)]?\s+[A-Z(]")

MAX_VIEWS_PER_SHEET = 60
MAX_CALLOUTS = 60
TITLE_BLOCK_X = 0.88


def assembly_kinds(title: str) -> list[str]:
    """Every construction a view's title names, in the order the title names them ("WALL SECTION AT END RAKE": wall,
    roof); [] for a view that is no assembly (an elevation, a plan, a schedule)."""
    t = printed(title)
    if not t or _NOT_ASSEMBLY.search(t) and not re.search(r"\bSECTION\b|\bDETAIL\b|\bASSEMBL", t):
        return []
    hits = []
    for kind, rx in ASSEMBLY_KINDS:
        m = rx.search(t)
        if m:
            hits.append((m.start(), kind))
    kinds = [k for _, k in sorted(hits)]
    if len(kinds) > 1 and "section" in kinds:
        kinds.remove("section")
    return kinds


def assembly_kind(title: str) -> str:
    """The first construction a view's title names (see assembly_kinds), or ""."""
    kinds = assembly_kinds(title)
    return kinds[0] if kinds else ""


_VIEW_WORD = re.compile(r"\b(?:PLAN|SECTIONS?|DETAILS?|ELEVATIONS?|VIEW|SCHEDULE|DIAGRAM|TYPES?|ASSEMBLY|PROFILE|"
                        r"ENLARGED|TYPICAL|TYP)\b", re.I)


# ── reading a page ──────────────────────────────────────────────────────────

def _items(page) -> list:
    return [(str(it[0]), float(it[1]), float(it[2]), float(it[3]), float(it[4])) for it in (page or {}).get("items") or []
            if isinstance(it, (list, tuple)) and len(it) >= 5 and str(it[0]).strip()
            and float(it[3]) >= float(it[1]) and float(it[4]) > float(it[2])]


def phrases(items) -> list[list]:
    """Words on one row joined into phrases ([text, x0, y0, x1, y1]): vertical overlap, the next word within a small gap.
    Horizontal text only: a rotated run (taller than wide over several characters) stays on its own."""
    rows: list[list] = []
    for t, x0, y0, x1, y1 in sorted(items, key=lambda r: (round(r[2], 3), r[1])):
        h = max(y1 - y0, 0.001)
        for row in rows[-8:]:
            rh = row[4] - row[2]
            if min(y1, row[4]) - max(y0, row[2]) > 0.5 * min(h, rh) and 0.6 < h / max(rh, 1e-6) < 1.6 \
                    and -0.002 <= x0 - row[3] < max(0.008, 1.2 * h):
                row[0] = row[0] + ("" if row[0].endswith("-") and x0 - row[3] < 0.002 else " ") + t
                row[3], row[2], row[4] = max(row[3], x1), min(row[2], y0), max(row[4], y1)
                break
        else:
            rows.append([t, x0, y0, x1, y1])
    for r in rows:
        r[0] = " ".join(r[0].split())
    return rows


def blocks(rows) -> list[dict]:
    """Phrases stacked into text blocks: the next line starts on the same left edge (or ends on the same right edge),
    sits under the last line with less than a line's gap and has the same text height. {text, lines, bbox, h}."""
    out: list[dict] = []
    for r in sorted(rows, key=lambda r: (r[2], r[1])):
        t, x0, y0, x1, y1 = r
        h = y1 - y0
        best = None
        for b in out[-80:]:
            last = b["last"]
            lh = last[4] - last[2]
            gap = y0 - last[4]
            # lines of one callout sit tight (a gap under half a line); the next callout starts after a wider gap
            if not (-0.25 * lh <= gap <= 0.5 * max(lh, h)) or not (0.7 < h / max(lh, 1e-6) < 1.45):
                continue
            if abs(x0 - last[1]) <= max(0.0035, 0.5 * lh) or abs(x1 - last[3]) <= max(0.0035, 0.5 * lh):
                if best is None or gap < best[0]:
                    best = (gap, b)
        if best is not None:
            b = best[1]
            b["lines"].append(t)
            b["last"] = r
            bb = b["bbox"]
            b["bbox"] = [min(bb[0], x0), min(bb[1], y0), max(bb[2], x1), max(bb[3], y1)]
        else:
            out.append({"lines": [t], "last": r, "bbox": [x0, y0, x1, y1], "h": h})
    for b in out:
        b["text"] = _join(b["lines"])
        b.pop("last", None)
    return out


def _join(lines) -> str:
    text = ""
    for ln in lines:
        if text.endswith("-") and not text.endswith(" -") and ln[:1].isalpha():
            text = text[:-1] + ln if not re.search(r"[A-Z]{2,}-$", text) else text + ln
        else:
            text = f"{text} {ln}".strip()
    return " ".join(text.split())


def views(rows) -> list[dict]:
    """A page's titled views: {n, title, scale, bbox (title + number), title_bbox}. A title is the line printed over a
    scale label (or beside a detail number with a scale under it); its number is the short token printed left of it on
    the same line (a bubble). Legend examples ("DETAIL TITLE") are not views."""
    found: list[dict] = []
    scales = [r for r in rows if _SCALE.match(r[0])]
    for s in scales:
        sh = s[4] - s[2]
        cand = []
        for r in rows:
            if r is s or _SCALE.match(r[0]) or not re.search(r"[A-Z]{2,}", r[0].upper()):
                continue
            gap = s[2] - r[4]
            if not (-0.2 * sh <= gap <= max(0.012, 3.0 * sh)):
                continue
            # the title starts over the scale, or just right of it (the scale printed under the number bubble)
            if not (s[1] - 0.015 <= r[1] <= s[1] + 0.035) and not (r[1] <= s[1] <= r[3]):
                continue
            if _DETAIL_NO.match(r[0]) or _SHEET_NO.match(r[0]):
                continue
            cand.append((gap, abs(r[1] - s[1]), r))
        if not cand:
            continue
        title = min(cand, key=lambda c: (c[0], c[1]))[2]
        # a title printed over two lines ("WALL SECTION AT" / "CANOPY"): the line above it on the same left edge
        th = title[4] - title[2]
        above = [r for r in rows if r is not title and abs(r[1] - title[1]) < 0.004 and 0 <= title[2] - r[4] < 0.6 * th
                 and 0.7 < (r[4] - r[2]) / max(th, 1e-6) < 1.4 and not _DETAIL_NO.match(r[0])]
        text = title[0]
        box = list(title[1:])
        if above:
            a = max(above, key=lambda r: r[4])
            text = f"{a[0]} {text}"
            box = [min(box[0], a[1]), a[2], max(box[2], a[3]), box[3]]
        n = ""
        num = [r for r in rows if _DETAIL_NO.match(r[0]) and r[3] <= title[1] + 0.002 and title[1] - r[3] < 0.035
               and min(r[4], title[4]) - max(r[2], title[2]) > 0.3 * th]
        if not num:
            # the bubble printed at the title's right end ("WALL MOUNTED FURNITURE FEED  4" over "No Scale")
            num = [r for r in rows if _DETAIL_NO.match(r[0]) and r[1] >= title[3] - 0.002 and r[1] - title[3] < 0.1
                   and min(r[4], title[4]) - max(r[2], title[2]) > 0.3 * th
                   and not any(o is not title and not _DETAIL_NO.match(o[0]) and title[3] <= o[1] < r[1]
                               and min(o[4], title[4]) - max(o[2], title[2]) > 0.3 * th for o in rows)]
            num = sorted(num, key=lambda r: r[1])[:1]
        if num:
            nb = max(num, key=lambda r: r[3]) if num[0][3] <= title[1] + 0.002 else num[0]
            n = " ".join(nb[0].split()).rstrip(". ").upper()
            box = [min(box[0], nb[1]), min(box[1], nb[2]), max(box[2], nb[3]), max(box[3], nb[4])]
        if _EXAMPLE_TITLE.match(text) or len(text) < 4:
            continue
        if not n and not _VIEW_WORD.search(text):
            continue        # an unnumbered line over a scale word that names no view ("NTS  NOT TO SCALE" in a list)
        found.append({"n": n, "title": text, "scale": s[0], "bbox": box, "title_bbox": list(title[1:]), "h": th})
    # one view printed twice on top of itself (overlapping text runs) is one view
    out: list[dict] = []
    for v in sorted(found, key=lambda v: (v["bbox"][1], v["bbox"][0])):
        if any(abs(v["bbox"][0] - o["bbox"][0]) < 0.02 and abs(v["bbox"][1] - o["bbox"][1]) < 0.01
               and (canonical(v["title"]) in canonical(o["title"]) or canonical(o["title"]) in canonical(v["title"])) for o in out):
            continue
        out.append(v)
    return out[:MAX_VIEWS_PER_SHEET]


def _is_callout(b: dict, view_boxes, regions, room_names=frozenset()) -> bool:
    t = b["text"]
    if printed(t) in room_names:          # a room tag's name printed in the view (the number is its own line)
        return False
    if len(t) < 5 or not re.search(r"[A-Z]{3,}", t.upper()) or len(b["lines"]) > 8 or max(len(x) for x in b["lines"]) > 90:
        return False
    if _HEADING.search(t):
        return False
    if _DIMENSION.match(t) or _LEVEL_MARK.search(t) or _REF_ONLY.match(t) or _SCALE.match(t) or _SHEET_NO.match(t):
        return False
    if re.match(r"^\s*\d{1,3}[.)]\s", t):          # a numbered general note, not a callout
        return False
    if re.fullmatch(r"[A-Z][A-Z .&/'-]{1,30}\s+[A-Z]{0,2}\d{2,4}[A-Z]?", t):     # a room tag (name over number)
        return False
    box = b["bbox"]
    if box[0] > TITLE_BLOCK_X:
        return False
    if box[3] - box[1] > 2.5 * (box[2] - box[0]) and len(t) > 6:
        return False            # rotated text (a margin note, a vertical sheet border label), not a callout
    for vb in view_boxes:
        if _overlap(box, vb):
            return False
    return not any(_inside(box, r) for r in regions)


def _overlap(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _inside(box, region, pad=0.002) -> bool:
    return bool(region) and len(region) == 4 and region[0] - pad <= box[0] and region[1] - pad <= box[1] \
        and box[2] <= region[2] + pad and box[3] <= region[3] + pad


LEFT_OF_TITLE = 0.06       # of the page width: a list or table column ending further left of a view's title is not that view's
STACK_MIN = 4              # blocks on one left edge that make a list or table column
FAR_LEFT_OF_DETAIL = 0.15  # a detail is compact: text this far left of its title is another column's
_LARGE_VIEW = re.compile(r"\b(?:PLANS?|ELEVATIONS?|SECTIONS?|DIAGRAMS?|RISERS?|SCHEDULES?|ONE-LINE|SINGLE\s+LINE)\b", re.I)


def _assign(bls, vws) -> dict:
    """Each block to the view it belongs to: the row of titles nearest below it, then the title of that row whose
    centre is nearest across (the views of one row split the page between them); a block far from every title is
    the sheet's, not a view's."""
    out = defaultdict(list)
    edges = [round(b["bbox"][0], 3) for b in bls]

    def stacked(b) -> bool:
        x = b["bbox"][0]
        return sum(abs(e - x) <= 0.003 for e in edges) >= STACK_MIN

    for b in bls:
        bx = (b["bbox"][0] + b["bbox"][2]) / 2
        below = [v for v in vws if v["bbox"][1] >= b["bbox"][3] - 0.004 and v["bbox"][1] - b["bbox"][3] < 0.95]
        if not below:
            continue
        top = min(v["bbox"][1] for v in below)
        row = [v for v in below if v["bbox"][1] - top < 0.03]
        v = min(row, key=lambda v: abs((v["title_bbox"][0] + v["title_bbox"][2]) / 2 - bx))
        tb = v["bbox"]
        gap = max(0.0, tb[0] - b["bbox"][2], b["bbox"][0] - max(tb[2], tb[0] + 0.25))
        if gap > 0.3:
            continue
        left = tb[0] - b["bbox"][2]
        if left > LEFT_OF_TITLE and (stacked(b) or (left > FAR_LEFT_OF_DETAIL and not _LARGE_VIEW.search(v["title"]))):
            continue        # a list or table column well left of a view's title (its title sits at its lower left) is
            #                 another column's: a bonding table, a code analysis, a panel schedule
        out[id(v)].append(b)
    return out


def read_page(page, regions=(), room_names=frozenset()) -> list[dict]:
    """The page's views with their callouts: [{n, title, scale, bbox, callouts: [{text, bbox}], keynote_tokens}]."""
    rows = phrases(_items(page))
    vws = views(rows)
    if not vws:
        return []
    title_boxes = [v["bbox"] for v in vws] + [list(r[1:]) for r in rows if _SCALE.match(r[0])]
    bls = blocks([r for r in rows if not any(_overlap(r[1:], tb) for tb in title_boxes)])
    calls = [b for b in bls if _is_callout(b, title_boxes, regions, room_names)]
    # a numbered list (a legend's or notes' items "1 SURFACE-MOUNTED ...", "2 PAPER TOWEL ...") printed on one left
    # edge is a list, not callouts of a view
    numbered = [b for b in calls if _LIST_ITEM.match(b["text"])]
    listed = {id(b) for b in numbered if sum(abs(o["bbox"][0] - b["bbox"][0]) < 0.004 for o in numbered) >= 3}
    calls = [b for b in calls if id(b) not in listed]
    tokens = [{"text": r[0].strip(), "bbox": list(r[1:]), "lines": [r[0]]} for r in rows
              if _KEYNOTE_TOKEN.match(r[0]) and not any(_overlap(r[1:], tb) for tb in title_boxes)]
    by_view = _assign(calls, vws)
    tok_by_view = _assign(tokens, vws)
    out = []
    for v in vws:
        cs = sorted(by_view.get(id(v), []), key=lambda b: (round(b["bbox"][1], 3), b["bbox"][0]))
        out.append({**{k: v[k] for k in ("n", "title", "scale", "bbox")},
                    "callouts": [{"text": b["text"], "bbox": [round(x, 4) for x in b["bbox"]]} for b in cs][:MAX_CALLOUTS],
                    "callouts_total": len(cs),
                    "keynote_tokens": [{"text": t["text"], "bbox": [round(x, 4) for x in t["bbox"]]}
                                       for t in tok_by_view.get(id(v), [])][:40]})
    return out


# ── the record part ─────────────────────────────────────────────────────────

def build_part(part, info, graph, tables) -> None:
    """Detail and assembly entities for every sheet's titled views, linked to their sheet, the sheets that reference
    them, the codes / type marks / keynotes they name (see the module doc). Counted in the build report."""
    pages = info.get("pages") or {}
    regions = (tables or {}).get("regions") or {}
    codes = {}
    for eid, e in part.entities.items():
        if e["kind"] == "code":
            codes.setdefault(canonical(e["key"].split("@")[0]), []).append(eid)
    keynotes = defaultdict(dict)
    for eid, e in part.entities.items():
        if e["kind"] == "note" and (e["facts"].get("kind") == "keynote" or "KEY" in str(e["facts"].get("heading") or "").upper()):
            k = canonical(e["facts"].get("key") or e["facts"].get("number"))
            for sid in e.get("sheet_ids") or []:
                if k:
                    keynotes[sid][k] = eid
    room_names = frozenset(printed(e["facts"].get("name")) for e in part.entities.values()
                           if e["kind"] == "room" and e["facts"].get("name"))
    # text the record already reads as a legend entry or a note paragraph (a partition type legend, general notes) is
    # not a callout of the view printed under it
    printed_boxes = defaultdict(list)
    for e in part.entities.values():
        if e["kind"] in ("legend", "note", "scope_key", "abbreviation"):
            for s in e.get("sources") or []:
                b = s.get("bbox_norm")
                if s.get("sheet_id") and b and (b[2] - b[0]) * (b[3] - b[1]) > 0.0004 and s.get("via") != "drawn_tag":
                    printed_boxes[s["sheet_id"]].append(b)
    made: dict[tuple, str] = {}
    for sheet, page in pages.items():
        try:
            got = read_page(page, list(regions.get(sheet, [])) + printed_boxes.get(sheet, []), room_names)
        except Exception:   # noqa: BLE001 - one page's views never fail the plans part; counted
            part.skipped["detail_page_unreadable"] += 1
            continue
        # a sheet the set prints no number on is named by its page
        number = info["number"].get(sheet) or (f"page {sheet.partition('#')[2] or 1}")
        seen = set()
        for v in got:
            kinds = assembly_kinds(v["title"])
            akind = kinds[0] if kinds else ""
            kind = "assembly" if akind else "detail"
            key_n = canonical(v["n"]) or ("~" + digest([v["title"], v["bbox"]], 6))
            key = f"{sheet}:{key_n}"
            if key in seen:
                key = f"{sheet}:{key_n}~{digest(v['bbox'], 4)}"
            seen.add(key)
            ref = f"{v['n']}/{number}" if v["n"] else number
            # every titled view read on the sheet, kept or not as an entity: its tags are attributed to it (tags_to_views)
            sheet_views = info.setdefault("views_by_sheet", {}).setdefault(sheet, [])
            sheet_views.append({"title": v["title"], "ref": ref if v["n"] else "", "bbox": list(v["bbox"]), "detail": ""})
            callouts = v["callouts"]
            keyed = []
            for t in v["keynote_tokens"]:
                nid = keynotes.get(sheet, {}).get(canonical(t["text"]))
                if nid and nid not in [k["note"] for k in keyed]:
                    keyed.append({"note": nid, "key": t["text"], "text": str(part.entities[nid]["facts"].get("text") or "")[:300],
                                  "bbox": t["bbox"]})
            if not callouts and not keyed and not akind and not type_view_item(v["title"]):
                part.skipped["detail_view_without_callouts"] += 1
                continue
            facts = {"sheet": sheet, "sheet_number": number, "detail": v["n"], "ref": ref, "title": v["title"],
                     "scale": v["scale"], "callouts": callouts, "callouts_total": v["callouts_total"]}
            if akind:
                facts["assembly_kind"] = akind
                facts["assembly_kinds"] = kinds
                facts["layers"] = [c["text"] for c in callouts] + [f"{k['key']}: {k['text']}" for k in keyed]
            if keyed:
                facts["keynotes"] = [{"key": k["key"], "text": k["text"]} for k in keyed]
            label = f"{ref} {v['title']}"
            e = part.entity(kind, key, label, sheet_ids=[sheet], facts=facts,
                            sources=[make_source(sheet, v["bbox"], v["title"], "detail_title")])
            sheet_views[-1]["detail"] = e["id"]
            for c in callouts[:24]:
                add_source(e, make_source(sheet, c["bbox"], c["text"], "detail_callout"))
            part.link(e["id"], f"sheet:{sheet}", "shown_on", "same_sheet_position", 1.0, link_source(sheet, v["bbox"], v["title"]))
            for k in keyed:
                part.link(e["id"], k["note"], "keyed_to", "same_sheet_position", 0.8, link_source(sheet, k["bbox"], k["key"]))
            if v["n"]:
                made[(sheet, canonical(v["n"]))] = e["id"]
            _link_marks(part, e, v["title"], callouts, codes, sheet)
            part.kept[f"{kind}_view"] += 1
    # every callout bubble that points at a view (n / its sheet) links the referencing sheet to it
    for c in graph.get("callouts") or []:
        target = c.get("target_key") or next(iter(info["by_number"].get(canonical(c.get("target_sheet")), [])), "")
        eid = made.get((target, canonical(c.get("detail"))))
        if not eid or not c.get("sheet") or c.get("example"):
            continue
        host = c["sheet"]
        lk = part.link(f"sheet:{host}", eid, "references", "printed_reference", 0.9,
                       link_source(host, c.get("bbox"), f"{c.get('detail')}/{c.get('target_sheet')}"))
        if lk:
            e = part.entities[eid]
            refs = e["facts"].setdefault("referenced_from", [])
            num = info["number"].get(host) or host
            if num not in refs and host != e["facts"]["sheet"]:
                refs.append(num)
            part.kept["detail_referenced"] += 1


def _defined(part, cid) -> bool:
    cache = getattr(part, "_details_defined", None)
    if cache is None:
        cache = part._details_defined = {lk["from"] for lk in part.links.values() if lk["rel"] == "defined_by"
                                         and lk["to"].split(":", 1)[0] in ("row", "legend")}
    return cid in cache


def _link_marks(part, e, title, callouts, codes, sheet) -> None:
    """The codes and type marks a view's title or callouts print: the title's own mark is defined by the view (SIGN
    TYPE A, TS-1 TRANSITION STRIP); a callout's mark is a reference from the view."""
    def marks(text):
        out = [canonical(m) for m in _CODE_IN.findall(printed(text)) if re.search(r"\d", m)]
        out += [canonical(m) for m in _TYPE_IN.findall(printed(text))]
        return [m for m in dict.fromkeys(out) if m]
    named = []
    n = canonical(e["facts"].get("detail"))
    if n and re.search(r"[A-Z]", n) and re.search(r"\d", n):
        # a code that is this view's own number on its sheet (H-1 / J-3 head and jamb details tagged on a door
        # schedule sheet): the view defines it
        for cid in codes.get(n, []):
            same = sheet in (part.entities[cid].get("sheet_ids") or []) + (part.entities[cid]["facts"].get("plan_sheets") or [])
            # on another sheet (sign type S-02 tagged on the signage plan, detailed on the signage sheet) only for a code
            # no schedule row or legend defines
            if same or not _defined(part, cid):
                part.link(cid, e["id"], "defined_by", "printed_reference", 0.85 if same else 0.6,
                          link_source(sheet, e["sources"][0]["bbox_norm"], f"{e['facts'].get('ref')} {title}"))
                named.append(part.entities[cid]["label"])
    for m in marks(title):
        for cid in codes.get(m, []):
            part.link(cid, e["id"], "defined_by", "printed_reference", 0.8, link_source(sheet, e["sources"][0]["bbox_norm"], title))
            named.append(part.entities[cid]["label"])
    for c in callouts:
        for m in marks(c["text"]):
            for cid in codes.get(m, []):
                part.link(e["id"], cid, "references", "printed_reference", 0.75, link_source(sheet, c["bbox"], c["text"]))
                named.append(part.entities[cid]["label"])
    types = [m for m in (canonical(x) for x in _TYPE_IN.findall(printed(title)))]
    if types:
        e["facts"]["type_marks"] = types
    if named:
        e["facts"]["codes_named"] = list(dict.fromkeys(named))[:20]


# ── notes tied to the rooms and codes they name ─────────────────────────────

_DEMO = re.compile(r"\bDEMO(?:LISH\w*|LITION)?\b|\bREMOVE[DS]?\b|\bREMOVAL\b|\bSALVAGE\w*\b|\bABANDON\w*\b|\bEXISTING\s+TO\s+REMAIN\b|"
                   r"\bE\.?T\.?R\.?\b|\bPATCH\b|\bINFILL\b", re.I)
_ROOM_WORD = re.compile(r"\b(?:ROOMS?|RM\.?|SPACES?|AREAS?)\s*#?\s*([A-Z]{0,2}-?\d{2,4}[A-Z]?(?:\s*(?:,|&|AND)\s*[A-Z]{0,2}-?\d{2,4}[A-Z]?)*)",
                        re.I)


def notes_to_rooms(part, info, positions) -> None:
    """Notes and keynotes tied to what they name: a keynote tag drawn on a plan to the room tag nearest it on that
    sheet (unambiguous: the next room tag clearly farther), a note naming a room number ("ROOM 105") to that room, and
    a note naming a code (ACT-1, VCT-2) to the code. A demolition note ("REMOVE EXISTING FLOOR AND SLEEPERS") is
    marked facts.demolition so a demolition question finds it with its rooms."""
    rooms = {e["key"].split("@")[0]: e["id"] for e in part.entities.values() if e["kind"] == "room"}
    codes = {}
    for eid, e in part.entities.items():
        if e["kind"] == "code":
            codes.setdefault(canonical(e["key"].split("@")[0]), []).append(eid)
    tags: dict = {}
    for e in [x for x in part.entities.values() if x["kind"] == "note"]:
        f = e["facts"]
        text = printed(f.get("text"))
        home = (e.get("sheet_ids") or [""])[0]
        first = (e.get("sources") or [{}])[0].get("bbox_norm")
        if _DEMO.search(text) or re.search(r"\bDEMO", str(f.get("heading") or ""), re.I):
            f["demolition"] = True
        for m in _ROOM_WORD.finditer(text):
            for num in re.split(r"\s*(?:,|&|AND)\s*", m.group(1)):
                rid = rooms.get(canonical(num))
                if rid:
                    part.link(e["id"], rid, "located_in", "printed_reference", 0.85, link_source(home, first, m.group(0)))
        for m in _CODE_IN.findall(text):
            for cid in codes.get(canonical(m), []) if re.search(r"\d", m) else []:
                part.link(e["id"], cid, "references", "printed_reference", 0.8, link_source(home, first, m))
        if f.get("kind") != "keynote":
            continue
        for s in e.get("sources") or []:
            if s.get("via") in ("keynote_row", "note_paragraph", "prose_legend") or not s.get("bbox_norm"):
                continue
            if positions.get(s.get("sheet_id")):
                tags.setdefault(s["sheet_id"], []).append((e, s))
    for sheet, rows in tags.items():
        _keynote_rooms(part, info, sheet, rows, positions[sheet], rooms)


def _keynote_rooms(part, info, sheet, rows, room_pos, rooms) -> None:
    """Each keynote tag drawn on a plan tied to the room it describes, read from the sheet's own linework: the room
    region its leader line ends in, or (no leader) the region the tag is printed in, when that region holds one room's
    tag only. No linework, two rooms in the region, or a leader into no room: no room is claimed (never the nearest
    tag: a keynote box sits away from what it describes)."""
    from . import regions as regions_mod
    from .plans import _box_key, _stack_leaders
    pdir = info.get("project_dir")
    ink = regions_mod.read_ink(pdir, sheet) if pdir else None
    if ink is None:
        part.skipped["keynote_rooms_no_linework"] += len(rows)
        return
    page = (info.get("pages") or {}).get(sheet) or {}
    try:
        R = regions_mod.build(ink, [it[1:5] for it in page.get("items") or [] if isinstance(it, (list, tuple)) and len(it) >= 5])
    except Exception:   # noqa: BLE001 - regions are evidence when they build, never a failure of the record
        R = None
    if R is None:
        return
    R.set_tags(room_pos)
    def framed(b0):
        # the keynote's frame (a box or hexagon around its number), where its leader starts
        w = max(b0[2] - b0[0], 0.004)
        return [b0[0] - max(0.012, 1.6 * w), b0[1] - 0.002, b0[2] + max(0.012, 1.6 * w), b0[3] + 0.002]
    leaders = _stack_leaders(pdir, sheet, [framed(s["bbox_norm"]) for _, s in rows], ink=ink)
    for e, s in rows:
        b = s["bbox_norm"]
        end = leaders.get(_box_key(framed(b)))
        if end:
            # the leader's end: the room region with its openings closed, else as drawn
            locs, how, conf = [R.sealed(*end), R.locate(*end)], "leader", 0.75
        else:
            locs, how, conf = [R.locate((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)], "room_region", 0.6
        keys = next(((x or {}).get("keys") for x in locs if len((x or {}).get("keys") or ()) == 1), set())
        if len(keys) != 1:
            part.skipped["keynote_tag_room_undecided"] += 1
            continue
        key = next(iter(keys))
        rid = rooms.get(str(key).split("@")[0]) or f"room:{key}"
        if rid in part.entities:
            part.link(e["id"], rid, "located_in", how, conf,
                      link_source(sheet, b, f"keynote {e['facts'].get('key')} " + ("leader points into" if how == "leader"
                                                                                  else "printed inside") + f" room {key}"))
            part.kept["keynote_tag_room"] += 1


# ── drawn tags attributed to the titled view that holds them (2026-10-28, c13.9) ──
# A sheet often prints several views (a first floor and a second floor ceiling plan) with one legend shared by both:
# a keynote, code or mark tag drawn on the sheet belongs to the view whose region holds it, never to every view of
# the sheet. A view's region is read from its printed title (titles are printed under their views): the views whose
# titles share a row split the page across at their titles' left edges, and a tag belongs to the nearest title row
# below it within whose column it lies. A tag below every title or in the title-block strip is in no titled view, and
# is said so; a tag printed inside a legend, table or note block (the legend's own key) is no placement at all.

MAX_VIEW_TAGS = 40            # drawn marks listed per view (the count of marks is kept)
_ROW_GAP = 0.03               # titles whose tops are this close share a row of views
_COL_PAD = 0.01               # a view's drawing may start a little left of its title


def view_columns(vws) -> list[dict]:
    """Each view with its column on the sheet: {**view, x0, x1}. ``vws`` are {title, ref, bbox} dicts (bbox: the
    printed title with its number)."""
    out = []
    for v in vws:
        row = sorted((o for o in vws if abs(o["bbox"][1] - v["bbox"][1]) < _ROW_GAP), key=lambda o: o["bbox"][0])
        i = next(i for i, o in enumerate(row) if o is v)
        x0 = 0.0 if i == 0 else v["bbox"][0] - _COL_PAD
        x1 = row[i + 1]["bbox"][0] - _COL_PAD if i + 1 < len(row) else TITLE_BLOCK_X
        out.append({**v, "x0": x0, "x1": x1})
    return out


def view_of(box, cols) -> dict | None:
    """The titled view whose region holds ``box`` (normalized), from ``view_columns``; None when no titled view does
    (below every title, or in the title-block strip)."""
    if not box or len(box) != 4:
        return None
    cx = (box[0] + box[2]) / 2
    if cx > TITLE_BLOCK_X:
        return None
    below = [c for c in cols if c["bbox"][1] >= box[3] - 0.004 and c["x0"] <= cx < c["x1"]]
    if not below:
        return None
    return min(below, key=lambda c: (c["bbox"][1], c["x0"]))


def view_label(v) -> str:
    return f"{v['ref']} {v['title']}".strip() if v.get("ref") else str(v.get("title") or "")


def tags_to_views(part, info, tables=None) -> None:
    """Every drawn tag source (``via: drawn_tag``) of every entity (keynotes, codes, marks of every trade) attributed
    to the titled view on its sheet that holds it: facts.drawn_in_views [{sheet_id, sheet, view, ref, detail, tags}],
    facts.drawn_outside_views [{sheet_id, sheet, tags}] (not inside a titled view), facts.drawn_tags_located, and
    facts.drawn_tags_unplaced when the record counted more tags than it keeps boxes for (where those are drawn is not
    known). Each view's detail entity (when the record keeps one) lists the marks drawn in it (facts.drawn_tags); each
    sheet lists the views read on it (facts.views_read)."""
    by_sheet = info.get("views_by_sheet") or {}
    regions = (tables or {}).get("regions") or {}
    number = info.get("number") or {}
    blocks_on = defaultdict(list)
    for e in part.entities.values():
        if e["kind"] in ("legend", "note", "scope_key", "abbreviation", "row", "schedule"):
            for s in e.get("sources") or []:
                b = s.get("bbox_norm")
                if s.get("sheet_id") and b and len(b) == 4 and s.get("via") != "drawn_tag" \
                        and (b[2] - b[0]) * (b[3] - b[1]) > 0.0004:
                    blocks_on[s["sheet_id"]].append(b)
    cols = {sheet: view_columns(vws) for sheet, vws in by_sheet.items() if vws}
    for sheet, vws in by_sheet.items():
        se = part.entities.get(f"sheet:{sheet}")
        if se is not None and vws:
            se["facts"]["views_read"] = [{"view": view_label(v), "title": v["title"], "ref": v["ref"],
                                          "detail": v.get("detail") or "", "bbox": [round(x, 4) for x in v["bbox"]]}
                                         for v in vws]
    in_view = defaultdict(lambda: defaultdict(int))     # (sheet, view index) -> entity id -> tags
    for e in list(part.entities.values()):
        if e["kind"] in ("sheet", "detail", "assembly"):
            continue
        tags = [s for s in e.get("sources") or [] if s.get("via") == "drawn_tag" and s.get("sheet_id")]
        if not tags:
            continue
        own = defaultdict(list)
        for s in e.get("sources") or []:
            if s.get("via") != "drawn_tag" and s.get("sheet_id") and s.get("bbox_norm"):
                own[s["sheet_id"]].append(s["bbox_norm"])
        hit, outside, placed = {}, defaultdict(int), 0
        for s in tags:
            sheet, b = s["sheet_id"], s.get("bbox_norm")
            if not b or len(b) != 4:
                continue
            if any(_inside(b, r) for r in own[sheet] + list(regions.get(sheet, [])) + blocks_on.get(sheet, [])):
                part.skipped["view_tag_in_legend_or_table"] += 1
                continue        # the legend's or table's own printed key, not a tag drawn in a view
            placed += 1
            sc = cols.get(sheet) or []
            c = view_of(b, sc)
            if c is None:
                outside[sheet] += 1
                continue
            i = next(i for i, o in enumerate(sc) if o["bbox"] == c["bbox"] and o["title"] == c["title"])
            hit[(sheet, i)] = hit.get((sheet, i), 0) + 1
            in_view[(sheet, i)][e["id"]] += 1
        f = e["facts"]
        if hit:
            f["drawn_in_views"] = [{"sheet_id": sh, "sheet": number.get(sh) or sh, "view": view_label(by_sheet[sh][i]),
                                    "ref": by_sheet[sh][i]["ref"], "detail": by_sheet[sh][i].get("detail") or "", "tags": n}
                                   for (sh, i), n in sorted(hit.items())]
            part.kept["drawn_tag_in_view"] += sum(hit.values())
        if outside:
            f["drawn_outside_views"] = [{"sheet_id": sh, "sheet": number.get(sh) or sh, "tags": n}
                                        for sh, n in sorted(outside.items())]
            part.kept["drawn_tag_outside_views"] += sum(outside.values())
        if hit or outside:
            f["drawn_tags_located"] = placed
            total = int(f.get("drawn_tags_total") or 0)
            if total > len(tags):
                f["drawn_tags_unplaced"] = total - len(tags)
    for (sheet, i), ents in in_view.items():
        d = part.entities.get(by_sheet[sheet][i].get("detail") or "")
        if d is None:
            continue
        rows = sorted(ents.items(), key=lambda kv: (str(part.entities[kv[0]]["facts"].get("key") or part.entities[kv[0]]["key"]), kv[0]))
        d["facts"]["drawn_tags"] = [{"id": eid, "kind": part.entities[eid]["kind"],
                                     "mark": str(part.entities[eid]["facts"].get("key") or part.entities[eid]["label"]),
                                     "tags": n} for eid, n in rows][:MAX_VIEW_TAGS]
        d["facts"]["drawn_tags_marks"] = len(rows)


# ── type views: codes defined by a titled "<ITEM> TYPES" view (2026-10-28, c13.14) ──
# Window, louver, storefront, frame and partition types are often defined by a drawn view ("6 WINDOW TYPES" on A-202:
# each type drawn with its tag W1 / W2 / W3 under it), not by a schedule; the elevations and plans then print the tags.
# The tags printed inside such a view become codes of the item's family, defined_by the view, with the text printed in
# the type's column of the view (its glazing, its sizes) kept as printed. The view's own labels are its definition,
# never an occurrence: the tags drawn elsewhere (elevations, plans) are the drawn_tag sources a count reads, each
# attributed to its titled view later (tags_to_views). A code a schedule or legend already defines is never duplicated.

TYPE_VIEW_ITEMS = (     # (item, the title word, family)
    ("window", r"WINDOWS?", "glazing"),
    ("storefront", r"STORE\s*FRONTS?", "glazing"),
    ("curtain wall", r"CURTAIN\s*WALLS?", "glazing"),
    ("glazing", r"GLAZING|GLASS", "glazing"),
    ("louver", r"LOUVERS?|LOUVRES?", "other"),
    ("frame", r"(?:DOOR\s+)?FRAMES?", "door_hw"),
    ("door", r"DOORS?", "door_hw"),
    ("partition", r"PARTITIONS?|(?:INTERIOR\s+|EXTERIOR\s+)?WALLS?", "wall"),
    ("railing", r"RAILINGS?|GUARD\s*RAILS?|HAND\s*RAILS?", "steel"),
    ("sign", r"SIGNS?|SIGNAGE", "signage"),
)
_ITEM_ALT = "|".join(f"(?P<i{n}>{rx})" for n, (_i, rx, _f) in enumerate(TYPE_VIEW_ITEMS))
_TYPE_VIEW = re.compile(r"^\s*(?:(?:NEW|EXISTING|TYPICAL|TYP\.?|EXTERIOR|INTERIOR|ALUMINUM|ALUM\.?|HOLLOW\s+METAL|HM)\s+)*"
                        r"(?:" + _ITEM_ALT + r")(?:\s*(?:/|AND|&)\s*(?:" + "|".join(rx for _i, rx, _f in TYPE_VIEW_ITEMS)
                        + r"))?\s+TYPES?\s*(?:[-–(:].*)?$", re.I)
TYPE_VIEW_TAG = re.compile(r"^[A-Z]{1,3}-?\d{1,3}[A-Z]?$")
TYPE_DESC_MAX = 200             # characters of text kept beside a type's tag
TYPE_DIMS_MAX = 8               # dimension strings kept per type
TYPE_DESC_ABOVE = 0.30          # a type's drawing and its text sit at most this far above its tag
TYPE_DESC_GAP = 0.06            # and stack up from it without an empty gap wider than this


def type_view_item(title) -> tuple[str, str] | None:
    """(item, family) a view title defines types of ("WINDOW TYPES" → ("window", "glazing")); None for any other view
    ("WALL SECTION", "WINDOW DETAILS", "TYPICAL MOUNTING HEIGHTS")."""
    m = _TYPE_VIEW.match(" ".join(str(title or "").split()))
    if not m:
        return None
    n = next(int(k[1:]) for k, val in m.groupdict().items() if val)
    return TYPE_VIEW_ITEMS[n][0], TYPE_VIEW_ITEMS[n][2]


def _same_view(a, b) -> bool:
    return a is not None and b is not None and a["bbox"] == b["bbox"] and a["title"] == b["title"]


def read_type_view(page, view, cols, exclude=()) -> list[dict]:
    """The type tags a type view prints (``view``: one of ``view_columns(cols)``): tag-shaped words (letter prefix and
    number, W1, SF-2, L3A) inside the view's region, outside ``exclude`` boxes (tables, legends, notes), of the prefix
    most of them share (a finish code printed in the view as a material is not a type). Each:
    {code, boxes, description, dimensions}: the text printed in the tag's column of the view above it, as printed."""
    items = _items(page)
    found = []
    for t, x0, y0, x1, y1 in items:
        word = t.strip().strip("()[]{}.,:;").upper()
        if not TYPE_VIEW_TAG.match(word) or x0 > TITLE_BLOCK_X:
            continue
        box = [x0, y0, x1, y1]
        if any(_inside(box, r) for r in exclude) or not _same_view(view_of(box, cols), view):
            continue
        found.append((word, box))
    if not found:
        return []
    groups = defaultdict(list)
    for word, box in found:
        groups[re.match(r"[A-Z]+", word).group(0)].append((word, box))
    top = max(len(g) for g in groups.values())
    found = [x for g in groups.values() if len(g) == top for x in g]
    by_code: dict = {}
    for word, box in sorted(found, key=lambda x: (x[1][1], x[1][0])):
        by_code.setdefault(canonical(word), {"code": word, "boxes": []})["boxes"].append([round(v, 4) for v in box])
    # each type's column: half way to the next tag printed on its row, within the view's column
    firsts = sorted(((c["boxes"][0], k) for k, c in by_code.items()), key=lambda x: x[0][0])
    rows = [r for r in phrases(items) if _same_view(view_of(r[1:], cols), view)]
    titles = [c["bbox"] for c in cols]          # every view title on the sheet (the next view's title is no type text)
    for box, k in firsts:
        cx = (box[0] + box[2]) / 2
        row = [b for b, _k in firsts if abs(b[1] - box[1]) < 0.02]
        left = max([view["x0"]] + [(b[0] + b[2]) / 2 for b in row if (b[0] + b[2]) / 2 < cx - 1e-4])
        right = min([view["x1"]] + [(b[0] + b[2]) / 2 for b in row if (b[0] + b[2]) / 2 > cx + 1e-4])
        lo = (left + cx) / 2 if left > view["x0"] else view["x0"]
        hi = (right + cx) / 2 if right < view["x1"] else view["x1"]
        mine = []
        for r in rows:
            t, x0, y0, x1, y1 = r
            pb = [x0, y0, x1, y1]
            if not (lo <= (x0 + x1) / 2 < hi) or not (box[1] - TYPE_DESC_ABOVE <= y0 and y1 <= box[3] + 0.004):
                continue
            if any(_overlap(pb, t) for t in titles) or any(_overlap(pb, b) for _w, b in found) \
                    or any(_inside(pb, r) for r in exclude):
                continue
            mine.append(r)
        # the type's own drawing: the text stacked up from its tag without a wide empty gap (a legend or note printed
        # higher in the same column is another block's)
        kept, top = [], box[1]
        for r in sorted(mine, key=lambda r: -r[4]):
            if top - r[4] > TYPE_DESC_GAP:
                break
            kept.append(r)
            top = min(top, r[2])
        desc, dims = [], []
        for b in sorted(blocks(kept), key=lambda b: (round(b["bbox"][1], 3), b["bbox"][0])):
            t = b["text"]
            if _DIMENSION.match(t):
                if re.search(r"['\"]", t) and len(dims) < TYPE_DIMS_MAX:
                    dims.append(t)
            elif re.search(r"[A-Z]{2,}", t.upper()) and not _SCALE.match(t) and not _LEVEL_MARK.search(t) \
                    and not re.match(r"^\s*(?:FINISH(?:ED)?\s+FLOOR|F\.?F\.?|T\.?O\.?\s)", t, re.I):
                desc.append(t)
        text = "; ".join(dict.fromkeys(desc))
        by_code[k]["description"] = text[:TYPE_DESC_MAX].rstrip("; ")
        by_code[k]["dimensions"] = dims
    return list(by_code.values())


def type_views(part, info, tables=None) -> None:
    """Codes defined by every sheet's "<ITEM> TYPES" views (see above): a code entity per type tag (family of the item,
    facts.type_item, facts.type_view, facts.type_description / type_dimensions, a ``type_view_label`` source per label),
    ``defined_by`` the view's detail entity; then each page's words printing one of those codes outside every type view,
    schedule, legend, note and the title-block strip become its ``drawn_tag`` sources. A code a schedule row or legend
    already defines keeps its own definition and occurrences: the view is recorded on it, its labels are taken out of
    its drawn tags, nothing is added."""
    by_sheet = info.get("views_by_sheet") or {}
    pages = info.get("pages") or {}
    regions = (tables or {}).get("regions") or {}
    number = info.get("number") or {}
    excl = defaultdict(list)
    for e in part.entities.values():
        if e["kind"] in ("legend", "note", "scope_key", "abbreviation", "row", "schedule"):
            for s in e.get("sources") or []:
                b = s.get("bbox_norm")
                if s.get("sheet_id") and b and len(b) == 4 and s.get("via") != "drawn_tag" \
                        and (b[2] - b[0]) * (b[3] - b[1]) > 0.0004:
                    excl[s["sheet_id"]].append(b)
    defined_elsewhere = {lk["from"] for lk in part.links.values() if lk["rel"] == "defined_by"
                         and lk["to"].split(":", 1)[0] in ("row", "legend")}
    codes_by_key = defaultdict(list)
    for eid, e in part.entities.items():
        if e["kind"] == "code":
            codes_by_key[canonical(e["key"].split("@")[0])].append(eid)
    rooms = {canonical(e["key"]) for e in part.entities.values() if e["kind"] in ("room", "opening")}
    sheet_nos = set(info.get("by_number") or {})
    cols_by_sheet, type_cols = {}, defaultdict(list)     # sheet -> its type views' columns
    scan: dict[str, str] = {}                             # code key -> code id whose drawn tags are read here
    discs: dict[str, set] = defaultdict(set)              # code key -> the disciplines that draw it (its views' sheets')
    disc_of = info.get("discipline") or {}
    for sheet, vws in by_sheet.items():
        page = pages.get(sheet)
        if not vws or not page:
            continue
        cols = cols_by_sheet[sheet] = view_columns(vws)
        for i, v in enumerate(vws):
            item = type_view_item(v["title"])
            if not item:
                continue
            col = cols[i]
            type_cols[sheet].append(col)
            got = read_type_view(page, col, cols, list(regions.get(sheet, [])) + excl.get(sheet, []))
            if not got:
                part.skipped["type_view_without_tags"] += 1
                continue
            label = view_label(v)
            detail = v.get("detail") or ""
            for t in got:
                key = canonical(t["code"])
                if not key or key in rooms or key in sheet_nos:
                    part.skipped["type_view_tag_is_room_or_sheet"] += 1
                    continue
                ids = codes_by_key.get(key) or []
                elsewhere = next((cid for cid in ids if cid in defined_elsewhere), None)
                if elsewhere:
                    code = part.entities[elsewhere]
                    part.kept["type_view_code_already_defined"] += 1
                else:
                    code = part.entities.get(ids[0]) if ids else None
                    if code is None:
                        code = part.entity("code", key, t["code"], facts={"family": item[1], "aliases": [], "plan_sheets": []})
                        codes_by_key[key].append(code["id"])
                        part.kept["type_view_code"] += 1
                    elif code["facts"].get("family") in ("other", "", None) or not code["facts"].get("type_view"):
                        code["facts"]["family"] = item[1]
                    scan[key] = code["id"]
                    d = disc_of.get(sheet, "")
                    discs[key] |= {d} | ({"architectural", "interiors"} if d in ("architectural", "interiors", "") else set())
                f = code["facts"]
                f["type_item"] = item[0]
                views = f.setdefault("type_views", [])
                if not any(x["sheet_id"] == sheet and x["view"] == label for x in views):
                    views.append({"sheet_id": sheet, "sheet": number.get(sheet) or sheet, "view": label,
                                  "ref": v.get("ref") or "", "detail": detail})
                f.setdefault("type_view", views[0])
                if t.get("description") and not f.get("type_description"):
                    f["type_description"] = t["description"]
                    f["type_description_basis"] = "text printed in the type's column of the type view, as printed"
                if t.get("dimensions") and not f.get("type_dimensions"):
                    f["type_dimensions"] = t["dimensions"]
                for b in t["boxes"]:
                    add_source(code, make_source(sheet, b, t["code"], "type_view_label"))
                if detail and detail in part.entities:
                    part.link(code["id"], detail, "defined_by", "same_sheet_position", 0.85,
                              link_source(sheet, t["boxes"][0], f"{t['code']}: {label}"))
                # the view's own labels are its definition, never a drawn occurrence (as schedule rows are not)
                keep, dropped = [], 0
                for s in code.get("sources") or []:
                    b = s.get("bbox_norm")
                    if s.get("via") == "drawn_tag" and s.get("sheet_id") == sheet and b and len(b) == 4 \
                            and _same_view(view_of(b, cols), col):
                        dropped += 1
                        continue
                    keep.append(s)
                if dropped:
                    code["sources"] = keep
                    f["drawn_tags_total"] = max(0, int(f.get("drawn_tags_total") or 0) - dropped)
                    part.kept["type_view_label_not_drawn"] += dropped
    if not scan:
        return
    for sheet, page in pages.items():
        cols = cols_by_sheet.get(sheet) or []
        block = list(regions.get(sheet, [])) + excl.get(sheet, [])
        for t, x0, y0, x1, y1 in _items(page):
            words = printed(t).split()
            if len(words) > 3 or x0 > TITLE_BLOCK_X:
                continue
            box = [x0, y0, x1, y1]
            for w in words:
                w = w.strip("()[]{}.,:;")
                cid = scan.get(canonical(w)) if TYPE_VIEW_TAG.match(w) else None
                if cid is None or cid not in part.entities:
                    continue
                if disc_of.get(sheet, "") not in discs[canonical(w)]:
                    part.skipped["type_tag_other_discipline"] += 1
                    continue        # a P1 on a site or electrical sheet is not the architect's partition type P1
                if any(_inside(box, r) for r in block):
                    part.skipped["type_tag_in_table_legend_or_note"] += 1
                    continue
                if any(_same_view(view_of(box, cols), c) for c in type_cols.get(sheet, [])):
                    continue        # a type view's label (this code's or another type's), not an occurrence
                e = part.entities[cid]
                if any(s.get("via") == "drawn_tag" and s.get("sheet_id") == sheet and _same_box(s.get("bbox_norm"), box)
                       for s in e.get("sources") or []):
                    continue        # already read as this code's tag
                add_source(e, make_source(sheet, [round(v, 4) for v in box], w, "drawn_tag"))
                if sheet not in e["facts"].setdefault("plan_sheets", []):
                    e["facts"]["plan_sheets"].append(sheet)
                part.link(cid, f"sheet:{sheet}", "shown_on", "exact_key", 1.0, link_source(sheet, box, w))
                part.kept["type_view_drawn_tag"] += 1


def _same_box(a, b) -> bool:
    if not a or not b or len(a) != 4:
        return False
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return False
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return small > 0 and w * h > 0.5 * small
