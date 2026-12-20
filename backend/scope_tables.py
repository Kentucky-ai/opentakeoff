"""Scope by trade: every schedule the Plan Indexer pulled from the set, filed under the trades that price it.

The canvas Scope panel reads this (GET /api/projects/{id}/scope-tables). For each trade the project bids it lists the
schedules and legends that trade works from (a room finish schedule for flooring, paint and ceilings; a door schedule
for doors; a lighting fixture schedule for electrical ...), every row with where it was read, whether a takeoff
condition on the canvas already carries its tag, and the spec sections the indexed books file under that trade.

It reads the project record (project_record: schedules and their rows, classified by classify.py) and the
specification index; no plan PDF is opened and no model is called. Filing is a reading aid, not scope responsibility.
The panel exists only with the Plan Indexer (the record's schedules come from it): without it the answer is
``enabled: false`` and the reason, never a partial list.
"""
from __future__ import annotations

import re

# classify.py kind -> the catalog trades (trade_catalog ids) that work from such a schedule.
KIND_TRADES: dict[str, tuple[str, ...]] = {
    "door": ("doors",), "hardware": ("doors",), "window": ("windows",), "glazing": ("glazing", "windows"),
    "lighting_fixture": ("electrical",), "electrical_equipment": ("electrical",), "panel": ("electrical",),
    "conductor": ("electrical",),
    "plumbing_fixture": ("plumbing",), "plumbing_piping": ("plumbing",),
    "mechanical_equipment": ("mechanical",), "air_distribution": ("mechanical",),
    "fire_alarm": ("fire alarm",), "fire_sprinkler": ("fire sprinkler",), "fire": ("fire sprinkler",),
    "low_voltage": ("low voltage",),
    "toilet_accessory": ("specialties",), "specialties": ("specialties",), "signage": ("specialties",),
    "equipment": ("equipment",), "wall_type": ("drywall",), "ceiling": ("acoustical ceiling",),
    "roofing": ("roofing",), "masonry": ("masonry",), "steel": ("structural steel",),
    "structural": ("concrete", "carpentry"), "insulation": ("insulation",), "waterproofing": ("waterproofing",),
    "cladding": ("siding",), "casework": ("casework",), "site": ("sitework",), "landscape": ("landscaping",),
    "demolition": ("demolition",),
}
FINISH_TRADES = ("flooring", "paint", "acoustical ceiling", "wall covering", "drywall", "wood base")
# kinds that are never a trade's working schedule
SKIP_KINDS = {"reference_table", "revisions", "sheet_index", "title_block", "non_schedule", "room_schedule", "keynotes",
              "hanger"}
# A room finish schedule's columns: which column a trade reads, then which codes in it are that trade's.
COLUMNS = {"floor": re.compile(r"\bFLOOR|\bFLR\b", re.I), "base": re.compile(r"\bBASE\b", re.I),
           "wall": re.compile(r"\bWALLS?\b|\bWAINSCOT", re.I), "ceiling": re.compile(r"\bCEIL|\bCLG\b", re.I)}
COLUMN_TRADES = [(rx, ()) for rx in COLUMNS.values()]   # _finish_columns counts these
ACT = re.compile(r"\bACT\b|\bACP\b|ACOUST|\bSAT\b|LAY.?IN|GRID|\bAPC\b", re.I)
GYP = re.compile(r"\bGWB\b|\bGYP|GYPSUM|DRYWALL|\bGB\b", re.I)
WALLCOVER = re.compile(r"\bW\.?C\b|\bVWC\b|WALL ?COVER|WALLPAPER|\bFRP\b", re.I)
WOODBASE = re.compile(r"WOOD|\bWB\b|\bMDF\b", re.I)
NONE = re.compile(r"^(?:-+|N/?A|NONE|EXIST(?:ING)?|EXPOSED|OPEN|\W*)$", re.I)
# a column the Plan Indexer could not name
PLACEHOLDER = re.compile(r"^COL\d+$")
HEADER_WORDS = re.compile(r"^[A-Za-z][A-Za-z #./&()%'-]*$")
# schedules whose rows are not items an estimator counts or measures (a panel's circuits, a wire table)
NOT_ITEMS = {"panel", "conductor", "hardware"}


