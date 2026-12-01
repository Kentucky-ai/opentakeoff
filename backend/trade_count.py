"""Which schedule rows are fixtures, and which tags on a plan sheet are fixtures, for count trades (trade_takeoff,
count_takeoff). No model call: the plan index, the text layer and plan_views.

Live 2026-10-18, Restaurant Multi-Trade:
  plumbing  the "WATER FIXTURE LOAD CALCULATIONS" table's TOTALS row became a mark; P2.0's own SANITARY SEWER LOAD CALC.
            table (not in the plan index) had its MARK column counted as one of each fixture; and P2.0 draws the floor
            twice (WASTE AND VENT, WATER AND GAS), each tagging the same sinks. 18 markers where the plan shows 8, which
            is exactly the schedule's QUANTITY column. Checked by eye at 150 dpi.
  lighting  the mark "A" (2x4 LED troffer, 16 on E3.0, correct) was described from E1.0's symbol legend row
            "A | LIGHT FIXTURE & FIXTURE LETTER | CEILING" because the description lookup took the first table in the
            index with an "A" row.
"""
from __future__ import annotations

import re

import plan_views

# ── schedule rows ──────────────────────────────────────────────────────────────────────────────────────────────────
TOTAL_ROW = re.compile(r"^(GRAND\s+|SUB-?\s*)?TOTALS?\b|^SUM\b|\bTOTALS?:?$", re.I)
# A row whose mark is one of these words is the schedule's header (or a repeated one), never a fixture type.
HEADING_MARKS = frozenset("""MARK MARKS TYPE TYPES TAG TAGS NO NO. # SYM SYMBOL SYMBOLS ITEM ITEMS QTY QUANTITY LEGEND NOTES
    NOTE KEY ID FIXTURE FIXTURES DESCRIPTION REMARKS LABEL CALLOUT DESIGNATION""".split())
# A legend explains the drawing convention ("A | LIGHT FIXTURE & FIXTURE LETTER"), a schedule lists the products.
LEGEND_TEXT = re.compile(r"FIXTURE\s+(LETTER|TYPE\s+DESIGNATION|DESIGNATION|TAG)|\bLETTER\s+DESIGNATION\b|"
                         r"^(SEE\s+)?LEGEND\b|\bSYMBOL\b|^DESCRIPTION$|^(MARK|TYPE|TAG)$", re.I)
DESCRIPTION_HEADS = ("DESCRIPTION", "FIXTURE", "FIXTURE/EQUIPMENT", "ITEM", "TYPE DESCRIPTION", "EQUIPMENT ITEM")
LEGEND_HEADS = frozenset({"SYMBOL", "SYM", "SYMBOLS", "LEGEND"})


def _norm(text) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().upper()


def row_reason(mark: str, cells: dict) -> str | None:
    """Why a schedule row is NOT a fixture type (None when it is one). ``cells``: column heading -> cell text."""
    mark = _norm(mark)
    cells = {_norm(k): _norm(v) for k, v in (cells or {}).items()}
    filled = {k: v for k, v in cells.items() if v}
    if not mark:
        return "no mark"
    if TOTAL_ROW.search(mark) or any(TOTAL_ROW.match(v) for v in filled.values()):
        return "a total row"
    if mark in HEADING_MARKS or mark.rstrip(".:") in HEADING_MARKS or mark in cells:
        return "a heading row"
    if len(filled) >= 2 and sum(1 for k, v in filled.items() if v == k or v in HEADING_MARKS) * 2 >= len(filled):
        return "a heading row"                       # the header repeated as a row (SYM | DESCRIPTION | ...)
    if len(filled) >= 3 and len(set(filled.values())) == 1:
        return "a total row"                         # one word across every column
    desc = next((cells[h] for h in DESCRIPTION_HEADS if cells.get(h)), "")
    if desc and (LEGEND_TEXT.search(desc) or desc in HEADING_MARKS):
        return "a legend row"
    return None


def is_legend_table(table: dict) -> bool:
    """A symbol legend (SYMBOL | DESCRIPTION | MOUNTING), not a schedule: it describes the drawing's conventions."""
    heads = {_norm(k) for r in table.get("rows") or [] for k in (r.get("cells") or {})}
    title = table.get("title")
    title = _norm(title.get("text") if isinstance(title, dict) else title)
    return bool(heads & LEGEND_HEADS) and not any(re.search(r"QTY|QUANTITY|CATALOG|LAMP|MODEL|MANUF", h) for h in heads) \
        or bool(re.search(r"\b(LEGEND|SYMBOLS?|ABBREVIATIONS?)\b", title))


