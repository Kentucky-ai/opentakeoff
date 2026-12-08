"""Door and window openings for wall finishes, and the painter's door/frame/trim items, from the schedules and the plans.

owner 2026-10-18: "trim and casework around doors and windows i assume is huge for painters". wall_finish_takeoff ran
each room's perimeter x ceiling height with no opening taken out, and nothing counted the door leaves and frames a painter
prices. This module reads, without any model call:

  schedules   the door schedule (and a window / storefront schedule where the index read one), found by title OR by its
              columns: the Set R door schedule was indexed as kind "room-finish" with no title.
  sizes       WIDTH/HEIGHT, DOOR SIZE W/H, or SIZE "3'-0\" x 7'-0\"". A row without a size carries the stated standard
              3'-0" x 7'-0" (DEFAULT_DOOR) and says so: an allowance, never silent.
  door tags   the schedule marks drawn on a plan, told from room tags by the SYMBOL around the text. On Office Bank and
              Set G the door marks ARE the room numbers (door 105 serves room 105) and the plan index lists both as
              rooms; the door tag is a circle or ellipse, the room tag a box. The symbol is read by casting rays from the
              text centre onto the sheet's strokes (Set G draws every ellipse as loose one-segment strokes, so a
              figure-by-figure test finds nothing).
  register    finish plans rarely carry door tags (Office A801, Set G's finish plan): the tags are read on the
              floor plan that does, and moved onto the finish plan through the room tags both sheets share (scale +
              offset, fitted on the shared rooms, refused when they disagree by more than a foot).
  rooms       a door tag sits at its door. The wall nearest the tag is the door's wall; the room ring on each side of it
              (probing across the wall) gets the opening. Each face of an interior wall is a different room's run, so a
              door between two rooms deducts from both; an exterior door deducts from the one room inside.

Everything is page fractions in the sheet's visual frame unless named _pt or _ft.
"""
from __future__ import annotations

import math
import re
from collections import Counter

DEFAULT_DOOR = (3.0, 7.0)          # the stated standard opening when a row gives no size (an allowance, always reported)
TAG_REACH_FT = 5.0                 # a door tag farther than this from every room ring places nothing
ACROSS_WALL_FT = 2.2               # probe this far across the door's wall for the room on the other side
REGISTER_TOL_FT = 1.0              # shared room tags must agree within this after the fit
_DEBUG = False
TAG_SHEETS_MAX = 4                 # other plan sheets read for door tags when the floor sheet has none

_DOOR_TITLE = re.compile(r"\bDOOR\b.*\bSCHEDULE\b|\bDOOR\s*(?:&|AND)\s*FRAME\b|\bOPENING\s+SCHEDULE\b", re.I)
_WINDOW_TITLE = re.compile(r"\b(WINDOW|STOREFRONT|GLAZ(?:ING|ED)\s+(?:OPENING|TYPE))S?\b.*\b(SCHEDULE|TYPES?)\b", re.I)
_MARK_HEADS = ("MARK", "DOOR NO.", "DOOR NO", "DOOR NUMBER", "DOOR #", "NO.", "NUMBER", "TAG", "WINDOW", "WINDOW NO.", "TYPE")
_PAINTED = re.compile(r"\bP(?:AIN)?T(?:ED|\.)?\b|\bP-?\d|\bPAINT|\bPRIME[DR]?\b|FIELD\s+P", re.I)
_NOT_PAINTED = re.compile(r"PRE-?\s?FIN|FACTORY|ANODI[ZS]|STAIN|VARNISH|PLASTIC\s+LAM|\bP\.?\s?LAM|\bHPL\b|VENEER|"
                          r"CLEAR\s+(?:COAT|FINISH)|POWDER|KYNAR|MILL\s+FIN|\bSS\b|STAINLESS|EXISTING|\bN\.?I\.?C\b", re.I)
_HOLLOW_METAL = re.compile(r"\bH\.?\s?M\.?\b|HOLLOW\s+METAL|\bSTEEL\b|\bSTL\b|\bMETAL\b", re.I)
_WOOD = re.compile(r"\bW(?:OO)?D\.?\b|\bS\.?C\.?(?:W\.?D\.?)?\b|SOLID\s+CORE|\bSCWD\b", re.I)
_ALUM_GLASS = re.compile(r"ALUM|GLASS|\bSTG\b|STOREFRONT|\bGL\.?\b", re.I)
_EXISTING = re.compile(r"\bEXIST(?:ING)?\b|\bE\.?T\.?R\b", re.I)
_TO_REMAIN = re.compile(r"\bTO\s+REMAIN\b|\bE\.?T\.?R\b|\bEXIST(?:ING)?\s+DOOR\s+(?:AND|&)\s+FRAME\b", re.I)
_CASING = re.compile(r"\bCASING\b|\bTRIM\b", re.I)
_BLANK = re.compile(r"^\s*(-+|N/?A|NONE|—)?\s*$", re.I)


def existing_parts(cells: dict) -> tuple[bool, list[str]]:
    """(existing to remain, [parts the row calls existing]) of one door schedule row.

    An opening is existing to remain when the row says so ("EXISTING TO REMAIN", ETR) or every part it states is existing:
    no new leaf, frame or hardware set. A row that keeps the existing leaf but gives a numbered hardware set or a new frame
    is an opening with work on it (live 2026-10-28, a bank renovation's A6.01: every leaf EXISTING, eight rows with new
    hardware sets and 108A a new hollow-metal frame; all nine were dropped as existing and the doors takeoff counted none)."""
    parts = []
    for part, needles in (("door", (("DOOR", "MAT"), ("DOOR", "TYPE"), ("MATERIAL",), ("SIZE",))),
                          ("frame", (("FRAME", "TYPE"), ("FRAME", "MAT"), ("FRAME",))),
                          ("hardware", (("HARDWARE",), ("HDW",), ("HW",)))):
        for needle in needles:
            v = next((t for h, t in cells.items() if t and all(n in h.upper() for n in needle)
                      and not (part == "door" and ("FRAME" in h.upper() or "HARDWARE" in h.upper()))), "")
            if v:
                if _EXISTING.search(v):
                    parts.append(part)
                break
    text = " ".join(cells.values())
    if _TO_REMAIN.search(text):
        return True, parts or ["door", "frame"]
    if not _EXISTING.search(text):
        return False, []
    new_hw = any(t and not _BLANK.match(t) and not _EXISTING.search(t) for h, t in cells.items()
                 if any(n in h.upper() for n in ("HARDWARE", "HDW", "HW SET", "HW GROUP")) and "FINISH" not in h.upper())
    new_frame = any(t and not _BLANK.match(t) and not _EXISTING.search(t) for h, t in cells.items()
                    if "FRAME" in h.upper() and any(n in h.upper() for n in ("TYPE", "MAT")))
    return not (new_hw or new_frame), parts


def feet(text) -> float | None:
    """3' - 1 1/8" / 7'-0" / 6' -> feet; a bare number of inches ("36\"") too."""
    t = str(text or "").replace("’", "'").replace("”", '"')
    m = re.search(r"(\d+(?:\.\d+)?)\s*'\s*-?\s*(?:(\d+)(?:\s+(\d+)/(\d+))?\s*(?:(\d+)/(\d+))?)?\s*\"?", t)
    if m:
        inch = float(m.group(2) or 0)
        if m.group(3):
            inch += float(m.group(3)) / float(m.group(4))
        elif m.group(5):
            inch += float(m.group(5)) / float(m.group(6))
        return round(float(m.group(1)) + inch / 12, 3)
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*\"\s*", t)
    return round(float(m.group(1)) / 12, 3) if m else None