def _closed(text) -> str:
    """Letter-spaced header lettering closed up ("C K T #" -> "CKT #")."""
    words = str(text or "").split()
    if len(words) > 2 and sum(len(w) == 1 for w in words) >= len(words) - 1:
        words = ["".join(w for w in words if w != "#")] + (["#"] if "#" in words else [])
    return " ".join(words)


def _mark_shape(text) -> str:
    """A mark's shape, character by character ("A" -> "A", "HD-2" -> "AA-9"): a column name and the marks under it differ."""
    return re.sub(r"\d", "9", re.sub(r"[A-Za-z]", "A", str(text or "").strip().upper()))


MARK_HEADS = {"MARK", "TAG", "TYPE", "ID", "NO", "NO.", "ITEM", "KEY", "SYM", "SYMBOL", "CODE", "CKT", "CKT #", "UNIT"}


def _keyed_like_body(headers: list, rows: list[dict]) -> bool:
    """The first row reads as one of the rows under it: its key ("A") has the shape of theirs (B, C, D), so it is the
    schedule's first row, never its printed header (a holdown schedule's row A read as the header and dropped, live
    test 2026-12-15)."""
    def key(r):
        cells = r.get("cells") or {}
        return _closed(cells.get(headers[0]) if headers else "") or str(r.get("key") or "").strip()
    first = key(rows[0])
    if not first or first.upper() in MARK_HEADS:
        return False
    rest = [_mark_shape(key(r)) for r in rows[1:7] if key(r)]
    return bool(rest) and sum(1 for k in rest if k == _mark_shape(first)) * 2 >= len(rest)


def real_headers(headers: list, rows: list[dict]) -> tuple[list, dict, bool]:
    """(headers, rename, drop_first_row). The Plan Indexer names a column it could not read COL<n>, and can leave the
    printed header row as the table's first body row (letter-spaced, two-bank panel schedules: "C K T # | ITEM | A M P S"
    under COL1..COL22). That row becomes the headers (repeats numbered: AMPS, AMPS 2), and a COL<n> column nothing was
    read under is dropped. A table whose first row is data (FCU-1 ...) keeps its headers."""
    headers = [str(h) for h in headers]
    holders = [h for h in headers if PLACEHOLDER.match(h)]
    if not holders:
        return headers, {}, False
    rename, drop = {}, False
    if rows and len(holders) >= 2:
        first = {h: _closed((rows[0].get("cells") or {}).get(h)) for h in headers}
        filled = [w for w in first.values() if w]
        if len(filled) >= 3 and all(HEADER_WORDS.match(w) for w in filled) and not _keyed_like_body(headers, rows):
            seen: dict[str, int] = {}
            for h in headers:
                base = re.sub(r"\s*#$", "", first.get(h) or "").strip().upper()
                if base:
                    seen[base] = seen.get(base, 0) + 1
                    rename[h] = base if seen[base] == 1 else f"{base} {seen[base]}"
            drop = True
    body = rows[1:] if drop else rows
    used = {k for r in body for k, v in (r.get("cells") or {}).items() if str(v or "").strip()}
    out = [rename.get(h, h) for h in headers if h in rename or not PLACEHOLDER.match(h) or h in used]
    return out, rename, drop