# ── tags on a sheet ────────────────────────────────────────────────────────────────────────────────────────────────
COLUMN_ALIGN = 0.0015      # page fraction: the marks of one schedule column share their centre this closely
COLUMN_PITCH = 0.02        # a schedule's row pitch is at most this (page fraction); fixture tags are spaced wider
PITCH_TOLERANCE = 0.1      # every gap is a whole number of rows (1-4) within this fraction of the pitch


ROW_TEXT_REACH = 0.03     # page width: a schedule row's description starts this close after its mark
DESCRIPTION_WORD = re.compile(r"[A-Za-z][A-Za-z.&/\-]{2,}")


def flag_row_text(found: dict, words: list) -> None:
    """Mark each hit whose own baseline carries a description word just after it ("HWC-1 | ADA WATER CLOSET"), as a
    schedule row does; a tag on a plan has drawing, not words, beside it. ``words``: [(bbox_norm, text)]."""
    for hits in (found.get("marks") or {}).values():
        for h in hits:
            b = h["bbox_norm"]
            cy, th = (b[1] + b[3]) / 2, max(b[3] - b[1], 1e-4)
            h["row_text"] = any(abs((wb[1] + wb[3]) / 2 - cy) <= 0.6 * th and b[2] < wb[0] <= b[2] + ROW_TEXT_REACH
                                and DESCRIPTION_WORD.fullmatch(text) for wb, text in words)


def listing_columns(marks: dict) -> set:
    """(mark, i) of tags that sit in an UNINDEXED schedule's mark column: 3 or more different marks on one exact edge or centre
    line at a regular row pitch (gaps of 1-4 rows), most of them with a description word right after them on their own
    baseline (row_text, from flag_row_text; a hit without the flag is taken as worded). Live 2026-10-18, Multi-Trade
    P2.0's SANITARY SEWER LOAD CALC. (HWC-1 ADA WATER CLOSET, L-1 LAVATORY, S-1 HAND SINK | HD-1 FS-1 | S-2, S-3, DF-1).
    Evenly spaced stalls tag down one wall at a pitch too (Set G P101: P-1, P-2A, P-2, P-1, P-1, P-1 right-
    aligned, and the showers P-6, P-6, P-6A), with drawing, not words, beside them: those are fixtures."""
    pts = [(m, i, h) for m, hits in marks.items() for i, h in enumerate(hits or [])]
    out: set = set()
    # a column (shared x) or a rotated table's row (shared y), its text centred, left- or right-aligned
    for axis, anchor in ((0, lambda b: (b[0] + b[2]) / 2), (0, lambda b: b[0]), (0, lambda b: b[2]),
                         (1, lambda b: (b[1] + b[3]) / 2), (1, lambda b: b[1]), (1, lambda b: b[3])):
        key = lambda p: anchor(p[2].get("bbox_norm") or p[2]["center_norm"] * 2)
        along = lambda p: p[2]["center_norm"][1 - axis]
        groups: list[list] = []
        for p in sorted(pts, key=lambda p: (key(p), along(p))):
            if groups and abs(key(p) - key(groups[-1][0])) <= COLUMN_ALIGN:
                groups[-1].append(p)
            else:
                groups.append([p])
        for g in groups:
            g.sort(key=along)
            run: list = []
            for p in g + [None]:
                if p is not None and run and along(p) - along(run[-1]) <= 4 * COLUMN_PITCH:
                    run.append(p)
                    continue
                worded = sum(1 for q in run if q[2].get("row_text", True))
                if len(run) >= 3 and len({q[0] for q in run}) >= 3 and 3 * worded >= 2 * len(run):
                    gaps = [along(b) - along(a) for a, b in zip(run, run[1:])]
                    pitch = min(gaps)
                    if 0 < pitch <= COLUMN_PITCH and all(
                            abs(gp / pitch - round(gp / pitch)) <= PITCH_TOLERANCE and round(gp / pitch) <= 4 for gp in gaps):
                        out |= {(q[0], q[1]) for q in run}
                run = [p] if p is not None else []
            # a keyed-notes legend: different marks, each once, each with its note on its own baseline, down one column.
            # Notes wrap to different lengths, so its rows keep no pitch (plumbing trade check 2026-11-21, P102's SHEET
            # KEYED NOTES 1-6 counted as one more fixture per mark); a mark repeated down a wall is fixtures, not a legend
            worded = [p for p in g if p[2].get("row_text") is True]
            names = [p[0] for p in worded]
            if len(worded) >= 3 and len(set(names)) == len(names) and all(
                    along(b) - along(a) <= 10 * COLUMN_PITCH for a, b in zip(worded, worded[1:])):
                out |= {(q[0], q[1]) for q in worded}
    return out


TITLE_SIZE = 1.6     # a hit this many times the sheet's usual tag height is title or heading text, not a tag