def size_pair(text) -> tuple[float, float] | None:
    """3'-0" x 7'-0" x 1-3/4" -> (3.0, 7.0)."""
    parts = re.split(r"\s*[xX×]\s*", str(text or ""))
    if len(parts) < 2:
        return None
    w, h = feet(parts[0]), feet(parts[1])
    return (w, h) if w and h else None


def _cells(row) -> dict:
    return {str(k).strip().upper(): str((v or {}).get("text") or "").strip() if isinstance(v, dict) else ""
            for k, v in (row.get("cells") or {}).items()}


def _title(t) -> str:
    return str((t.get("title") or {}).get("text") if isinstance(t.get("title"), dict) else t.get("title") or "")


def _pick(cells: dict, *needles, exclude=()) -> str:
    """The first non-empty cell whose header contains every needle (and none of exclude)."""
    for head, text in cells.items():
        if text and text not in ("-", "--") and all(n in head for n in needles) and not any(x in head for x in exclude):
            return text
    return ""


# A hardware schedule lists hardware sets ("01 ENTRANCE": hinges, closers, panic bars), not doors (live 2026-10-22, a bank
# plan's A-602: its DOOR HARDWARE SCHEDULE's 90 component rows were read with the 13-row DOOR SCHEDULE as doors, most of them
# hardware words, and the door schedule was set aside as unreadable). A door AND hardware schedule is doors.
_HARDWARE_ONLY = re.compile(r"\bHARDWARE\s+(?:SCHEDULE|SETS?|GROUPS?)\b", re.I)
_DOOR_AND_HARDWARE = re.compile(r"\bDOORS?\s*(?:,|&|AND)\s*(?:FRAMES?\s*(?:,|&|AND)\s*)?HARDWARE\b", re.I)


_NOT_A_SCHEDULE = re.compile(r"\b(LEGEND|TYPES|ELEVATIONS?|DETAILS?|NOMENCLATURE)\b", re.I)


def _is_door_table(t) -> bool:
    heads = {str(k).strip().upper() for r in t.get("rows") or [] for k in (r.get("cells") or {})}
    if _NOT_A_SCHEDULE.search(_title(t)) and not re.search(r"\bSCHEDULE\b", _title(t), re.I):
        return False            # "DOOR AND FRAME LEGEND" / "DOOR TYPES": abbreviations or elevations, never doors
    if _HARDWARE_ONLY.search(_title(t)) and not _DOOR_AND_HARDWARE.search(_title(t)):
        return False
    if _DOOR_TITLE.search(_title(t)):
        return True
    # the Plan Indexer's own word for it: a door schedule is kind "reference", schedule_type "door" (other_family "DOOR"),
    # whatever its printed title (doors trade check 2026-11-21, SET04)
    if str(t.get("schedule_type") or "").strip().lower() == "door" or str(t.get("other_family") or "").strip().upper() == "DOOR":
        return True
    # untitled (live 2026-10-18, Set R A1.1: indexed as room-finish, no title): by its columns
    doorish = sum(1 for h in heads if "DOOR" in h)
    return doorish >= 2 and any(h.startswith(("DOOR NO", "DOOR #", "DOOR NUMBER", "MARK", "NO")) for h in heads)


def _is_window_table(t) -> bool:
    if _WINDOW_TITLE.search(_title(t)):
        return True
    heads = " | ".join(str(k).upper() for r in t.get("rows") or [] for k in (r.get("cells") or {}))
    return "WINDOW" in heads and ("WIDTH" in heads or "SIZE" in heads)


def _mark(row, cells) -> str:
    for h in _MARK_HEADS:
        v = cells.get(h, "")
        if v and re.fullmatch(r"[A-Z0-9][A-Z0-9.\-/]{0,7}", v.upper()):
            return v.upper()
    key = str(row.get("key") or "").strip().upper().split(" ")[0]
    return key if re.fullmatch(r"[A-Z0-9][A-Z0-9.\-/]{0,7}", key) else ""


# a two-row header the index joined into "<group> <letter>": "DOOR DIMENSIONS W" / "DOOR DIMENSIONS HT", "OPENING SIZE WD"
# (an EOC plan A611, triage 2026-12-02: every door read "size not stated", so DR-F 3'-0" and the 6'-0" pairs shared one
# condition). The door's own size, never the frame's or the rough opening's.
_DIM_GROUP = ("SIZE", "DIM", "DOOR", "OPENING", "WINDOW", "UNIT", "NOMINAL")
_DIM_NOT = ("FRAME", "ROUGH", "R.O", "MASONRY", "GLASS", "LITE", "LIGHT", "PANEL")
_DIM_W, _DIM_H = ("W", "WD", "WDTH", "WIDTH"), ("H", "HT", "HGT", "HEIGHT")


def _dim(cells, which: tuple) -> str:
    """The cell under a joined dimension header ending in one of ``which`` (the column's last word), else ''."""
    for head, text in cells.items():
        words = re.findall(r"[A-Z.]+", str(head).upper())
        if (len(words) >= 2 and words[-1].rstrip(".") in which and text and text not in ("-", "--")
                and any(w.startswith(_DIM_GROUP) for w in words[:-1])
                and not any(x in str(head).upper() for x in _DIM_NOT)):
            return text
    return ""


def _size(cells) -> tuple[float | None, float | None, str]:
    w = feet(_pick(cells, "WIDTH")) or feet(_pick(cells, "SIZE", " W", exclude=("H", "T"))) or feet(cells.get("DOOR SIZE W", "")) \
        or feet(_dim(cells, _DIM_W))
    h = feet(_pick(cells, "HEIGHT")) or feet(cells.get("DOOR SIZE H", "")) or feet(_dim(cells, _DIM_H))
    if not (w and h):
        pair = next((size_pair(v) for k, v in cells.items() if "SIZE" in k and size_pair(v)), None)
        if pair:
            w, h = pair
    text = " x ".join(x for x in (_pick(cells, "WIDTH") or cells.get("DOOR SIZE W", "") or _dim(cells, _DIM_W),
                                  _pick(cells, "HEIGHT") or cells.get("DOOR SIZE H", "") or _dim(cells, _DIM_H)) if x) or _pick(cells, "SIZE")
    return w, h, text