# Words a schedule prints in its column headings (frontend lib/scheduleTableView.js COLUMN_WORDS, the same rule).
COLUMN_WORDS = set((
    "NO NUMBER NUM MARK TAG ID TYPE SIZE WIDTH HEIGHT WD HT HGT THK THICK THICKNESS NOTES NOTE REMARKS REMARK COMMENTS "
    "DESCRIPTION DESC MATERIAL MATL MAT FINISH FIN FRAME FR DOOR DR WINDOW WIN PANEL LEAF HARDWARE HDWR HDW HW SET GROUP "
    "ROOM NAME QTY QUANTITY LOCATION LOC DETAIL DETAILS DET HEAD JAMB SILL MANUFACTURER MFR MFG MODEL CATALOG COLOR FIRE "
    "RATING RATED LABEL GLAZING GLASS OPERATION ELEV ELEVATION AREA FLOOR BASE WALL WALLS CEILING CLG HR MIN REF SHEET "
    "OF AND X").split())


def _head_words(text) -> list[str]:
    return [w for w in re.split(r"[^A-Z0-9#]+", re.sub(r"['’]", "", str(text or "").upper())) if w]


def header_repeat(headers: list, key, cells: dict) -> bool:
    """A body row that is the header printed again inside the table (a schedule continued down the sheet, or one per
    unit block): "NUMBER | TYPE | SIZE | SIZE | NOTES". Two or more filled cells, no digit, every word a heading word (the
    table's own or a common column word), and one cell reading as one of the table's headings (or three cells or more).
    Stress test 2026-12-15: such rows were Unit B's and Unit C's extra rows and reached the estimate as
    "DR-TYPE SIZExSIZE"; the Plan Indexer hands them over as rows, so they are left out here."""
    texts = [str(v or "").strip() for v in (cells or {}).values()]
    if not any(texts) and str(key or "").strip():
        texts = [str(key).strip()]
    filled = [t for t in texts if t]
    if len(filled) < 2 or any(re.search(r"\d", t) for t in filled):
        return False
    named = {" ".join(_head_words(re.sub(r"\s+\d+$", "", str(h)))) for h in headers or []} - {""}
    vocab = COLUMN_WORDS | {w for h in named for w in h.split()}
    if not all(_head_words(t) and all(w in vocab for w in _head_words(t)) for t in filled):
        return False
    return len(filled) >= 3 or any(" ".join(_head_words(t)) in named for t in filled)


_NOT_A_HEADING = re.compile(r"^(?:NOTES?|SEE|TYP(?:ICAL)?|PROVIDE|REFER|ALL|UNLESS|REMARKS?|LEGEND|(?:GRAND |SUB-? ?)?TOTALS?)\b"
                            r"|^\*|^\d+[.)]\s")


def subheading(key, cells: dict) -> str:
    """The sub-heading printed across a schedule that starts a block of its rows ("STANDARD PLAN" / "ADAPTABLE PLAN",
    "UNIT A", "FIRST FLOOR"), else "": one filled cell (or the key alone), two words or more in capitals, a title rather
    than a mark or a note (frontend lib/scheduleTableView.js subheadingText, the same rule)."""
    filled = [str(v or "").strip() for v in (cells or {}).values() if str(v or "").strip()]
    k = str(key or "").strip()
    text = filled[0] if len(filled) == 1 else (k if not filled else "")
    if not text or (k and k.upper() != text.upper()) or re.search(r"[a-z]", text) or len(text) > 40:
        return ""
    if _NOT_A_HEADING.search(text) or not re.search(r"[A-Z]{3}", text) or not re.fullmatch(r"[A-Z][A-Z0-9 &/'.(),-]*", text):
        return ""
    return text if len(text.split()) >= 2 else ""


def _blocks(facts: list) -> list:
    """(rid, facts, block) per row, the sub-heading rows left out: each row's block is the sub-heading above it, or the
    reader's own section. Stress test 2026-12-15: a door schedule's STANDARD PLAN and ADAPTABLE PLAN blocks each list
    B-01 .. B-04; read as one block the adaptable doors were duplicates and A 2'-6" counted 2 doors, not 3."""
    out, block = [], ""
    for rid, rf in facts:
        head = subheading(rf.get("key"), rf.get("cells"))
        if head:
            block = head
            continue
        out.append((rid, rf, str(rf.get("section") or "").strip() or block))
    return out


