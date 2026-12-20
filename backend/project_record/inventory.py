"""The set's sheet inventory: which disciplines and plan types the uploaded sheets hold, read three ways, and the
drawing index printed on the sheets against the sheets actually in the set.

    disciplines   {discipline: {sheets[{sheet_id, number, title, basis}], count}}: a sheet counts for a discipline by
                  its printed number's designator (US NCS), by its title words ("GRADING PLAN" is civil), or by the
                  drawing index entry it matches (by number, or by position for a page whose number was not read)
    plan_types    {"roof plan": [sheet numbers], "site plan": [...], ...} from titles and view titles
    index         {listed_on[], entries[{number, title, discipline, group, listed_on, in_set, sheet_id}],
                   missing_from_set[], not_in_index[]}: every sheet number a drawing index ("SHEET INDEX", "LIST OF
                   DRAWINGS", "DRAWING LIST") prints, and whether that sheet is in the uploaded set
    unnumbered    pages whose sheet number was not read, with the discipline their text and position suggest

Nothing is tuned to one set: the index is read from the general layout (a heading, then a column of sheet numbers
with their titles beside them, optional discipline group rows), and a page is given a number from the index only when
the run of unread pages fits the run of unlisted index entries exactly, stated as such.
"""
from __future__ import annotations

import re
from collections import defaultdict

from . import sheets as sheetmeta
from .schema import canonical


def sheet_key(number) -> str:
    """A sheet number compared across the index and the set: punctuation, case and a trailing zero section ignored
    (P-001.00 is P-001, A-101 is A101)."""
    return canonical(re.sub(r"(?:[.\-]0+)+$", "", str(number or "").strip()))

INDEX_HEAD = re.compile(r"^\W*(?:[A-Z&/]+\s+){0,2}(?:SHEET|DRAWING)S?\s+(?:INDEX|LIST|SCHEDULE)\s*:?\s*$|"
                        r"^\W*(?:INDEX|LIST|SCHEDULE)\s+OF\s+(?:DRAWINGS|SHEETS)\s*:?\s*$|^\W*DRAWINGS?\s+INDEX\s*:?$|"
                        # a discipline's own list on the cover's index sheet: "INDEX - STRUCTURAL", "INDEX: FIRE PROTECTION"
                        # (real-set check 2026-11-21: S100-S106 were never read, so the unnumbered S-sheets took no number)
                        r"^\W*(?:INDEX|LIST)\s*[-\u2013\u2014:]\s*[A-Z][A-Z &/]{2,30}?(?:\s+(?:DRAWINGS|SHEETS))?\s*:?\s*$")
SHEET_NO = r"(?:\d{1,4}[-. ])?[A-Z]{1,4}[-. ]?\d{1,3}(?:[.\-]\d{1,3}){0,2}[A-Z]{0,2}"
ENTRY = re.compile(r"^\W{0,2}(?P<num>" + SHEET_NO + r")(?:\s+[-–—]?\s*(?P<title>[A-Z(].{2,}))?$")

# discipline words, for an index group row ("Civil", "STRUCTURAL DRAWINGS") and for a sheet's title
DISCIPLINE_WORDS = [
    ("civil", r"\bCIVIL\b|\bGRADING\b|\bEROSION\b|\bSEDIMENT\w*\b|\bSTORM\s*(?:WATER|DRAIN\w*|SEWER)\b|\bSWPPP\b|"
              r"\bPOLLUTION\s+PREVENTION\b|\bSITE\s+(?:UTILIT\w+|IMPROVEMENT|DEMOLITION|GRADING|PAVING|LAYOUT|DETAILS)\b|"
              r"\bUTILITY\s+PLAN\b|\bPAVING\s+PLAN\b|\bDRAINAGE\s+PLAN\b|\bWATER\s+RETENTION\b|\bSANITARY\s+SEWER\b|"
              r"\bEXISTING\s+CONDITIONS\b|\bROADWAY\b|\bPLAN\s+AND\s+PROFILE\b"),
    ("survey", r"\bSURVEY\b|\bTOPOGRAPHIC\b|\bBOUNDARY\b|\bALTA\b"),
    ("landscape", r"\bLANDSCAP\w*\b|\bPLANTING\b|\bIRRIGATION\b|\bHARDSCAPE\b|\bTREE\s+(?:PROTECTION|PRESERVATION|SURVEY)\b"),
    ("structural", r"\bSTRUCTURAL\b|\bFOUNDATION\s+PLAN\b|\bFRAMING\s+PLAN\b|\bSTRUCT\.?\b"),
    ("architectural", r"\bARCHITECTURAL\b|\bREFLECTED\s+CEILING\b|\bEXTERIOR\s+ELEVATIONS?\b|\bWALL\s+SECTIONS?\b|"
                      r"\bDOOR\s+(?:SCHEDULE|TYPES)\b|\bFINISH\s+(?:PLAN|SCHEDULE)\b|\bBUILDING\s+SECTIONS?\b|\bINTERIOR\s+ELEVATIONS?\b"),
    ("interiors", r"\bINTERIORS\b|\bFURNITURE\s+PLAN\b"),
    ("fire_protection", r"\bFIRE\s+PROTECTION\b|\bFIRE\s+SPRINKLER\b|\bSPRINKLER\s+PLAN\b|\bFIRE\s+ALARM\b|\bFIRE\s+SUPPRESSION\b"),
    ("plumbing", r"\bPLUMBING\b|\bSANITARY\s*(?:&|AND)\s*VENT\b|\bDOMESTIC\s+WATER\b|\bWASTE\s*(?:&|AND)\s*VENT\b"),
    ("mechanical", r"\bMECHANICAL\b|\bHVAC\b|\bSHEET\s+METAL\b|\bDUCTWORK\b"),
    ("electrical", r"\bELECTRICAL\b|\bLIGHTING\s+PLAN\b|\bPOWER\s+PLAN\b|\bONE[- ]LINE\b|\bSINGLE[- ]LINE\b|\bPANEL\s+SCHEDULES?\b"),
    ("telecommunications", r"\bTELECOM\w*\b|\bTECHNOLOGY\b|\bCOMMUNICATIONS?\b|\bLOW\s+VOLTAGE\b|\bAUDIO\s*[-/]?\s*VISUAL\b|\bSECURITY\b"),
    ("life_safety", r"\bLIFE\s+SAFETY\b|\bCODE\s+(?:PLAN|COMPLIANCE|ANALYSIS)\b|\bEGRESS\s+PLAN\b"),
    ("equipment", r"\bFOOD\s*SERVICE\b|\bKITCHEN\s+EQUIPMENT\b"),
    ("general", r"\bGENERAL\b|\bCOVER\s+SHEET\b|\bTITLE\s+SHEET\b"),
]
_DISC_RX = [(d, re.compile(rx)) for d, rx in DISCIPLINE_WORDS]
_GROUP_NAME = re.compile(r"^\W*(?:CIVIL|SURVEY|LANDSCAPE|STRUCTURAL|ARCHITECTURAL|INTERIORS?|FIRE\s+PROTECTION|FIRE\s+ALARM|"
                         r"PLUMBING|MECHANICAL|ELECTRICAL|TELECOM\w*|TECHNOLOGY|GENERAL|LIFE\s+SAFETY|FOOD\s*SERVICE)"
                         r"(?:\s+(?:DRAWINGS|SHEETS|ENGINEERING|INFORMATION))?\W*$")