def schedule_rows(graph: dict, kind: str = "door") -> tuple[list[dict], list[dict]]:
    """([row], [schedule]) of the door (or window) schedules in the plan index. Each row:
    {mark, w_ft, h_ft, size_text, cells, ref, sheet, existing}; ``ref`` is the citation "door schedule row 101"."""
    test = _is_door_table if kind == "door" else _is_window_table
    rows, schedules, seen = [], [], Counter()
    printed: dict = {}
    for t in (graph or {}).get("tables") or []:
        if not test(t):
            continue
        # the same schedule printed again on another sheet (a multifamily set repeats its unit door schedule on every unit
        # plan: nine copies of 13 rows were read as 117 doors): the first printing stands, the copies are left out
        sig = (_title(t), tuple(tuple(sorted(_cells(r).items())) for r in t.get("rows") or []))
        if sig in printed and printed[sig] != t.get("sheet"):
            continue
        printed.setdefault(sig, t.get("sheet"))
        title = _title(t) or f"untitled {kind} schedule"
        schedules.append({"sheet": t.get("sheet"), "title": title, "rows": len(t.get("rows") or [])})
        for r in t.get("rows") or []:
            cells = _cells(r)
            mark = _mark(r, cells)
            if not mark:
                continue
            seen[mark] += 1
            w, h, text = _size(cells)
            loc = _pick(cells, "LOCATION") or _pick(cells, "ROOM")
            remain, parts = existing_parts(cells) if kind == "door" else (bool(_EXISTING.search(" ".join(cells.values()))), [])
            rows.append({"mark": mark, "w_ft": w, "h_ft": h, "size_text": text, "cells": cells,
                         "sheet": t.get("sheet"), "title": title, "location": loc, "existing": remain,
                         **({"existing_parts": parts} if parts else {}),
                         "ref": f"{kind} schedule row {mark}" + (f" ({loc})" if loc else "")})
    _unbleed(rows)
    if kind == "door":
        _mark_prefix_existing(rows)
    for r in rows:
        if seen[r["mark"]] > 1:     # Set G lists mark 117 twice (FUNCTIONAL TRAINING and UTILITY)
            r["duplicate_mark"] = True
    return rows, schedules


_EX_PREFIX = re.compile(r"^EX\d", re.I)
_E_PREFIX = re.compile(r"^E\d", re.I)
_D_PREFIX = re.compile(r"^D\d", re.I)


def _has_frame_detail(cells: dict) -> bool:
    for h, v in (cells or {}).items():
        hu = h.upper()
        if any(k in hu for k in ("HEAD", "JAMB", "SILL")) and v and not _BLANK.match(str(v)):
            return True
    return False


def _mark_prefix_existing(rows: list[dict]) -> None:
    """Renovation door schedules often number new doors D100/D200 (with new frame Head/Jamb details) and existing doors
    to remain E100/EX112 (with blank Head/Jamb details, e.g. Elmwood A-652). Mark EX<digits> unconditionally, and mark
    E<digits> with blank frame details when the same schedule contrasts them against D<digits> rows that carry details."""
    by_table: dict[tuple, list[dict]] = {}
    for r in rows:
        by_table.setdefault((r.get("sheet"), r.get("title")), []).append(r)
    for tbl in by_table.values():
        d_rows = [r for r in tbl if _D_PREFIX.match(str(r.get("mark") or "").strip())]
        e_rows = [r for r in tbl if _E_PREFIX.match(str(r.get("mark") or "").strip()) or _EX_PREFIX.match(str(r.get("mark") or "").strip())]
        d_detailed = sum(1 for r in d_rows if _has_frame_detail(r.get("cells")))
        e_blank = sum(1 for r in e_rows if not _has_frame_detail(r.get("cells")))
        prefix_split = (len(d_rows) >= 2 and len(e_rows) >= 2
                        and d_detailed >= 0.7 * len(d_rows) and e_blank >= 0.7 * len(e_rows))
        for r in tbl:
            m = str(r.get("mark") or "").strip()
            if r.get("existing"):
                continue
            if _EX_PREFIX.match(m):
                r["existing"] = True
                r["existing_reason"] = "existing mark prefix (EX)"
            elif prefix_split and _E_PREFIX.match(m) and not _has_frame_detail(r.get("cells")):
                r["existing"] = True
                r["existing_reason"] = "existing mark prefix (E), frame to remain"


def _unbleed(rows: list[dict]) -> None:
    """A short cell that ends with the next row's value in the same column took that value from the row below (live
    2026-10-28, an office's A501A: A217's DOOR TYPE read "FG(2) F(2)" and its GLAZING "GL-2 N/A", A218A's F(2) and N/A
    included): the trailing copy is dropped. Only two-word cells of a row followed by another of the same schedule."""
    for a, b in zip(rows, rows[1:]):
        if a.get("title") != b.get("title") or a.get("sheet") != b.get("sheet"):
            continue
        for h, v in list(a["cells"].items()):
            nxt = (b["cells"].get(h) or "").strip()
            parts = str(v or "").split()
            if nxt and len(parts) == 2 and len(v) <= 16 and parts[1] == nxt and parts[0] != nxt:
                a["cells"][h] = parts[0]


def painter_items(row: dict) -> dict:
    """What a painter prices on one door schedule row: {leaf, frame, casing} each True / False / None (not stated), with
    the reason. Painted = the FINISH says paint/primed/P-#, or no finish column and the material is hollow metal (HM is
    shop-primed for field paint). Prefinished, factory, anodized, stained, plastic laminate, aluminum/glass: not painted."""
    c = row["cells"]
    d_fin = _pick(c, "DOOR", "FIN") or (_pick(c, "FINISH", exclude=("FRAME", "HARDWARE")) if not _pick(c, "FRAME", "FIN") else "")
    d_mat = _pick(c, "DOOR", "MAT") or _pick(c, "MATERIAL", exclude=("FRAME", "JAMB", "HEAD"))
    f_fin = _pick(c, "FRAME", "FIN")
    f_mat = _pick(c, "FRAME", "MAT") or _pick(c, "JAMB", "MAT") or _pick(c, "MAT'L FRAME")
    if not d_mat:
        d_mat = _pick(c, "MAT'L DOOR")

    def verdict(fin: str, mat: str, what: str):
        if row.get("existing"):
            # an existing door the schedule repaints ("PAINT P-03" on every existing leaf and frame) is still the painter's
            if fin and _PAINTED.search(fin) and not _NOT_PAINTED.search(fin):
                return True, f"existing {what}, finish {fin!r}"
            return False, "existing to remain"
        if fin:
            if _NOT_PAINTED.search(fin):
                return False, f"{what} finish {fin!r}"
            if _PAINTED.search(fin):
                return True, f"{what} finish {fin!r}"
            return None, f"{what} finish {fin!r} does not say paint"
        if not mat:
            return None, f"no {what} material or finish in the schedule"
        if _ALUM_GLASS.search(mat):
            return False, f"{what} material {mat!r}"
        if _PAINTED.search(mat) or _HOLLOW_METAL.search(mat):
            return True, f"{what} material {mat!r} (hollow metal, field painted; no finish column)"
        if _WOOD.search(mat):
            return None, f"{what} material {mat!r}: wood with no finish stated (paint or stain?)"
        return None, f"{what} material {mat!r} does not say paint"

    leaf, leaf_why = verdict(d_fin, d_mat, "door")
    frame, frame_why = verdict(f_fin, f_mat, "frame")
    casing_text = " ".join(v for k, v in c.items() if _CASING.search(k) or _CASING.search(v))
    casing = bool(casing_text) and not re.fullmatch(r"\s*(-|N/?A|NONE)?\s*", casing_text, re.I)
    return {"leaf": leaf, "leaf_why": leaf_why, "frame": frame, "frame_why": frame_why,
            "casing": casing, **({"casing_text": casing_text[:80]} if casing else {})}