def _column_trades(column: str, code: str) -> tuple[str, ...]:
    if NONE.match(code.strip()):
        return ()
    if column == "floor":
        return ("flooring",)
    if column == "base":
        return ("wood base",) if WOODBASE.search(code) else ("flooring",)
    if column == "wall":
        return (("wall covering",) if WALLCOVER.search(code) else ()) + (("drywall",) if GYP.search(code) else ()) + ("paint",)
    if column == "ceiling":
        if ACT.search(code):
            return ("acoustical ceiling",)
        return (("drywall",) if GYP.search(code) else ()) + ("paint",)
    return ()


# A finish legend's row, by what its text names.
ROW_WORDS = [
    (re.compile(r"CARPET|\bCPT|VINYL|\bLVT|\bVCT|\bLVP|RESILIENT|RUBBER (?:BASE|FLOOR|TILE)|TERRAZZO|EPOXY|SEALED CONC|"
                r"POLISHED CONC|\bTILE\b|PORCELAIN|CERAMIC|\bQUARRY|LINOLEUM|WOOD FLOOR|HARDWOOD|LAMINATE", re.I),
     ("flooring",)),
    (re.compile(r"\bPAINT|COATING|\bSTAIN\b|PRIMER|ENAMEL|EPOXY PAINT", re.I), ("paint",)),
    (re.compile(r"CEILING|ACOUSTIC|\bACT\b|\bACP\b|\bGRID\b", re.I), ("acoustical ceiling",)),
    (re.compile(r"WALL ?COVER|WALLPAPER|\bVWC\b|FRP\b", re.I), ("wall covering",)),
    (re.compile(r"GYPSUM|DRYWALL|\bGWB\b|\bGYP\b", re.I), ("drywall",)),
    (re.compile(r"WOOD BASE|\bWB\b", re.I), ("wood base",)),
]
PANEL_TITLE = re.compile(r"\bPANEL\s*(?:BOARD|SCHEDULE|[A-Z0-9]{1,4}\b)|\bPANELBOARD|\bLOAD\s*CENTER|\bSWITCHBOARD", re.I)
# A table that is a code or reference table (VOC limits, a code table) even when its rows name materials.
REFERENCE_TITLE = re.compile(r"^\s*TABLE\s+[\d.]+|\bVOC\b|\bLIMITS?\b|\bCODE\b|\bCBC\b|\bIBC\b|\bCALGREEN", re.I)
CONCRETE_WORDS = re.compile(r"FOOTING|FOUNDATION|REINFORC|REBAR|CONCRETE|SLAB|PIER|PILE|GRADE BEAM|ANCHOR BOLT", re.I)
# an engineering calculation box (fault current, load calc): worked numbers, not things to buy or install
CALC_TABLE = re.compile(r"\bCALC(?:ULATIONS?|S)?\b|SQRT|\w\s*=\s*\[", re.I)
# a name for a table whose title the Plan Indexer did not read, from what its columns say it is (as printed on plans)
UNTITLED = {"lighting_fixture": "LUMINAIRE SCHEDULE", "electrical_equipment": "ELECTRICAL DEVICES",
            "mechanical_equipment": "EQUIPMENT SCHEDULE", "room_finish": "FINISH SCHEDULE"}
# columns that name a luminaire schedule or a wiring-device legend when the title was not read
LIGHT_COLS = re.compile(r"LUMEN|\bLAMPS?\b|\bCCT\b|LUMINAIRE|\bFIXTURE", re.I)
POWER_COLS = re.compile(r"\bVOLT|\bHP\b|\bMCA\b|\bAMPS?\b|\bMODEL\b|\bPHASE\b", re.I)
DEVICE_COLS = re.compile(r"WIRING DEVICE|RECEPTACLE", re.I)
WOOD_WORDS = re.compile(r"HEADER|SHEAR ?WALL|NAILING|JOIST|RAFTER|TRUSS|STUD|HOLD ?D?OWN|SHEATHING|\bLVL\b|\bGLB\b|"
                        r"\bDF\b|\b[24]X\d", re.I)