# plan / sheet types a person asks for by name ("is there a roof plan", "landscape plan", "enlarged restroom plans")
PLAN_TYPES = [
    ("site plan", r"\bSITE\s+(?:PLAN|LAYOUT|IMPROVEMENT\s+PLAN)\b"), ("grading plan", r"\bGRADING\b"),
    ("utility plan", r"\bUTILIT(?:Y|IES)\s+PLAN\b"), ("erosion control plan", r"\bEROSION\b|\bSEDIMENT\b|\bSWPPP\b"),
    ("demolition plan", r"\bDEMO(?:LITION)?\b"), ("landscape plan", r"\bLANDSCAP\w*\b|\bPLANTING\b"),
    ("irrigation plan", r"\bIRRIGATION\b"), ("floor plan", r"\bFLOOR\s+PLANS?\b"),
    ("enlarged plan", r"\bENLARGED\b"), ("reflected ceiling plan", r"\bREFLECTED\s+CEILING\b|\bCEILING\s+PLAN\b|\bRCP\b"),
    ("roof plan", r"\bROOF\s+PLAN\b"), ("roof framing plan", r"\bROOF\s+FRAMING\b"),
    ("foundation plan", r"\bFOUNDATION\s+PLAN\b"), ("framing plan", r"\bFRAMING\s+PLAN\b"),
    ("finish plan", r"\bFINISH\s+(?:FLOOR\s+)?PLAN\b"), ("furniture plan", r"\bFURNITURE\b|\bFF&E\b"),
    ("life safety plan", r"\bLIFE\s+SAFETY\b|\bEGRESS\s+PLAN\b|\bCODE\s+PLAN\b"),
    ("exterior elevations", r"\bEXTERIOR\s+ELEVATIONS?\b"), ("interior elevations", r"\bINTERIOR\s+ELEVATIONS?\b"),
    ("building sections", r"\bBUILDING\s+SECTIONS?\b"), ("wall sections", r"\bWALL\s+SECTIONS?\b"),
    ("details", r"\bDETAILS?\b"), ("door schedule", r"\bDOOR\b.*\bSCHEDULE\b|\bDOOR\s+SCHEDULE\b"),
    ("finish schedule", r"\bFINISH\s+SCHEDULE\b"), ("lighting plan", r"\bLIGHTING\s+PLAN\b"),
    ("power plan", r"\bPOWER\s+PLAN\b"), ("fire alarm plan", r"\bFIRE\s+ALARM\b"),
    ("sprinkler plan", r"\bSPRINKLER\b|\bFIRE\s+PROTECTION\s+PLAN\b"), ("hvac plan", r"\bHVAC\b|\bMECHANICAL\s+PLAN\b|\bSHEET\s+METAL\b"),
    ("plumbing plan", r"\bPLUMBING\s+PLAN\b|\bSANITARY\b|\bDOMESTIC\s+WATER\b|\bWASTE\b"),
    ("specifications", r"\bSPECIFICATIONS?\b"), ("general notes", r"\bGENERAL\s+NOTES\b|\bSTRUCTURAL\s+NOTES\b"),
    ("cover sheet", r"\bCOVER\s+SHEET\b|\bTITLE\s+SHEET\b"), ("schedules", r"\bSCHEDULES?\b"),
]
_PLAN_RX = [(t, re.compile(rx)) for t, rx in PLAN_TYPES]


def discipline_of_words(text: str) -> str:
    up = " ".join(str(text or "").upper().split())
    return next((d for d, rx in _DISC_RX if rx.search(up)), "")


def plan_types_of(text: str) -> list[str]:
    up = " ".join(str(text or "").upper().split())
    return [t for t, rx in _PLAN_RX if rx.search(up)]


# ── the drawing index ───────────────────────────────────────────────────────