def painter_trim(rows: list[dict], windows: list[dict] | None = None) -> dict:
    """Door leaves, frames and casing to paint, and window trim, from the schedule rows, every item citing its row."""
    leaves, frames, casings, wtrim, unknown = [], [], [], [], []
    for r in rows:
        p = painter_items(r)
        w, h = r.get("w_ft"), r.get("h_ft")
        sized = bool(w and h)
        w, h = (w, h) if sized else DEFAULT_DOOR
        src = {"kind": "schedule", "ref": r["ref"], "sheet": r.get("sheet")}
        allowance = {} if sized else {"allowance": "no size in the schedule: carried 3'-0\" x 7'-0\""}
        if p["leaf"]:
            leaves.append({"mark": r["mark"], "w_ft": w, "h_ft": h, "sf": round(2 * w * h, 1), "why": p["leaf_why"],
                           "source": src, **allowance})
        if p["frame"]:
            frames.append({"mark": r["mark"], "lf": round(2 * h + w, 2), "why": p["frame_why"], "source": src, **allowance})
        if p["casing"]:
            casings.append({"mark": r["mark"], "lf": round(2 * (2 * h + w), 2), "why": p["casing_text"],
                            "source": src, **allowance})
        for which in ("leaf", "frame"):
            if p[which] is None:
                unknown.append({"mark": r["mark"], "item": which, "why": p[f"{which}_why"], "source": src})
    for r in windows or []:
        c = r["cells"]
        w, h = r.get("w_ft"), r.get("h_ft")
        called = {k: v for k, v in c.items() if re.search(r"STOOL|APRON|CASING|TRIM", k) and v and v not in ("-", "N/A")}
        called.update({"note": v for k, v in c.items() if re.search(r"STOOL|APRON|CASING", v or "", re.I) and k not in called})
        if not called or not (w and h):
            continue
        lf = 0.0
        text = " ".join(called.values()).upper() + " " + " ".join(called).upper()
        parts = []
        if "CASING" in text or "TRIM" in text:
            lf += 2 * h + 2 * w
            parts.append("casing 2h+2w")
        if "STOOL" in text:
            lf += w
            parts.append("stool w")
        if "APRON" in text:
            lf += w
            parts.append("apron w")
        wtrim.append({"mark": r["mark"], "lf": round(lf, 2), "parts": parts,
                      "source": {"kind": "schedule", "ref": r["ref"], "sheet": r.get("sheet")}})
    return {"door_leaves": {"ea": len(leaves), "sf": round(sum(x["sf"] for x in leaves), 1), "items": leaves},
            "frames": {"ea": len(frames), "lf": round(sum(x["lf"] for x in frames), 1), "items": frames},
            "casing": {"lf": round(sum(x["lf"] for x in casings), 1), "items": casings},
            "window_trim": {"lf": round(sum(x["lf"] for x in wtrim), 1), "items": wtrim},
            "not_stated": unknown}


# ── door tags on a plan ──────────────────────────────────────────────────────────────────────────────────────────────

def _segments_pt(ink):
    import numpy as np
    W, H = ink["page_pt"]
    s = np.asarray(ink["segs"], dtype=float).reshape(-1, 4)
    flags = np.asarray(ink["flags"], dtype=int)
    keep = (flags & 4) == 0          # fill-only figures (white masks behind text, poché) are not a tag's outline
    s = s[keep] * np.array([W, H, W, H])
    return s


def _tag_segments_pt(source_dir, sheet):
    """The sheet's stroked segments in points for tag_symbol, and the page size: the fast PDFium reader kept on disk
    (electrical_cache, 5 s against 26 s for the whole-sheet walk on PF E201; Office Building's doors read took 16 min
    through the walk), else the walk when the engine is not PDFium."""
    import numpy as np
    import pdfdoc
    if pdfdoc.engine_name() == "pdfium":
        import electrical_cache
        from electrical_symbols import PX
        ink = electrical_cache.sheet_ink(source_dir, sheet)
        s = np.asarray(ink["segs"], dtype=float).reshape(-1, 4) / PX
        keep = (np.asarray(ink["flags"], dtype=int) & 4) == 0      # fill-only figures are not a tag's outline
        return s[keep], tuple(ink["page_pt"])
    import sheet_image
    ink = sheet_image.extract_sheet_ink(source_dir, sheet)
    return _segments_pt(ink), tuple(ink["page_pt"])