ntag = lambda s: re.sub(r"[\s\-._]+", "", str(s or "").upper())   # noqa: E731


TAGLIKE = re.compile(r"^[A-Z]{1,5}(?:[- ]?[A-Z]?[- ]?\d{1,3}[A-Z]?|-[A-Z]{1,2})\b")


def pivot(headers: list, rows: list[dict]) -> tuple[list, list[dict]] | None:
    """A schedule printed one column per unit (MEP equipment: RTU-1, RTU-2 across, attributes down) as one row per unit,
    else None. Read off the columns: two or more look like tags while the row keys do not."""
    tags = [h for h in headers if TAGLIKE.match(str(h).strip().upper())]
    keys = [str(r.get("key") or "") for r in rows]
    if not tags or len(keys) < 3 or sum(1 for k in keys if TAGLIKE.match(k.upper())) > len(keys) // 4:
        return None
    label_col = next((h for h in headers if h not in tags and any(str((r.get("cells") or {}).get(h) or "").strip()
                                                                   for r in rows)), None)
    # every attribute row is kept: two rows read alike ("CL" twice) are CL and CL 2, never one overwriting the other
    names, count = [], {}
    for r in rows:
        name = str((r.get("cells") or {}).get(label_col) or r.get("key") or "").strip() if label_col else r.get("key")
        if name:
            count[name] = count.get(name, 0) + 1
            name = name if count[name] == 1 else f"{name} {count[name]}"
        names.append(name)
    out = []
    for t in tags:
        cells = {}
        for r, name in zip(rows, names):
            val = str((r.get("cells") or {}).get(t) or "").strip()
            if name and val:
                cells[name] = val
        out.append({"key": str(t).strip(), "cells": cells, "sheet": rows[0].get("sheet"),
                    "cell_bbox": {k: v for k, v in (rows[0].get("cell_bbox") or {}).items() if k == t}})
    return [label_col or "", *tags], out


def _finish_columns(headers) -> bool:
    """A room finish schedule by its columns (FLOOR, BASE, WALLS, CEILING), whatever its title was classified as."""
    hit = {i for col in headers or [] for i, (rx, _) in enumerate(COLUMN_TRADES) if rx.search(str(col))}
    return len(hit) >= 2


def untitled_name(headers: list) -> str:
    """A name for a table whose title the Plan Indexer did not read, from its columns alone ("" when they do not say)."""
    cols = " | ".join(str(h.get("text") or h.get("name") or "") if isinstance(h, dict) else str(h) for h in headers or [])
    if CALC_TABLE.search(cols):
        return "CALCULATION"
    if LIGHT_COLS.search(cols) or (re.search(r"\bWATTS?\b", cols, re.I) and re.search(r"CATALOG", cols, re.I)
                                   and not POWER_COLS.search(cols)):
        return "LUMINAIRE SCHEDULE"
    if DEVICE_COLS.search(cols):
        return "ELECTRICAL DEVICES"
    return ""


DOOR_TITLE = re.compile(r"\bDOOR\s+(?:AND\s+FRAME\s+|&\s*FRAME\s+)?SCHEDULE\b", re.I)
DOOR_COL = re.compile(r"^\s*(?:MARK|NO\.?|NUMBER|DOOR(?:\s+(?:NO\.?|NUMBER|TYPE|SIZE))?|TYPE|WIDTH|HEIGHT|SIZE|FRAME(?:\s+TYPE)?|"
                      r"HARDWARE(?:\s+SET)?|HDW|MATERIAL|THICKNESS|THK|FIRE\s+RATING|RATING)\s*$", re.I)