def _entries_under(lines, head, sheet) -> list[dict]:
    hx, hy = head.box[0], head.box[3]
    cands = []
    for ln in lines:
        if not ln.box or ln.rot != 0 or ln is head:
            continue
        # a heading centred over its list ("INDEX - STRUCTURAL" over S100...) starts right of the numbers: 0.12 to its left
        # (0.08 missed the real set's structural column by 0.004)
        if not (hy - 0.002 < ln.box[1] < hy + 0.8) or not (hx - 0.12 <= ln.box[0] <= hx + 0.5):
            continue
        m = ENTRY.match(ln.up)
        if not m or not re.search(r"\d", m.group("num")):
            continue
        cands.append((ln, m))
    # columns of sheet numbers: one x, consecutive rows
    cols = defaultdict(list)
    for ln, m in cands:
        key = next((k for k in cols if abs(k - ln.box[0]) < 0.005), ln.box[0])
        cols[key].append((ln, m))
    picked = []
    first_top = None
    for x0 in sorted(cols, key=lambda k: min(c[0].box[1] for c in cols[k])):
        rows = sorted(cols[x0], key=lambda c: c[0].box[1])
        run, runs = [rows[0]], []
        for prev, cur in zip(rows, rows[1:]):
            if cur[0].box[1] - prev[0].box[1] > 0.06:
                runs.append(run)
                run = []
            run.append(cur)
        runs.append(run)
        for run in runs:
            if len(run) < 3:
                continue
            top = run[0][0].box[1]
            if first_top is None:
                if top - hy > 0.12 or abs(x0 - hx) > 0.1:
                    continue
                first_top = top
            elif top - first_top > 0.05 and not (abs(x0 - hx) <= 0.1 and top - hy < 0.8):
                continue
            picked.append(run)
    out = []
    by_i = {ln.i: ln for ln in lines}
    for run in picked:
        x0 = run[0][0].box[0]
        span = (run[0][0].box[1] - 0.06, run[-1][0].box[3])
        groups = [ln for ln in lines if ln.box and abs(ln.box[0] - x0) < 0.006 and span[0] < ln.box[1] < span[1]
                  and not ENTRY.match(ln.up) and not re.search(r"\d", ln.up) and len(ln.up.split()) <= 5]
        for ln, m in run:
            title = (m.group("title") or "").strip()
            if not title:
                right = by_i.get(ln.right)
                if right is not None and right.box and re.search(r"[A-Z]{3,}", right.up) and not ENTRY.match(right.up):
                    title = right.text.strip()
            group = max((g for g in groups if g.box[1] < ln.box[1]), key=lambda g: g.box[1], default=None)
            group_text = group.text.strip() if group is not None else ""
            num = m.group("num").strip()
            # a group row that names a discipline ("Civil", "STRUCTURAL DRAWINGS") decides; a topic group ("CODE
            # COMPLIANCE") does not, the number's designator does
            disc = discipline_of_words(group_text) if _GROUP_NAME.search(group_text.upper()) else ""
            if not disc:
                disc = sheetmeta.parse_number(num).get("discipline", "") or discipline_of_words(title)
            out.append({"number": num, "title": " ".join(title.split())[:120], "group": group_text[:60],
                        "discipline": disc, "listed_on": sheet,
                        "bbox_norm": [round(v, 5) for v in (ln.box if not title else _union(ln.box, (by_i.get(ln.right) or ln).box))]})
    return out


def _union(a, b):
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


def read_index(pages_by_sheet: dict, info: dict) -> list[dict]:
    """Every entry of every drawing index printed in the set (a cover sheet's, and each discipline's own)."""
    from .facts import page_lines
    entries = []
    order = sorted(pages_by_sheet, key=lambda s: (info.get("discipline", {}).get(s) not in ("general", ""), s))
    for sheet in order:
        page = pages_by_sheet.get(sheet) or {}
        if not page.get("lines"):
            continue
        lines = page_lines(page, sheet)
        for ln in lines:
            if ln.box and ln.rot == 0 and INDEX_HEAD.match(ln.up) and len(ln.up) < 50:
                got = _entries_under(lines, ln, sheet)
                if len(got) >= 3:
                    entries += got
    seen, out = {}, []
    for e in entries:
        k = sheet_key(e["number"])
        if k in seen:
            if not seen[k]["title"] and e["title"]:
                seen[k]["title"] = e["title"]
            seen[k].setdefault("also_listed_on", [])
            if e["listed_on"] != seen[k]["listed_on"] and e["listed_on"] not in seen[k]["also_listed_on"]:
                seen[k]["also_listed_on"].append(e["listed_on"])
            continue
        seen[k] = e
        out.append(e)
    return out


# ── the inventory ───────────────────────────────────────────────────────────

def _page_discipline(page: dict) -> tuple[str, int]:
    """The discipline a page's own words name most (a civil sheet whose number was not read prints GRADING, EROSION,
    STORM ...), with its count; ("", 0) when no discipline clearly leads."""
    counts = defaultdict(int)
    for ln in (page or {}).get("lines") or []:
        text = str(ln[0] if isinstance(ln, (list, tuple)) and ln else "").upper()
        for d, rx in _DISC_RX:
            if d != "general" and rx.search(text):
                counts[d] += 1
    if not counts:
        return "", 0
    ranked = sorted(counts.items(), key=lambda kv: -kv[1])
    if ranked[0][1] < 3 or len(ranked) > 1 and ranked[1][1] * 2 > ranked[0][1]:
        return "", 0        # a word or two in passing is no discipline
    return ranked[0][0], ranked[0][1]


def _title_words(text: str) -> set:
    stop = {"AND", "THE", "OF", "PLAN", "PLANS", "SHEET", "FLOOR", "&", "A", "AN", "TO", "FOR", "NEW", "LEVEL"}
    return {w for w in re.findall(r"[A-Z0-9]{2,}", str(text or "").upper()) if w not in stop}


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def _page_order(key: str) -> tuple[str, int]:
    name, _, page = key.partition("#")
    return name, int(page) if page.isdigit() else 1