def tag_symbol(segs, bbox_pt, rays: int = 32) -> tuple[str, float | None]:
    """The symbol drawn around one tag's text: "box", "round" (circle/ellipse), "diamond", "polygon" or "none", read by
    casting rays from the text centre to the nearest stroke beyond the text. ``segs`` is an (N,4) array in points."""
    import numpy as np
    x0, y0, x1, y1 = bbox_pt
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    th = max(min(x1 - x0, y1 - y0), 1.0)
    hw, hh = (x1 - x0) / 2, (y1 - y0) / 2
    R = 1.6 * max(hw, hh) + 2.0 * th
    near = segs[(np.maximum(segs[:, 0], segs[:, 2]) >= cx - R) & (np.minimum(segs[:, 0], segs[:, 2]) <= cx + R)
                & (np.maximum(segs[:, 1], segs[:, 3]) >= cy - R) & (np.minimum(segs[:, 1], segs[:, 3]) <= cy + R)]
    # a stroke longer than the whole symbol is a wall or leader passing under the tag's white mask (Set G door
    # 100: the storefront lines run through its ellipse), not the outline
    near = near[np.hypot(near[:, 2] - near[:, 0], near[:, 3] - near[:, 1]) <= 2 * R]
    if len(near) < 3:
        return "none", None
    ax, ay = near[:, 0] - cx, near[:, 1] - cy
    ex, ey = near[:, 2] - near[:, 0], near[:, 3] - near[:, 1]
    pts, straight = [], 0
    for k in range(rays):
        a = 2 * math.pi * (k + 0.5) / rays
        dx, dy = math.cos(a), math.sin(a)
        den = dx * ey - dy * ex
        ok = np.abs(den) > 1e-9
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (ax * ey - ay * ex) / den        # along the ray
            u = (ax * dy - ay * dx) / den        # along the segment
        # beyond the text's own box along this ray (glyph strokes drawn as linework sit inside it)
        inside = min(hw / abs(dx) if abs(dx) > 1e-9 else 1e9, hh / abs(dy) if abs(dy) > 1e-9 else 1e9)
        hit = ok & (u >= -1e-6) & (u <= 1 + 1e-6) & (t >= 0.85 * inside) & (t <= R)
        if not hit.any():
            return "none", None
        idx = np.flatnonzero(hit)
        j = idx[np.argmin(t[idx])]
        tt = float(t[j])
        pts.append((dx * tt, dy * tt))
        straight += bool(abs(ex[j]) <= 0.05 * abs(ey[j]) or abs(ey[j]) <= 0.05 * abs(ex[j]))
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    mx, my = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    a, b = (max(xs) - min(xs)) / 2, (max(ys) - min(ys)) / 2
    if a <= 0 or b <= 0:
        return "none", None
    uv = [((x - mx) / a, (y - my) / b) for x, y in pts]
    # the median ray, not the mean: a dashed centerline or a swing arc crossing inside the outline is a few short rays
    med = lambda v: sorted(v)[len(v) // 2]  # noqa: E731
    # each model on its own scale (32 rays never land exactly on a diamond's vertices, so the extents run short)
    fits = {"box": [max(abs(u), abs(v)) for u, v in uv], "round": [math.hypot(u, v) for u, v in uv],
            "diamond": [abs(u) + abs(v) for u, v in uv]}
    res = {k: med([abs(x / med(v) - 1) for x in v]) for k, v in fits.items()}
    best = min(res, key=res.get)
    if best == "box" and straight < 0.6 * rays and res["round"] <= 0.08:
        best = "round"      # an ellipse drawn as short chords (Set G door 100) fits a wide box nearly as well
    if _DEBUG:
        print("tag_symbol", {k: round(v, 3) for k, v in res.items()})
    aspect = round(max(a, b) / min(a, b), 2)
    return (best if res[best] <= 0.08 else "polygon"), aspect


def door_tags(source_dir, sheet: str, marks: list[str], graph: dict | None, allowed: dict | None = None,
              extra_marks=()) -> dict:
    """The door tags drawn on one sheet: {"tags": [{mark, at, symbol}], "symbols", "room_symbol", "door_symbol", "hits"}.
    Every hit of a schedule mark outside the sheet's schedules is classed by the outline around it (round shapes split
    into circles and elongated ellipses). The room-tag class is the one around the index's NAMED room tags; of the other
    enclosed classes, the door class is the one whose hits are most nearly one per door, as a door mark is drawn once
    per plan: on Set R A1.1 the doors 1-3 are circles and keynotes 1-3 are ellipses drawn ten times."""
    import sheet_image
    from floor_model_check import SCHEDULE_TITLE
    allowed = allowed or {}
    found = sheet_image.find_tags(source_dir, sheet, marks, linework=False)
    hits = [(m, h) for m, hs in found["marks"].items() for h in hs]
    if not hits:
        return {"tags": [], "symbols": {}, "room_symbol": None, "door_symbol": None, "hits": 0}
    named = [r for r in (graph or {}).get("rooms") or [] if r.get("sheet") == sheet and r.get("name") and r.get("bbox")]
    # a callout cluster the index read as a "reference" table can span the plan (Office A100: "OPEN POSITION-",
    # "BIKE RACKS-"): only a titled schedule/legend region hides hits, as in floor_model_check.sheet_index
    tables = [t.get("region") for t in (graph or {}).get("tables") or []
              if t.get("sheet") == sheet and t.get("region")
              and not (t.get("kind") == "reference" and not SCHEDULE_TITLE.search(_title(t)))]

    def on_named(c):
        return any(b["bbox"][0] - 0.002 <= c[0] <= b["bbox"][2] + 0.002 and b["bbox"][1] - 0.002 <= c[1] <= b["bbox"][3] + 0.002
                   for b in named)

    hits = [(m, h) for m, h in hits
            if not any(r[0] <= h["center_norm"][0] <= r[2] and r[1] <= h["center_norm"][1] <= r[3] for r in tables)]
    if not any(not on_named(h["center_norm"]) and not h.get("label_above") for _, h in hits):
        # every hit is a schedule row or a named room tag (a finish plan): no door tags, and no need to read the
        # sheet's vectors (a whole-sheet read is 5-15 s on Set G)
        return {"tags": [], "symbols": {}, "room_symbol": None, "door_symbol": None, "hits": len(hits)}
    segs, (W, H) = _tag_segments_pt(source_dir, sheet)
    rows = []
    for m, h in hits:
        c = h["center_norm"]
        b = h["bbox_norm"]
        sym, aspect = tag_symbol(segs, (b[0] * W, b[1] * H, b[2] * W, b[3] * H))
        if sym == "round":
            sym = "circle" if aspect is not None and aspect <= 1.25 else "ellipse"
        rows.append({"mark": m, "at": c, "symbol": sym, "room": on_named(c) or bool(h.get("label_above")),
                     **({"labelled": True} if h.get("label_above") else {})})
    room_sym = Counter(r["symbol"] for r in rows if r["room"] and r["symbol"] != "none").most_common(1)
    room_sym = room_sym[0][0] if room_sym else None
    scores = {}
    for sym in {r["symbol"] for r in rows} - {"none", room_sym}:
        mine = [r for r in rows if r["symbol"] == sym and not r["room"]]
        per = Counter(r["mark"] for r in mine)
        excess = sum(max(0, n - allowed.get(m, 1)) for m, n in per.items())
        scores[sym] = (len(per) - excess, -excess)
    door_sym = max(scores, key=scores.get) if scores and scores[max(scores, key=scores.get)][0] > 0 else None
    tags = [{"mark": r["mark"], "at": r["at"], "symbol": r["symbol"]} for r in rows
            if door_sym and r["symbol"] == door_sym and not r["room"]]
    # Second chance (set 006 A105: door tags drawn as ellipses AND as boxes, one door's tag outline not found at all): a
    # schedule mark with no tag in the door class, whose only hits are not room tags (no room name above, not on a named
    # room's text), is that door's tag whatever its outline. Only where the sheet does draw a door class (a finish plan
    # with none places nothing), and never more hits than the schedule has rows for the mark.
    if door_sym:
        got = {t["mark"] for t in tags}
        for m in sorted({r["mark"] for r in rows if not r["room"]} - got):
            mine = [r for r in rows if r["mark"] == m and not r["room"]]
            if len(mine) <= allowed.get(m, 1):
                tags += [{"mark": m, "at": r["at"], "symbol": r["symbol"], "outline": "not the sheet's door class"}
                         for r in mine]
    # ``extra_marks`` (doors & windows takeoff, 2026-10-18): words written like the schedule's marks that no row has. Those
    # drawn inside the door class are tags with no schedule row; they never vote for the class above.
    unscheduled = []
    if door_sym and extra_marks:
        extra = sheet_image.find_tags(source_dir, sheet, list(extra_marks), linework=False)
        for m, hs in extra["marks"].items():
            for h in hs:
                c = h["center_norm"]
                if any(r[0] <= c[0] <= r[2] and r[1] <= c[1] <= r[3] for r in tables) or on_named(c) or h.get("label_above") \
                        or h.get("callout_above"):
                    continue        # a room's label or a detail callout's sheet number, not a door tag with no row
                b = h["bbox_norm"]
                sym, aspect = tag_symbol(segs, (b[0] * W, b[1] * H, b[2] * W, b[3] * H))
                if sym == "round":
                    sym = "circle" if aspect is not None and aspect <= 1.25 else "ellipse"
                if sym == door_sym:
                    unscheduled.append({"mark": m, "at": c, "symbol": sym})
    return {"tags": tags, "symbols": dict(Counter(r["symbol"] for r in rows)), "room_symbol": room_sym,
            "door_symbol": door_sym, "hits": len(rows), "page_pt": [W, H], "unscheduled": unscheduled, "rows": rows}


def _axis_lines(ink, min_pt: float):
    """Long horizontal and vertical strokes/edges of a sheet, in points: (vertical [x, y0, y1], horizontal [y, x0, x1])."""
    import numpy as np
    W, H = ink["page_pt"]
    s = np.asarray(ink["segs"], dtype=float).reshape(-1, 4) * np.array([W, H, W, H])
    dx, dy = s[:, 2] - s[:, 0], s[:, 3] - s[:, 1]
    v = (np.abs(dx) <= 0.02 * np.abs(dy)) & (np.abs(dy) >= min_pt)
    h = (np.abs(dy) <= 0.02 * np.abs(dx)) & (np.abs(dx) >= min_pt)
    vert = np.stack([(s[v, 0] + s[v, 2]) / 2, np.minimum(s[v, 1], s[v, 3]), np.maximum(s[v, 1], s[v, 3])], axis=1)
    hori = np.stack([(s[h, 1] + s[h, 3]) / 2, np.minimum(s[h, 0], s[h, 2]), np.maximum(s[h, 0], s[h, 2])], axis=1)
    return vert, hori


def _vote_offset(a, b, d0: float, along0: float, win: float) -> tuple[float | None, float]:
    """The offset d (b = a + d across the lines) most lines agree on, near d0; ``along0`` shifts the lines' spans.
    -> (offset, share of a's lines that land on a b line within half a point)."""
    import numpy as np
    if not len(a) or not len(b):
        return None, 0.0
    order = np.argsort(b[:, 0])
    b = b[order]
    votes = []
    for pos, lo, hi in a:
        i0, i1 = np.searchsorted(b[:, 0], [pos + d0 - win, pos + d0 + win])
        for q in b[i0:i1]:
            ov = min(hi + along0, q[2]) - max(lo + along0, q[1])
            if ov > 0.5 * min(hi - lo, q[2] - q[1]):
                votes.append((q[0] - pos, min(hi - lo, q[2] - q[1])))
    if not votes:
        return None, 0.0
    d = np.array(votes)
    bins = np.round(d[:, 0] / 0.5).astype(int)
    weight: dict = {}
    for k, w in zip(bins, d[:, 1]):
        weight[k] = weight.get(k, 0.0) + w
    peak = max(weight, key=lambda k: weight[k] + 0.5 * (weight.get(k - 1, 0) + weight.get(k + 1, 0)))
    near = np.abs(d[:, 0] - peak * 0.5) <= 0.75
    off = float(np.average(d[near, 0], weights=d[near, 1]))
    hits = sum(1 for pos, lo, hi in a if np.any(np.abs(b[:, 0] - (pos + off)) <= 0.5))
    return off, hits / len(a)


def register(source_dir, graph: dict, from_sheet: str, to_sheet: str, ft_per_pt: float) -> dict:
    """Moves page fractions on ``from_sheet`` (a floor plan that tags the doors) onto ``to_sheet`` (the finish plan the
    rooms were taken off on). The room tags both sheets carry give the rough offset and confirm the two are drawn at one
    scale (room tags wander a few feet between sheets: live 2026-10-18, Office A101 vs A801 by up to 4 ft, so they
    cannot place a door); the walls give the exact offset: the shift most long horizontal and vertical lines agree on.
    -> {"move", "rooms", "lines_matched", "offset_pt"} or {"refused": why}."""
    import sheet_image
    def centers(sheet):
        out = {}
        for r in (graph or {}).get("rooms") or []:
            if r.get("sheet") == sheet and r.get("name") and r.get("bbox"):
                b = r["bbox"]
                out.setdefault(str(r["tag"]).upper(), []).append(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))
        return {k: v[0] for k, v in out.items() if len(v) == 1}
    ia, ib = sheet_image.extract_sheet_ink(source_dir, from_sheet), sheet_image.extract_sheet_ink(source_dir, to_sheet)
    (Wa, Ha), (Wb, Hb) = ia["page_pt"], ib["page_pt"]
    a, b = centers(from_sheet), centers(to_sheet)
    pairs = [((a[k][0] * Wa, a[k][1] * Ha), (b[k][0] * Wb, b[k][1] * Hb)) for k in a if k in b]
    if len(pairs) < 3:
        return {"refused": f"only {len(pairs)} room tags shared by {from_sheet} and {to_sheet}"}
    # one drawing scale: the room tags' spread matches on both sheets
    import statistics as st
    spread = lambda pts: max(p[0] for p in pts) - min(p[0] for p in pts) + max(p[1] for p in pts) - min(p[1] for p in pts)  # noqa: E731
    ratio = spread([p[1] for p in pairs]) / max(spread([p[0] for p in pairs]), 1e-6)
    if not 0.93 <= ratio <= 1.07:
        return {"refused": f"the room tags span {ratio:.2f}x as far on {to_sheet}: drawn at another scale"}
    dx0 = st.median(p[1][0] - p[0][0] for p in pairs)
    dy0 = st.median(p[1][1] - p[0][1] for p in pairs)
    win = 6.0 / ft_per_pt
    va, ha = _axis_lines(ia, 3.0 / ft_per_pt)
    vb, hb = _axis_lines(ib, 3.0 / ft_per_pt)
    dx, sx = _vote_offset(va, vb, dx0, dy0, win)
    dy, sy = _vote_offset(ha, hb, dy0, dx0, win)
    if dx is None or dy is None or min(sx, sy) < 0.25:
        return {"refused": f"the walls of {from_sheet} do not line up with {to_sheet} (matched {sx:.0%} / {sy:.0%})"}

    def move(pt):
        return [(pt[0] * Wa + dx) / Wb, (pt[1] * Ha + dy) / Hb]
    return {"move": move, "rooms": len(pairs), "lines_matched": [round(sx, 2), round(sy, 2)],
            "offset_ft": [round(dx * ft_per_pt, 2), round(dy * ft_per_pt, 2)],
            "room_tag_offset_ft": [round(dx0 * ft_per_pt, 2), round(dy0 * ft_per_pt, 2)]}