def table_kind(kind: str, title: str, headers: list, sample: str) -> str:
    """The classified kind, corrected where the title or columns plainly say otherwise."""
    # a table titled DOOR SCHEDULE with door columns is a door schedule, whatever the record filed it as (stress test
    # 2026-12-15: A-601's NUMBER | TYPE | WIDTH | HEIGHT | NOTES came back as a room schedule / reference table, no pill)
    if kind != "door" and DOOR_TITLE.search(title or "") and sum(bool(DOOR_COL.search(str(h))) for h in headers) >= 2:
        return "door"
    if kind in ("material", "finish", "room_finish", "equipment") and REFERENCE_TITLE.search(title or ""):
        return "reference_table"
    if kind != "panel" and not re.search(r"SCHEDULE", title or "", re.I) and CALC_TABLE.search(" ".join([title or "", *map(str, headers)])):
        return "reference_table"
    if not (title or "").strip() and kind in ("equipment", "casework", "material", "specialties"):
        cols = " | ".join(map(str, headers))
        if LIGHT_COLS.search(cols) or (re.search(r"\bWATTS?\b", cols, re.I) and re.search(r"CATALOG", cols, re.I)
                                       and not POWER_COLS.search(cols)):
            return "lighting_fixture"
        if DEVICE_COLS.search(cols):
            return "electrical_equipment"
    if kind in ("material", "finish") and _finish_columns(headers):
        return "room_finish"
    if kind == "equipment" and not re.search(r"EQUIP|APPLIANCE|KITCHEN", title or "", re.I):
        kind = "structural" if WOOD_WORDS.search(title + " " + sample) or CONCRETE_WORDS.search(title) else kind
    if kind in ("structural", "steel"):
        text = f"{title} {sample}"
        if CONCRETE_WORDS.search(title):
            return "structural:concrete"
        if WOOD_WORDS.search(text):
            return "structural:carpentry"
        return "steel" if kind == "steel" else "structural"
    return kind


def _row_trades(kind: str, title: str, headers: list, cells: dict) -> dict[str, list[str]]:
    """trade -> the cell texts that trade reads in this row ([] = the whole row)."""
    if kind == "structural:concrete":
        return {"concrete": []}
    if kind == "structural:carpentry":
        return {"carpentry": []}
    if kind in KIND_TRADES:
        if kind == "panel" and not PANEL_TITLE.search(title or ""):
            return {}
        return {t: [] for t in KIND_TRADES[kind]}
    if kind == "room_finish":
        out: dict[str, list[str]] = {}
        for col, text in (cells or {}).items():
            column = next((name for name, rx in COLUMNS.items() if rx.search(str(col))), None)
            code = str(text or "").strip()
            if column and code:
                for t in _column_trades(column, code):
                    out.setdefault(t, []).append(code)
        return out
    if kind in ("material", "finish"):
        text = " ".join(str(v) for v in (cells or {}).values())
        found = [t for rx, ts in ROW_WORDS if rx.search(text) for t in ts]
        return {t: [] for t in dict.fromkeys(found)} if found else {t: [] for t in ("flooring", "paint")}
    return {}


def _union(boxes):
    """One box (page fractions, x0 y0 x1 y1) around a row's cells, else None."""
    good = [b for b in boxes if isinstance(b, (list, tuple)) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b)]
    if not good:
        return None
    return [min(b[0] for b in good), min(b[1] for b in good), max(b[2] for b in good), max(b[3] for b in good)]