# ── one resolved identity per sheet ─────────────────────────────────────────
# The number, title, discipline, sheet type and levels every label the model and the UI show is made from, with the
# basis it rests on. The reader's own values stay on the sheet's facts (number, title, discipline) unchanged.

BASIS_CONFIDENCE = {"printed": 0.95, "title_block": 0.85, "title_match": 0.75, "index_position": 0.6, "none": 0.0}
BASIS_NOTE = {"printed": "", "title_block": "number read from the title block text",
              "title_match": "number from the drawing index, matched by its title",
              "index_position": "number from the drawing index", "none": "sheet number not read"}


def _via(basis_text: str) -> str:
    """The basis kind of a number_from_index written before `via` was stored (records of earlier builds)."""
    text = str(basis_text or "")
    return ("title_block" if "title block" in text else "title_match" if "title matches" in text else "index_position")


_TYPE_WORDS = [("schedules_and_diagrams", r"\bSCHEDULES?\b|\bDIAGRAMS?\b|\bRISERS?\b|\bONE[- ]LINE\b"),
               ("details", r"\bDETAILS?\b|\bDETALS\b"), ("sections", r"\bSECTIONS?\b"),
               ("elevations", r"\bELEVATIONS?\b"), ("plans", r"\bPLANS?\b|\bRCP\b"),
               ("general", r"\bNOTES\b|\bCOVER\b|\bTITLE\s+SHEET\b|\bINDEX\b|\bLEGENDS?\b|\bABBREVIATIONS\b|"
                           r"\bCODE\s+ANALYSIS\b|\bPROJECT\s+INFORMATION\b")]


_STAMP = re.compile(r"^\W*(?:(?:100|[1-9]\d)\s*%\s*)?(?:BID\s+SET|BID(?:DING)?\s+DOCUMENTS?|BID\s+PACKAGE|ISSUED?\s+FOR\s+[A-Z ]{3,20}|"
                    r"FOR\s+(?:CONSTRUCTION|PERMIT(?:TING)?|BID(?:DING)?|REVIEW|PRICING|INFORMATION)(?:\s+ONLY)?|NOT\s+FOR\s+"
                    r"(?:CONSTRUCTION|BIDDING)|PRELIMINARY|PERMIT\s+SET|CONSTRUCTION\s+(?:DOCUMENTS?|SET)|CD\s+SET|"
                    r"DESIGN\s+DEVELOPMENT|SCHEMATIC\s+DESIGN|DD\s+SET|SD\s+SET|PROGRESS\s+(?:SET|PRINT)|CHECK\s*SET|"
                    r"CONFORMED\s+SET|RECORD\s+(?:SET|DRAWINGS?)|AS[\s-]BUILTS?|ADDENDUM(?:\s*(?:NO\.?|#)?\s*\d+)?|"
                    r"REVISION(?:\s*(?:NO\.?|#)?\s*\d+)?|DRAFT|VOID|SUPERSEDED)\W*$", re.I)


def is_stamp(text) -> bool:
    """An issue / status stamp ("( Bid Set )", "ISSUED FOR CONSTRUCTION", "100% CD SET", "ADDENDUM 2"), never a title."""
    return bool(_STAMP.match(" ".join(str(text or "").split())))


def type_of_title(title: str) -> str:
    """The sheet type a title's words name first ("FLOOR PLAN AND DETAILS" is plans): a title states it more surely
    than a number's type digit, which only US NCS numbers carry (C2.0 is no elevation)."""
    up = " ".join(str(title or "").upper().split())
    hits = [(m.start(), t) for t, rx in _TYPE_WORDS for m in [re.search(rx, up)] if m]
    if any(t in ("plans", "elevations") for _, t in hits):
        # a drawing view beside a schedule ("ROOM FINISH SCHEDULE & FLOOR FINISH PLAN") is that drawing (live 2026-11-06)
        hits = [h for h in hits if h[1] != "schedules_and_diagrams"]
    return min(hits)[1] if hits else ""