def rooms_at_door(rings_pt: dict, p, ft_per_pt: float) -> tuple[list, float | None]:
    """The room ring(s) a door tag at ``p`` (points) opens: the ring whose boundary is nearest the tag holds the door's
    wall; the ring found by probing across that wall is the other side. -> ([shape ids], distance_ft) ."""
    from shapely.geometry import Point
    P = Point(p)
    best = None
    for sid, poly in rings_pt.items():
        d = poly.exterior.distance(P)
        if best is None or d < best[1]:
            best = (sid, d)
    if best is None or best[1] * ft_per_pt > TAG_REACH_FT:
        return [], (best[1] * ft_per_pt if best else None)
    sid, d = best
    ring = rings_pt[sid].exterior
    q = ring.interpolate(ring.project(P))
    if d * ft_per_pt < 0.05:          # the tag sits on the ring: take the edge normal
        a = ring.interpolate(max(ring.project(P) - 1.0, 0)); b = ring.interpolate(ring.project(P) + 1.0)
        nx, ny = -(b.y - a.y), b.x - a.x
    else:
        nx, ny = q.x - P.x, q.y - P.y
    L = math.hypot(nx, ny) or 1.0
    nx, ny = nx / L, ny / L
    inside = rings_pt[sid].contains(P)
    out = [sid]
    step = 0.1 / ft_per_pt
    for k in range(1, int(ACROSS_WALL_FT / 0.1) + 1):
        # from the wall face away from the tag's room (inside), or back through the tag's side (the tag in a corridor
        # the takeoff has no ring for, or in the doorway itself)
        for sgn in ((1,) if inside and d * ft_per_pt >= 0.05 else (1, -1)):
            pt = Point(q.x + sgn * nx * k * step, q.y + sgn * ny * k * step)
            for other, poly in rings_pt.items():
                if other not in out and poly.contains(pt):
                    out.append(other)
        if len(out) == 2:
            break
    return out, d * ft_per_pt