def _spec_sections(project_id: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    try:
        from specifications import storage
        from specifications.trades import trades_of
    except Exception:   # noqa: BLE001 - no specification index in this build
        return out
    try:
        for row in storage.source_entries(project_id):
            generation = storage.load(project_id, row["sha256"])
            if generation is None:
                continue
            for s in generation.sections:
                for t in trades_of(s.number, s.title):
                    out.setdefault(t, []).append({"section_id": s.id, "number": s.number or "", "title": s.title,
                                                  "book": row.get("name") or ""})
    except Exception:   # noqa: BLE001 - a broken book leaves the plans' tables standing
        return out
    return out


def build(project_id: str, project: dict, record: dict, annotations: dict, *, company_trades=(), questions=(),
          graph=None) -> dict:
    """``graph`` (the Plan Indexer's sheet graph) adds each row's count on the plans (schedule_counts)."""
    import trade_catalog
    entities = (record or {}).get("entities") or {}
    conditions = [c for c in (annotations or {}).get("conditions") or [] if isinstance(c, dict)]
    by_tag: dict[str, list[dict]] = {}
    for c in conditions:
        if c.get("finish_tag"):
            by_tag.setdefault(ntag(c["finish_tag"]), []).append(c)
    unresolved = {}
    for u in (record or {}).get("unresolved") or []:
        if str(u.get("entity_id") or "").startswith("row:"):
            unresolved.setdefault(u["entity_id"], []).append({"kind": u.get("kind"), "why": u.get("why")})
    open_q = [q for q in questions or [] if q.get("status") in (None, "", "open")]

    def question_for(key: str, label: str):
        k = str(key or "").strip()
        if len(ntag(k)) < 2:
            return None
        rx = re.compile(r"(?<![A-Z0-9])" + re.escape(k.upper()) + r"(?![A-Z0-9])")
        for q in open_q:
            if rx.search(str(q.get("title") or "").upper()):
                return q.get("id")
        return None

    def sheet_number(sheet_id) -> str:
        ent = entities.get(f"sheet:{sheet_id}") or {}
        num = str((ent.get("facts") or {}).get("number") or "").strip()
        return num or str(ent.get("label") or "").split(" — ")[0].strip()

    trades: dict[str, dict] = {}
    seen: dict[tuple, dict] = {}     # the same table printed on several sheets (one per plan variant) lists once
    for eid, ent in sorted(entities.items()):
        if not eid.startswith("schedule:"):
            continue
        f = ent.get("facts") or {}
        title = str(f.get("title") or "")
        headers = list(f.get("headers") or [])
        keys = tuple(str(((entities.get(r) or {}).get("facts") or {}).get("key") or "") for r in f.get("row_ids") or [])
        sample = " ".join(keys[:8])
        kind = table_kind(str(f.get("kind") or ""), title, headers, sample)
        if kind in SKIP_KINDS:
            continue
        shown = title.strip() or untitled_name(headers) or UNTITLED.get(kind) or (kind.split(":")[0].replace("_", " ").upper() + " SCHEDULE")
        same = (re.sub(r"\W+", "", title.upper()), tuple(headers), keys)
        sheet_no = str(f.get("sheet_number") or "") or sheet_number(f.get("sheet"))
        if same in seen:
            for g in seen[same].values():
                if sheet_no and sheet_no not in g["also_on"] and sheet_no != g["sheet_number"]:
                    g["also_on"].append(sheet_no)
            continue
        groups: dict[str, dict] = {}
        seen[same] = groups
        facts = [(rid, (entities.get(rid) or {}).get("facts") or {}) for rid in f.get("row_ids") or [] if entities.get(rid)]
        before = list(headers)
        headers, rename, drop = real_headers(headers, [rf for _, rf in facts])
        if headers == before:
            pass
        elif rename or drop:
            facts = [(rid, {**rf, "cells": {rename.get(k, k): v for k, v in (rf.get("cells") or {}).items()
                                            if rename.get(k, k) in headers}})
                     for rid, rf in (facts[1:] if drop else facts)]
        else:
            facts = [(rid, {**rf, "cells": {k: v for k, v in (rf.get("cells") or {}).items() if k in headers}})
                     for rid, rf in facts]
        facts = [(rid, rf) for rid, rf in facts if not header_repeat(headers, rf.get("key"), rf.get("cells"))]
        turned = pivot(headers, [rf for _, rf in facts]) if kind in KIND_TRADES and kind not in NOT_ITEMS and not rename else None
        if turned:
            headers, pivoted = turned
            facts = [(f"{eid}:col:{ntag(rf['key'])}", rf) for rf in pivoted]
        for rid, rf, block in (_blocks(facts) if not turned else [(rid, rf, "") for rid, rf in facts]):
            cells = rf.get("cells") or {}
            for t, codes in _row_trades(kind, title, headers, cells).items():
                taken = [c for code in (codes or [rf.get("key")]) for c in by_tag.get(ntag(code), [])]
                g = groups.setdefault(t, {"schedule_id": eid, "title": shown, "kind": kind, "sheet": f.get("sheet"),
                                          "sheet_number": sheet_no, "also_on": [], "headers": headers, "rows": [],
                                          "items": kind not in NOT_ITEMS})
                g["rows"].append({
                    "id": rid, "key": rf.get("key") or "", "cells": cells, "codes": codes,
                    "sheet": rf.get("sheet") or f.get("sheet"), "bbox": _union((rf.get("cell_bbox") or {}).values()),
                    "conditions": sorted({c["id"] for c in taken}),
                    "question_id": question_for(rf.get("key"), title),
                    "unresolved": unresolved.get(rid, []),
                    **({"block": block} if block else {}),
                })
        for t, g in groups.items():
            trades.setdefault(t, {"trade": t, "label": trade_catalog.label_for(t), "tables": [], "specs": []})["tables"].append(g)

    if graph:
        _add_plan_counts(trades, graph, record)

    specs = _spec_sections(project_id)
    for t, sections in specs.items():
        trades.setdefault(t, {"trade": t, "label": trade_catalog.label_for(t), "tables": [], "specs": []})["specs"] = sections[:40]

    bid = set(trade_catalog.project_trades(project)) | set(company_trades or ())
    rows = []
    for t, v in trades.items():
        n = sum(len(g["rows"]) for g in v["tables"])
        done = sum(1 for g in v["tables"] for r in g["rows"] if r["conditions"])
        v.update(bid=t in bid, rows=n, taken_off=done)
        v["tables"].sort(key=lambda g: (str(g["sheet_number"]), g["title"]))
        if v["tables"] or (v["bid"] and v["specs"]):
            rows.append(v)
    rows.sort(key=lambda v: (not v["bid"], -v["rows"], v["label"]))
    tables = sum(1 for e in entities if e.startswith("schedule:"))
    return {"schema": "opentakeoff.scope_tables.v1", "enabled": True, "trades": rows,
            "tables_read": tables, "sheets_read": sum(1 for k in entities if k.startswith("sheet:")),
            "bid_trades": sorted(bid),
            "notice": "Filed by what each schedule is (classify.py) and the spec section numbers. A reading aid, not "
                      "scope responsibility: who furnishes and installs is in the documents."}


def _add_plan_counts(trades: dict, graph: dict, record: dict) -> None:
    """Each row's tag counted on its trade's plans (schedule_counts), and the quantity the schedule itself states."""
    import schedule_counts
    from modules.estimator_guide.engines.record_questions import DISCIPLINE
    for t, v in trades.items():
        keys = {c for g in v["tables"] for r in g["rows"] for c in (r["codes"] or [r["key"]]) if c}
        if not keys:
            continue
        counts = schedule_counts.plan_counts(graph, record, keys, DISCIPLINE.get(t, ()))
        for g in v["tables"]:
            for r in g["rows"]:
                if r["codes"]:
                    continue       # a finish code is measured as area, never counted
                r["plans"] = counts.get(schedule_counts.norm(r["key"])) or {"n": 0, "sheets": [], "marks": [], "left_out": {}}
                q = schedule_counts.scheduled_qty(g["headers"], r["cells"])
                if q is not None:
                    r["scheduled_qty"] = q