def identity(facts: dict, entry: dict | None = None, page: int | None = None) -> dict:
    """{number, title, discipline, sheet_type, levels, level, basis, confidence, note, label, ...} of one sheet.

    number   the printed number the reader read (basis printed); else the number the drawing index gives the page
             (basis title_block: its number found in the title block text; title_match: its title matches the
             entry's; index_position: the page sits where the index lists the sheet); else none
    title    the drawing index's title when the number came from the index (the reader's title on such a page is
             often the project name: "OPERATIONS" of "EMERGENCY OPERATIONS CENTER"); else the title block's, the
             index entry's when the title block gave none, then the first view title
    discipline  a printed number's designator; for an index number the index entry's (its group row, else its
             designator); then the title's words; then the page's own words
    read     the reader's own number and title, when they differ from these"""
    f = facts or {}
    raw_no = " ".join(str(f.get("number") or "").split())
    raw_title = " ".join(str(f.get("title") or "").split())
    if is_stamp(raw_title):
        raw_title = ""         # an issue / status stamp ("( Bid Set )") read where the title is: no title
    repeated = bool(f.get("title_repeats")) and bool(raw_title)
    generic = not repeated and bool(raw_title) and (is_generic_title(raw_title) or bool(f.get("title_is_table")))
    block_title = raw_title
    if repeated or generic:
        raw_title = ""         # index title, else view title, else none
    views = [" ".join(str(v).split()) for v in f.get("view_titles") or [] if str(v or "").strip() and not is_stamp(v)
             and not is_generic_title(v)]
    nfi = f.get("number_from_index") if isinstance(f.get("number_from_index"), dict) else {}
    if raw_no:
        number, basis = raw_no, "printed"
    elif nfi.get("number"):
        number, basis = str(nfi["number"]), nfi.get("via") or _via(nfi.get("basis"))
    else:
        number, basis = "", "none"
    entry = entry or {}
    index_title = " ".join(str((nfi.get("title") if basis not in ("printed", "none") else entry.get("title")) or "").split())
    if basis not in ("printed", "none") and index_title:
        title, title_basis = index_title, "drawing index"
    elif raw_title:
        title, title_basis = raw_title, "title block"
    elif index_title:
        title, title_basis = index_title, "drawing index"
    elif views:
        title, title_basis = views[0], "view title"
    else:
        title, title_basis = "", ""
    parsed = sheetmeta.parse_number(number) if number else {}
    by_title = discipline_of_words(title)
    by_title = "" if by_title == "general" and basis == "none" else by_title
    index_disc = nfi.get("discipline") or (f.get("discipline_inferred") if nfi.get("number") else "") or ""
    if basis == "printed":
        order = [(f.get("discipline") or parsed.get("discipline"), "sheet number"),
                 (entry.get("discipline"), "drawing index"), (by_title, "sheet title")]
    elif number:
        order = [(index_disc or entry.get("discipline"), "drawing index"), (parsed.get("discipline"), "sheet number"),
                 (by_title, "sheet title"), (f.get("discipline_inferred"), "page text")]
    else:
        order = [(by_title, "sheet title"), (f.get("discipline_inferred"), "page text")]
    discipline, discipline_basis = next(((d, b) for d, b in order if d), ("", ""))
    # the title settles what the letters alone misfile (e2e round 4): an R sheet titled as a roof plan is the roof, not
    # "Resource"; an erosion-control sheet on the E series is civil, not electrical
    if discipline == "resource" and re.search(r"\bROOF", title.upper()):
        discipline, discipline_basis = "architectural", "sheet title"
    elif discipline == "electrical" and re.search(r"\b(?:EROSION|SEDIMENT|SWPPP)\b", title.upper()):
        discipline, discipline_basis = "civil", "sheet title"
    lvls = list(dict.fromkeys([*sheetmeta.levels(title, *views), *(f.get("levels") or [])]))
    label = " — ".join(x for x in (number or (f"page {page}" if page else ""), title) if x)
    out = {"number": number, "title": title, "discipline": discipline, "discipline_basis": discipline_basis,
           "sheet_type": type_of_title(title) or (f.get("sheet_type") if basis == "printed" else "")
           or sheetmeta.sheet_type(parsed.get("sheet_type") or "", *views) or "",
           "levels": lvls, "level": lvls[0] if len(lvls) == 1 else "", "basis": basis,
           "confidence": BASIS_CONFIDENCE[basis], "title_basis": title_basis, "note": BASIS_NOTE[basis],
           "label": label}
    if basis not in ("printed", "none"):
        out["basis_text"] = str(nfi.get("basis") or "")[:200]
    if repeated or generic:
        what = ("is a table's title on this sheet" if f.get("title_is_table") and not is_generic_title(block_title)
                else "labels a part of the sheet")
        out["confidence"] = min(out["confidence"], REPEATED_TITLE_CONFIDENCE)
        if not title:
            out["title_note"] = (REPEATED_TITLE_NOTE if repeated else f"title not read (the title block's '{block_title}' {what})")
        elif repeated and f.get("title_repeat_scope") == "set":
            out["title_note"] = (f"the title block's '{block_title}' is printed as the title of {f['title_repeats']} sheets "
                                 "of the set: not a sheet title")
        elif repeated and f.get("title_repeat_scope") == "boilerplate":
            out["title_note"] = (f"the title block's '{block_title}' is printed on {f['title_repeats']} sheets of the set "
                                 "(the title block's project text): not a sheet title")
        elif repeated:
            out["title_note"] = (f"the title block's '{block_title}' is the same on all {f['title_repeats']} sheets of this "
                                 "file: not a sheet title")
        else:
            out["title_note"] = f"the title block's '{block_title}' {what}: not a sheet title"
    read = {k: v for k, v in (("number", raw_no), ("title", block_title)) if v != out[k]}
    if read:
        out["read"] = {"number": raw_no, "title": block_title}
    return out


# ── titles that are not the sheet's (Plan Indexer fixes 10 and 10c, twinned) ───────────────────────────────
TITLE_REPEAT_MIN_SHEETS = 3
REPEATED_TITLE_CONFIDENCE = 0.75
REPEATED_TITLE_NOTE = "title not read (title block text repeats on every sheet)"
GENERIC_TITLE = re.compile(
    r"^(?:typ(?:ical)?\.?\s+)?(?:details?|graphic\s+scales?(?:\s*\(s\))?|key(?:ed)?\s*notes?|general\s+notes?|"
    r"sheet\s+notes?|plan\s+notes?|notes?|legends?|symbols?(?:\s+legend)?|abbreviations?|north(?:\s+arrow)?|"
    r"scales?|key\s*plan)\s*(?:[(/:\-–|,]\s*[^/:]{0,12})?$", re.I)


# A title block's field label read where the title is ("View Name", "Sheet Title", "Drawing Title", "Project Name"),
# a callout ("SEE A-402", "REFER TO SHEET S-201"), or a legend's title ("UNIT C DOOR LEGEND"): never the sheet's title
# (live test 2026-12-14, a public multifamily set: G-102 read "View Name", AE-101/102 "SEE A-402", A-403/404 "UNIT C
# DOOR LEGEND").
FIELD_LABEL_TITLE = re.compile(
    r"^(?:view|sheet|drawing|dwg\.?|project|plan|job|client|owner|file|page)\s*(?:name|title|no\.?|number|#)\s*[:#]?$|"
    r"^(?:title|name|scale|date|drawn(?:\s+by)?|checked(?:\s+by)?|approved(?:\s+by)?|designed(?:\s+by)?|revisions?|"
    r"issue(?:\s+date)?|project\s+(?:no\.?|number)|job\s+(?:no\.?|number)|seal|stamp|consultant|architect|engineer|"
    r"description|issued\s+for)\s*[:#]?$", re.I)