def title_hits(marks: dict) -> set:
    """(mark, i) of hits drawn at least TITLE_SIZE times the sheet's median tag height: a drawing title such as
    "PLUMBING - LEVEL 1 - AREA A" carries the mark as one of its words (plumbing trade check 2026-11-21: a marker on
    keynote 1 under every plan). Needs 5 hits with a height to know what size a tag is; fewer, nothing is dropped."""
    sized = [(m, i, h["bbox_norm"][3] - h["bbox_norm"][1]) for m, hits in marks.items() for i, h in enumerate(hits or [])
             if h.get("bbox_norm") and h["bbox_norm"][3] > h["bbox_norm"][1]]
    if len(sized) < 5:
        return set()
    heights = sorted(z for _, _, z in sized)
    median = heights[len(heights) // 2]
    return {(m, i) for m, i, z in sized if z >= TITLE_SIZE * median}


def plan_tags(marks: dict, views: list[dict], in_region) -> dict:
    """The fixture tags of one sheet. ``marks``: mark -> [hit] from sheet_image.find_tags; ``views``: plan_views of the
    sheet; ``in_region(point)``: True inside an indexed schedule/table.

    -> {"tags": {mark: [hit]}, "in_schedule": {mark: n}, "repeated": {mark: n}, "repeat_views": [titles]}
    Tags inside a schedule (indexed, an unindexed mark column, or a drawing titled as a schedule/legend next to a
    titled plan: Multi-Trade P4.0's PLUMBING ROUGH-IN SCHEDULE rows S-1, S-2, S-2) are not fixtures. Where the sheet draws the same floor
    more than once (two plans whose titles differ only in the system: WASTE AND VENT + WATER AND GAS), each mark is
    counted from the one plan that tags it most; an enlarged plan (ENLARGED, or a larger scale than the sheet's main
    plan) counts only the marks no main plan tags. Plans of different areas or floors add up."""
    listed = listing_columns(marks)
    views = views or []
    has_plan = any(v["kind"] == "plan" for v in views)

    def in_table_view(pt) -> bool:      # a titled schedule/legend drawing, on a sheet whose plan title was read too
        i = plan_views.view_of(pt, views) if has_plan else None
        # an isometric / riser beside the plan tags the plan's own fixtures again (Office Building P202A S-1, OB-1: 2026-10-27)
        return i is not None and (views[i]["kind"] == "table" or bool(views[i].get("schematic")))

    titles = title_hits(marks)
    tags: dict = {}
    in_schedule: dict = {}
    for m, hits in marks.items():
        keep = [h for i, h in enumerate(hits or []) if (m, i) not in listed and (m, i) not in titles
                and not in_region(h["center_norm"]) and not in_table_view(h["center_norm"])]
        tags[m] = keep
        in_schedule[m] = len(hits or []) - len(keep)
    plans = [i for i, v in enumerate(views or []) if v["kind"] == "plan"]
    out = {"tags": tags, "in_schedule": in_schedule, "repeated": {}, "repeat_views": []}
    if len(plans) < 2:
        return out
    where = {m: [plan_views.view_of(h["center_norm"], views) for h in hs] for m, hs in tags.items()}
    used = {v for ws in where.values() for v in ws if v in plans}
    if len(used) < 2:
        return out
    scales = [views[v]["scale"] for v in used if views[v]["scale"]]
    main_scale = min(scales) if scales else None
    enlarged = {v for v in used if views[v]["enlarged"] or (main_scale and views[v]["scale"] and views[v]["scale"] > main_scale)}
    areas: dict = {}
    for v in sorted(used - enlarged):
        areas.setdefault(views[v]["area"], []).append(v)
    if all(len(vs) < 2 for vs in areas.values()) and not enlarged:
        return out                                    # plans of different areas/floors: every tag counts
    kept: dict = {}
    for m, hs in tags.items():
        by_view: dict = {}
        for h, v in zip(hs, where[m]):
            by_view.setdefault(v if v in used else None, []).append(h)
        chosen = list(by_view.get(None, []))          # tags outside any plan drawing stay
        for vs in areas.values():
            best = max(vs, key=lambda v: (len(by_view.get(v, [])), -v))
            chosen += by_view.get(best, [])
        if not any(by_view.get(v) for vs in areas.values() for v in vs) and enlarged:
            zoomed: dict = {}                         # enlarged plans of different rooms add up; of the same room, once
            for v in sorted(enlarged):
                zoomed.setdefault(views[v]["area"], []).append(v)
            for vs in zoomed.values():
                best = max(vs, key=lambda v: (len(by_view.get(v, [])), -v))
                chosen += by_view.get(best, [])
        kept[m] = chosen
        if len(chosen) < len(hs):
            out["repeated"][m] = len(hs) - len(chosen)
    if out["repeated"]:
        out["tags"] = kept
        out["repeat_views"] = [views[v]["title"] for v in sorted(used)]
    return out