# ── the openings of one sheet's rooms ────────────────────────────────────────────────────────────────────────────────

def _rings_pt(floors: list[dict], W: float, H: float) -> dict:
    from shapely.geometry import Polygon
    out = {}
    for f in floors:
        ring = f.get("verts_norm") or []
        if len(ring) < 3:
            continue
        try:
            poly = Polygon([(x * W, y * H) for x, y in ring])
            if not poly.is_valid:
                poly = poly.buffer(0)
            if poly.geom_type == "MultiPolygon":
                poly = max(poly.geoms, key=lambda g: g.area)
        except Exception:   # noqa: BLE001 - a degenerate ring places no opening
            continue
        if not poly.is_empty and poly.area > 0:
            out[f["id"]] = poly
    return out


def _ft_per_pt(floors: list[dict], rings: dict) -> float | None:
    """The sheet scale from the room shapes themselves: canvas perimeter LF over the ring's length in points."""
    ratios = sorted(float((f.get("computed") or {}).get("perimeter_lf") or 0) / rings[f["id"]].exterior.length
                    for f in floors if f.get("id") in rings and (f.get("computed") or {}).get("perimeter_lf"))
    return ratios[len(ratios) // 2] if ratios else None


def _tag_sheet_candidates(graph: dict, sheet: str, marks: set) -> list[str]:
    """Other plans of the same floor (they share named room tags with ``sheet``), the likeliest door plan first: the one
    where the index read the most door marks as nameless "rooms" (door tags it could not tell from room tags)."""
    named: dict = {}
    nameless: Counter = Counter()
    for r in (graph or {}).get("rooms") or []:
        s, tag = r.get("sheet"), str(r.get("tag") or "").upper()
        if r.get("name"):
            named.setdefault(s, set()).add(tag)
        elif tag in marks:
            nameless[s] += 1
    mine = named.get(sheet, set())
    shared = {s: len(tags & mine) for s, tags in named.items() if s != sheet}
    cands = [s for s, n in shared.items() if n >= 3]
    return sorted(cands, key=lambda s: (-nameless[s], -shared[s]))[:TAG_SHEETS_MAX]


def openings_for_sheet(project_dir, sheet: str, floors: list[dict], graph: dict | None = None) -> dict:
    """{by_shape: {shape_id: [opening]}, schedules, rows, tag_sheet, registration, stats, unplaced, needs} for the room
    shapes ``floors`` on ``sheet``. Opening: {mark, kind, w_ft, h_ft, sf, source, ref[, allowance]}."""
    import sheet_image
    import plan_index
    from pathlib import Path
    project_dir = Path(project_dir)
    source = project_dir / "source"
    from free_reading import graph_or_free
    graph = graph if graph is not None else graph_or_free(project_dir)[0]
    out = {"by_shape": {}, "schedules": [], "tag_sheet": None, "registration": None, "unplaced": [], "needs": [],
           "stats": {}}
    W, H, _rot = sheet_image.sheet_page_pt(source, sheet)
    rings = _rings_pt(floors, W, H)
    fpp = _ft_per_pt(floors, rings)
    if not rings or not fpp:
        out["needs"].append("no scaled room shapes on this sheet: openings not read")
        return out
    from shapely.geometry import Point
    room_names: dict = {}
    for f in floors:
        if f.get("id") in rings:
            room_names[f["id"]] = str(f.get("label") or "").upper()
    for r in graph.get("rooms") or []:
        if r.get("sheet") == sheet and r.get("name") and r.get("bbox"):
            b = r["bbox"]
            p = Point((b[0] + b[2]) / 2 * W, (b[1] + b[3]) / 2 * H)
            for sid, poly in rings.items():
                if poly.contains(p):
                    room_names[sid] = f"{room_names.get(sid, '')} {str(r['name']).upper()}"
    for kind in ("door", "window"):
        rows, schedules = schedule_rows(graph, kind)
        out["schedules"] += [{**s, "kind": kind} for s in schedules]
        if not rows:
            if kind == "door":
                out["needs"].append("no door schedule in the plan index: door openings are not deducted")
            continue
        by_mark: dict = {}
        for r in rows:
            by_mark.setdefault(r["mark"], []).append(r)
        allowed = {m: len(v) for m, v in by_mark.items()}
        found = door_tags(source, sheet, list(by_mark), graph, allowed)
        tag_sheet, move, reg = sheet, None, None
        if len(found["tags"]) < max(2, 0.3 * len(by_mark)):
            # the finish plan rarely tags its doors (live 2026-10-18, Office A801 and the Set G finish plan):
            # read them on the floor plan that does and register them here through the room tags both carry
            for other in _tag_sheet_candidates(graph, sheet, set(by_mark)):
                cand = door_tags(source, other, list(by_mark), graph, allowed)
                if len(cand["tags"]) <= len(found["tags"]):
                    continue
                r_ = register(source, graph, other, sheet, fpp)
                if r_.get("refused"):
                    out["needs"].append(f"{kind} tags on {other} not used: {r_['refused']}")
                    continue
                found, tag_sheet, move, reg = cand, other, r_["move"], r_
                if len(found["tags"]) >= 0.5 * len(by_mark):
                    break            # the door plan: stop reading sheets
        out["stats"][kind] = {"schedule_rows": len(rows), "marks": len(by_mark), "tag_sheet": tag_sheet,
                              "tags_found": len(found["tags"]), "symbols": found.get("symbols"),
                              "door_symbol": found.get("door_symbol"), "room_symbol": found.get("room_symbol")}
        if kind == "door":
            out["tag_sheet"] = tag_sheet
            out["registration"] = ({k: v for k, v in reg.items() if k != "move"} | {"from": tag_sheet}) if reg else None
        used: Counter = Counter()
        taken: set = set()
        placed_marks: set = set()
        unplaced_tags = []
        for t in found["tags"]:
            at = move(t["at"]) if move else t["at"]
            sids, dist = rooms_at_door(rings, (at[0] * W, at[1] * H), fpp)
            if not sids:
                unplaced_tags.append({"mark": t["mark"], "why": "no room shape within "
                                      f"{TAG_REACH_FT:g} ft of the tag" + (f" (nearest {dist:.1f} ft)" if dist else "")})
                continue
            choices = [r for r in by_mark[t["mark"]] if id(r) not in taken] or by_mark[t["mark"]]
            if len(choices) > 1:
                # one mark on two rows (Set G 117 FUNCTIONAL TRAINING and 117 UTILITY): the row whose LOCATION
                # names a room this door opens
                names = " | ".join(room_names.get(sid, "") for sid in sids)
                choices = sorted(choices, key=lambda r: not (r.get("location") and r["location"].upper() in names))
            row = choices[0]
            taken.add(id(row))
            used[t["mark"]] += 1
            placed_marks.add(t["mark"])
            sized = bool(row.get("w_ft") and row.get("h_ft"))
            w, h = (row["w_ft"], row["h_ft"]) if sized else DEFAULT_DOOR
            op = {"mark": t["mark"], "kind": kind, "w_ft": w, "h_ft": h, "sf": round(w * h, 2),
                  "at": [round(at[0], 5), round(at[1], 5)],
                  "source": {"kind": "schedule", "ref": row["ref"], "sheet": row.get("sheet"),
                             "located_by": f"{kind} tag on {tag_sheet}" + (" (registered by room tags)" if move else "")},
                  **({} if sized else {"allowance": "no size in the schedule: the standard 3'-0\" x 7'-0\" carried"})}
            for sid in sids:
                out["by_shape"].setdefault(sid, []).append(op)
            if not sized:
                out["needs"].append(f"{kind} {t['mark']}: no size in the {kind} schedule ({row['size_text'] or 'blank'}); "
                                    "deducted the standard 3'-0\" x 7'-0\" as an allowance")
        # A set that splits its doors into one schedule per area (006: AREA 1C16L, 1C16H, 2C16L, 2C16H, each on its own plan)
        # draws on a plan only its own area's doors: rows of a schedule none of whose marks appear on this sheet belong to
        # another plan, and are reported as that, not as 42 "no door tag found" rows.
        elsewhere = []
        if len({r["title"] for r in rows}) > 1:
            on_sheet = {r["mark"] for r in found.get("rows") or []} | {t["mark"] for t in found["tags"]}
            by_title: dict = {}
            for r in rows:
                by_title.setdefault(r["title"], []).append(r)
            gone = {title for title, rs in by_title.items() if not any(x["mark"] in on_sheet for x in rs)}
            if gone and len(gone) < len(by_title):
                elsewhere = [r for r in rows if r["title"] in gone]
        missing = [r for r in rows if id(r) not in taken and r not in elsewhere]
        out["other_plans"] = out.get("other_plans", []) + [{"mark": r["mark"], "kind": kind, "ref": r["ref"],
                                                            "why": f"on {r['title']}: no mark of that schedule is drawn on this sheet"}
                                                           for r in elsewhere]
        out["unplaced"] += [{"mark": r["mark"], "kind": kind, "ref": r["ref"],
                             "why": next((u["why"] for u in unplaced_tags if u["mark"] == r["mark"]),
                                         f"no {kind} tag found on the plans" if r["mark"] not in placed_marks else
                                         f"mark {r['mark']} is on {len(by_mark[r['mark']])} schedule rows but tagged "
                                         f"{used[r['mark']]} time(s)")}
                            for r in missing]
        out["stats"][kind].update(placed=len(taken), unplaced=len(missing), unplaced_tags=len(unplaced_tags),
                                  other_plans=len(elsewhere))
    return out


def safe_openings(project_dir, sheet: str, floors: list[dict]) -> dict:
    """openings_for_sheet, never raising: the wall runs stand without their deductions, and say why."""
    import logging
    try:
        return openings_for_sheet(project_dir, sheet, floors)
    except Exception as error:   # noqa: BLE001 - openings are a deduction on top of the takeoff, not a gate on it
        logging.getLogger(__name__).warning("wall openings failed on %s", sheet, exc_info=True)
        return {"by_shape": {}, "schedules": [], "tag_sheet": None, "registration": None, "unplaced": [], "stats": {},
                "needs": [f"door/window openings could not be read ({type(error).__name__}): runs are gross"]}


def run_quantities(perimeter_lf: float, height_ft: float, openings: list[dict]) -> dict:
    """One wall run's computed block: gross, the openings into it (an opening taller than the room stops at its
    ceiling), net. area_sf is the net, the number the estimate sums."""
    gross = perimeter_lf * height_ft
    ops = [{"mark": o["mark"], "kind": o.get("kind", "door"), "w_ft": o["w_ft"], "h_ft": o["h_ft"],
            "sf": round(o["w_ft"] * min(o["h_ft"], height_ft or o["h_ft"]), 2), "source": o["source"],
            **({"allowance": o["allowance"]} if o.get("allowance") else {})} for o in openings]
    off = min(sum(o["sf"] for o in ops), gross)
    return {"perimeter_lf": round(perimeter_lf, 2), "wall_sf": round(gross, 2), "openings": ops,
            "openings_sf": round(off, 2), "wall_sf_net": round(gross - off, 2), "area_sf": round(gross - off, 2)}


def summary(opened: dict) -> dict:
    """The reply's openings block: what was read, from where, and what could not be placed."""
    return {"schedules": opened.get("schedules") or [], "tag_sheet": opened.get("tag_sheet"),
            **({"registered": opened["registration"]} if opened.get("registration") else {}),
            "stats": opened.get("stats") or {}, "unplaced_rows": opened.get("unplaced") or [],
            "rooms_with_openings": len(opened.get("by_shape") or {})}


def door_plan(project_dir, graph: dict, marks: list[str], allowed: dict, prefer: list[str]) -> tuple[str | None, dict]:
    """The sheet that tags the doors and its tags: the ``prefer`` sheets first (a named sheet, or the sheets the rooms
    were taken off on), then the sheets where the index read door marks as nameless rooms. A sheet with door tags for
    half the marks ends the search."""
    from pathlib import Path
    source = Path(project_dir) / "source"
    nameless: Counter = Counter()
    for r in (graph or {}).get("rooms") or []:
        if not r.get("name") and str(r.get("tag") or "").upper() in marks:
            nameless[r.get("sheet")] += 1
    order = list(dict.fromkeys([*prefer, *[s for s, _n in nameless.most_common(TAG_SHEETS_MAX)]]))
    best: tuple = (None, {"tags": []})
    for sheet in order:
        try:
            found = door_tags(source, sheet, marks, graph, allowed)
        except (FileNotFoundError, IndexError):
            continue
        if len(found["tags"]) > len(best[1]["tags"]):
            best = (sheet, found)
        if len(best[1]["tags"]) >= 0.5 * len(marks):
            break
    return best


def painter_takeoff(project_dir, sheet: str = "", floor_sheets: tuple = ()) -> dict:
    """The painter's door leaves, frames, casing and window trim from the schedules, and where each door is tagged:
    {trim, schedules, sheet, located: {mark: [[x, y], ...]}, stats}."""
    import plan_index
    from pathlib import Path
    from free_reading import graph_or_free
    graph = graph_or_free(Path(project_dir))[0]
    rows, schedules = schedule_rows(graph, "door")
    wrows, wsched = schedule_rows(graph, "window")
    out = {"trim": painter_trim(rows, wrows), "schedules": schedules + wsched, "rows": len(rows), "sheet": None,
           "located": {}, "stats": {}}
    if not rows:
        return out
    marks = list(dict.fromkeys(r["mark"] for r in rows))
    allowed = Counter(r["mark"] for r in rows)
    where, found = door_plan(project_dir, graph, marks, allowed, [sheet] if sheet else list(floor_sheets))
    if sheet and where != sheet:
        where, found = sheet, {"tags": []}
    out["sheet"] = where
    for t in found.get("tags") or []:
        out["located"].setdefault(t["mark"], []).append(t["at"])
    out["stats"] = {"tags_found": len(found.get("tags") or []), "door_symbol": found.get("door_symbol"),
                    "room_symbol": found.get("room_symbol"), "marks": len(marks)}
    return out