CALLOUT_TITLE = re.compile(r"^(?:see|refer\s+to|ref\.?|sim(?:ilar)?\.?|typ(?:ical)?\.?\s+see|match\s*line)\b.*"
                           r"(?:\b[A-Z]{1,3}[-.]?\d|sheets?\b|details?\b|plans?\b)", re.I)
LEGEND_TITLE = re.compile(r"\blegends?\s*(?:\([^)]{0,20}\))?$", re.I)


def is_generic_title(text) -> bool:
    """A label of a part of a sheet ("GENERAL NOTES", "KEY PLAN", "TYP. DETAILS", "DOOR LEGEND"), a title block's field
    label ("View Name") or a callout ("SEE A-402"), never a sheet's title."""
    t = " ".join(str(text or "").split()).strip(" .:")
    return bool(t) and bool(GENERIC_TITLE.match(t) or FIELD_LABEL_TITLE.match(t) or CALLOUT_TITLE.match(t)
                            or LEGEND_TITLE.search(t))


def _table_words(text) -> str:
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", str(text or "").upper()).split())


# A title printed identically on this many sheets of the set (any file) is the title block's boilerplate (a project or
# program name, "PROTOTYPES" on every structural sheet), not a sheet's title; a sheet title repeats on 2 or 3 at most.
TITLE_REPEAT_SET_MIN = 4
# …and a title whose words are a printed line on this share of the set's other sheets (at least 3) is the title block's
# project name read on a few sheets only ("PORTERVILLE MULTIFAMILY" on the CALGreen sheets).
TITLE_BOILERPLATE_SHARE = 0.5


def _title_key(text) -> str:
    return " ".join(re.sub(r"[^A-Z0-9&]+", " ", str(text or "").upper()).split())


def mark_repeated_titles(sheets: dict, pages_by_sheet: dict | None = None) -> None:
    """facts.title_repeats = n on a sheet whose title is not its own because it repeats: every one of a file's n (3 or
    more) sheets prints the same title (title_repeat_scope "file"), the same title is on n (4 or more) sheets of the
    set ("set"), or the title is a printed line on most of the set's other sheets ("boilerplate")."""
    by_file = defaultdict(list)
    for key, e in sheets.items():
        by_file[key.split("#", 1)[0]].append(e)
        e["facts"].pop("title_repeats", None)
        e["facts"].pop("title_repeat_scope", None)
    for group in by_file.values():
        titles = {" ".join(str(e["facts"].get("title") or "").upper().split()) for e in group}
        if len(group) >= TITLE_REPEAT_MIN_SHEETS and len(titles) == 1 and "" not in titles:
            for e in group:
                e["facts"]["title_repeats"] = len(group)
                e["facts"]["title_repeat_scope"] = "file"
    by_title = defaultdict(list)
    for e in sheets.values():
        k = _title_key(e["facts"].get("title"))
        if k:
            by_title[k].append(e)
    for group in by_title.values():
        if len(group) >= TITLE_REPEAT_SET_MIN:
            for e in group:
                if not e["facts"].get("title_repeats"):
                    e["facts"]["title_repeats"] = len(group)
                    e["facts"]["title_repeat_scope"] = "set"
    if not pages_by_sheet or len(sheets) < 4:
        return
    printed: dict[str, set] = {}
    for key in sheets:
        page = pages_by_sheet.get(key) or {}
        printed[key] = {_title_key(ln[0]) for ln in page.get("lines") or []
                        if isinstance(ln, (list, tuple)) and ln and str(ln[0]).strip()}
    for key, e in sheets.items():
        k = _title_key(e["facts"].get("title"))
        if not k or e["facts"].get("title_repeats") or len(k) < 6:
            continue
        others = [o for o in sheets if o != key]
        on = sum(1 for o in others if k in printed.get(o, ()))
        if on >= 3 and on >= TITLE_BOILERPLATE_SHARE * len(others):
            e["facts"]["title_repeats"] = on + 1
            e["facts"]["title_repeat_scope"] = "boilerplate"


def mark_table_titles(sheets: dict, part) -> None:
    """facts.title_is_table on a sheet whose title is a table's title or column header on that sheet: the whole title,
    or every one of its " / " (or " | ") parts."""
    names = defaultdict(set)
    for e in part.entities.values():
        if e.get("kind") != "schedule":
            continue
        f = e.get("facts") or {}
        sheet = f.get("sheet")
        for t in [f.get("title"), *(f.get("headers") or [])]:
            if _table_words(t):
                names[sheet].add(_table_words(t))
    for key, e in sheets.items():
        title = str(e["facts"].get("title") or "")
        parts = [_table_words(x) for x in re.split(r"\s+/\s+|\s*\|\s*", title) if _table_words(x)]
        if parts and names.get(key) and (_table_words(title) in names[key] or all(x in names[key] for x in parts)):
            e["facts"]["title_is_table"] = True
        else:
            e["facts"].pop("title_is_table", None)


def resolved_of(facts: dict) -> dict:
    """A sheet's resolved identity (facts.resolved), computed from its facts for a record built before it was stored."""
    r = (facts or {}).get("resolved")
    return r if isinstance(r, dict) else identity(facts or {})


def number_of(facts: dict) -> str:
    """The sheet's number every label uses: the resolved one (printed, else the drawing index's), else ""."""
    return resolved_of(facts).get("number") or ""


def set_identity(entity: dict, entry: dict | None) -> dict:
    """facts.resolved of a sheet entity, its label from it and its resolved number as a search alias."""
    f = entity["facts"]
    ident = identity(f, entry, _page_order(entity["key"])[1])
    f["resolved"] = ident
    if ident["label"] and ident["basis"] != "none":
        entity["label"] = ident["label"]
    elif ident.get("title_note"):
        # an unnumbered sheet is named by its view title, never by the title that was rejected
        entity["label"] = ident["title"] or entity["key"]
    if ident["number"]:
        aliases = f.setdefault("aliases", [])
        if canonical(ident["number"]) not in aliases:
            aliases.append(canonical(ident["number"]))
    return ident


def display_label(ident: dict | None, *, note: bool = True) -> str:
    """"C2.0 — SITE IMPROVEMENT PLAN (number from the drawing index)": the label with its basis when not printed."""
    if not ident:
        return ""
    text = ident.get("label") or ""
    return f"{text} ({ident['note']})" if note and text and ident.get("note") else text


_TB_BASIS = "its sheet number printed in the title block area (read from the page text, not the title block reader)"


def _title_block_hit(lines, open_entries: dict):
    """The index entry whose number this page prints in its title block. The bottom-right title block first, where the
    number may end a longer line ("DRAWING NO  ...-ATCT- A100"); only then the bottom strip, and there only a line that is
    the whole number. The bottom strip also carries elevation / section reference bubbles (real set 2026-11-21: "A203",
    "A200", "A207" at y 0.88 on nine plan sheets were taken for their numbers; the true A100, A102A.1, A102B ended
    the DRAWING NO line at the right)."""
    def keys(ln, last_word):
        out = [sheet_key(ln.up)]
        words = ln.up.split()
        if last_word and len(words) > 1:
            out.append(sheet_key(words[-1]))
        return out
    own = False     # the right-hand block prints a number of its own (A102A.1) that the index does not list
    for right, last_word in ((True, True), (False, False)):
        if not right and own:
            return None     # never a bottom-strip reference bubble in place of the page's own (unlisted) number
        for ln in lines:
            # the right pass reads the title block's corner, not the right column of general notes ("SEE SHEET S260.")
            if not ln.box or not ((ln.box[0] >= 0.75 and ln.box[1] >= 0.80) if right else (ln.box[1] >= 0.82)):
                continue
            for k in keys(ln, last_word):
                if k in open_entries:
                    return (open_entries[k], _TB_BASIS, "title_block")
            words = ln.up.split()
            if right and len(words) > 1 and _OWN_NUMBER.fullmatch(words[-1]) and re.search(r"[A-Z0-9]-\s*$|-", " ".join(words[:-1])):
                own = True
    return None


_OWN_NUMBER = re.compile(r"[A-Z]{1,4}-?\d{1,4}[A-Z]{0,2}(?:[.\-]\d{1,3}[A-Z]?)*")


def build(part, pages_by_sheet: dict, info: dict) -> dict:
    """The inventory block (see the module doc); each sheet entity gets facts.disciplines and, for a page whose number
    was not read, facts.number_from_index / facts.discipline_inferred with the basis."""
    sheets = {e["key"]: e for e in part.entities.values() if e["kind"] == "sheet" and not e["facts"].get("superseded_by")
              and e["key"] in pages_by_sheet}
    try:
        index = read_index(pages_by_sheet, info)
    except Exception as error:   # noqa: BLE001 - the inventory states its index read failed, never fails the part
        index, index_failed = [], f"{type(error).__name__}: {str(error)[:120]}"
    else:
        index_failed = ""
    in_set = {sheet_key(e["facts"].get("number")): k for k, e in sheets.items() if e["facts"].get("number")}
    listed = {sheet_key(x["number"]): x for x in index}
    for x in index:
        x["in_set"] = sheet_key(x["number"]) in in_set
        if x["in_set"]:
            x["sheet_id"] = in_set[sheet_key(x["number"])]
    # pages whose number was not read: matched to an unlisted index entry by the number printed in the page's title
    # block region, then by a title that matches the entry's title; a run left between two numbered pages takes the run
    # of index entries between those numbers only when the counts match exactly. Each match states its basis.
    from .facts import page_lines
    ordered = sorted(sheets, key=_page_order)
    idx_pos = {sheet_key(x["number"]): i for i, x in enumerate(index)}
    matched: dict[str, tuple[dict, str]] = {}
    open_entries = {sheet_key(x["number"]): x for x in index if not x["in_set"]}
    for key in ordered:
        e = sheets[key]
        if e["facts"].get("number") or not open_entries:
            continue
        page = pages_by_sheet.get(key) or {}
        hit = _title_block_hit(page_lines(page, key) if page.get("lines") else [], open_entries)
        if hit is None:
            mine = _title_words(" ".join([str(e["facts"].get("title") or ""), *(e["facts"].get("view_titles") or [])]))
            scored = sorted(((_jaccard(mine, _title_words(x["title"])), k) for k, x in open_entries.items()), reverse=True)
            if mine and scored and scored[0][0] >= 0.6 and (len(scored) == 1 or scored[1][0] < scored[0][0]):
                hit = (open_entries[scored[0][1]], "its title matches the drawing index entry's title", "title_match")
        if hit:
            matched[key] = hit
            open_entries.pop(sheet_key(hit[0]["number"]), None)
            hit[0]["in_set"] = True
    unnumbered = []

    def assign(key, x, basis, row, via="index_position"):
        e = sheets[key]
        x["in_set"], x["sheet_id"], x["matched_by"] = True, key, basis
        e["facts"]["number_from_index"] = {"number": x["number"], "title": x["title"], "basis": basis, "via": via,
                                           "discipline": x.get("discipline") or ""}
        row["number_from_index"] = x["number"]
        row["basis"] = basis
        return x["discipline"]

    def known(key):
        return sheets[key]["facts"].get("number") or (matched[key][0]["number"] if key in matched else "")
    i = 0
    while i < len(ordered):
        if known(ordered[i]):
            if ordered[i] in matched:
                key = ordered[i]
                row = {"sheet_id": key, "page": _page_order(key)[1], "title": sheets[key]["facts"].get("title") or ""}
                entry, basis, via = matched[key]
                disc = assign(key, entry, basis, row, via) or _page_discipline(pages_by_sheet.get(key))[0]
                if disc:
                    sheets[key]["facts"]["discipline_inferred"] = disc
                    row["discipline"] = disc
                unnumbered.append(row)
            i += 1
            continue
        j = i
        while j < len(ordered) and not known(ordered[j]):
            j += 1
        run = ordered[i:j]
        before = sheet_key(known(ordered[i - 1])) if i > 0 else None
        after = sheet_key(known(ordered[j])) if j < len(ordered) else None
        lo = idx_pos.get(before, -1) + 1 if before is not None else 0
        hi = idx_pos.get(after, len(index)) if after is not None else len(index)
        between = [x for x in index[lo:hi] if not x["in_set"]] if (before is None or before in idx_pos) and \
            (after is None or after in idx_pos) else []
        fits = index and len(between) == len(run) and lo <= hi
        if index and not fits and between:
            # the run's pages all read as one discipline (civil words on both) and the index lists exactly that many
            # unplaced sheets of that discipline in the range: those, in order
            discs = {_page_discipline(pages_by_sheet.get(k))[0] for k in run}
            if len(discs) == 1 and "" not in discs:
                same = [x for x in between if x["discipline"] == next(iter(discs))]
                if len(same) == len(run):
                    between, fits = same, True
        for k, key in enumerate(run):
            e = sheets[key]
            disc, n = _page_discipline(pages_by_sheet.get(key))
            row = {"sheet_id": key, "page": _page_order(key)[1], "title": e["facts"].get("title") or ""}
            if fits:
                disc = assign(key, between[k], "the page sits where the drawing index lists this sheet; its printed "
                                               "number was not read", row) or disc
            elif disc:
                row["basis"] = f"page text ({n} line(s) name {disc.replace('_', ' ')} work)"
            if disc:
                e["facts"]["discipline_inferred"] = disc
                row["discipline"] = disc
            unnumbered.append(row)
        i = j
    mark_repeated_titles(sheets, pages_by_sheet)
    mark_table_titles(sheets, part)
    disciplines = defaultdict(list)
    plan_types = defaultdict(list)
    for key in ordered:
        e = sheets[key]
        f = e["facts"]
        number = f.get("number") or (f.get("number_from_index") or {}).get("number") or ""
        entry = listed.get(sheet_key(number)) if number else None
        ident = set_identity(e, entry)
        titles = " ".join([str(f.get("title") or ""), ident["title"], *(str(t) for t in f.get("view_titles") or [])])
        found = []
        if ident["discipline"]:
            found.append((ident["discipline"], ident["discipline_basis"]))
        if f.get("discipline"):
            found.append((f["discipline"], "sheet number"))
        if f.get("discipline_inferred"):
            found.append((f["discipline_inferred"], "number from the drawing index" if f.get("number_from_index")
                          else "page text"))
        if entry and entry.get("discipline"):
            found.append((entry["discipline"], f"drawing index group '{entry.get('group') or entry['discipline']}'"))
        by_title = discipline_of_words(ident["title"] or f.get("title") or "")
        if by_title and by_title != "general":
            found.append((by_title, "sheet title"))
        seen = {}
        for d, basis in found:
            seen.setdefault(d, basis)
        f["disciplines"] = sorted(seen)
        label = number or f"page {_page_order(key)[1]}"
        for d, basis in seen.items():
            disciplines[d].append({"sheet_id": key, "number": label, "title": ident["title"] or f.get("title") or "",
                                   "basis": basis})
        types = plan_types_of(titles) + (plan_types_of(entry["title"]) if entry else [])
        f["plan_types"] = sorted(set(types))
        for t in f["plan_types"]:
            plan_types[t].append(label)
    for e in part.entities.values():
        # superseded pages and pages the inventory did not list keep an identity too: their own read values
        if e["kind"] == "sheet" and not isinstance(e["facts"].get("resolved"), dict):
            set_identity(e, None)
    missing = [x for x in index if not x["in_set"]]
    loose = [r for r in unnumbered if not r.get("number_from_index")]
    for x in missing:
        # pages with no readable number of the same (or an unknown) discipline: the listed sheet may be one of them
        maybe = [f"page {r['page']}" for r in loose if not r.get("discipline") or r.get("discipline") == x["discipline"]]
        if maybe:
            x["maybe_unnumbered_pages"] = maybe[:12]
    not_in_index = [sheets[k]["facts"].get("number") for k in ordered if index and sheets[k]["facts"].get("number")
                    and sheet_key(sheets[k]["facts"]["number"]) not in listed]
    index_disc = defaultdict(list)
    for x in index:
        index_disc[x["discipline"] or "unknown"].append(x["number"])
    return {"disciplines": {d: {"count": len(rows), "sheets": rows[:120]} for d, rows in sorted(disciplines.items())},
            "plan_types": {t: rows[:60] for t, rows in sorted(plan_types.items())},
            "unnumbered": unnumbered[:80],
            "index": {"listed_on": sorted({x["listed_on"] for x in index}), "entries": index[:400],
                      "entries_total": len(index), "by_discipline": dict(index_disc),
                      "missing_from_set": [{k: x.get(k) for k in ("number", "title", "discipline", "group", "listed_on",
                                                                  "bbox_norm", "maybe_unnumbered_pages") if x.get(k) is not None}
                                           for x in missing][:200],
                      "not_in_index": not_in_index[:200], "read": "failed: " + index_failed if index_failed else
                      ("read" if index else "no drawing index printed in the set")},
            "sheets_total": len(sheets)}
