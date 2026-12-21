"""The plan drawings (viewports) on one sheet, from their title strips, so a count reads each fixture once.

Live 2026-10-18, Restaurant Multi-Trade P2.0: one sheet carried PLUMBING WASTE AND VENT PLAN (A) above PLUMBING WATER AND
GAS PLAN (B), the same floor drawn twice for two systems, and both tag the same sinks; trade_takeoff counted 18 plumbing
fixtures where the plans show 8 (the other 7 extra were the sheet's own load-calc table, see trade_count).

A drawing's title strip sits under the drawing, in a larger font than the sheet's notes, and carries a drawing id and/or
a scale: Restaurant draws  TITLE  1/4"=1'-0"  [A]  at the drawing's right edge, Set G draws  [1] TITLE  over
SCALE: 1/8" = 1'-0"  at its left edge. A point belongs to the drawing of the first title row under it whose title covers
its x. Read from the text layer only: no model, no rendering.

kind: "plan"; "table" (a schedule, legend or calculation: its rows are not fixtures); "other" (notes, details, risers:
read so that its row bounds the plans above it). schematic: an isometric, riser or diagram; on a sheet that also draws a
plan its tags repeat the plan's fixtures and are not counted again (trade_count.plan_tags).
"""
from __future__ import annotations

import re

VIEW_WORD = re.compile(r"\b(PLANS?|SCHEDULES?|LEGENDS?|NOTES?|DETAILS?|RISERS?|DIAGRAMS?|ISOMETRICS?|SCHEMATICS?|"
                       r"SECTIONS?|ELEVATIONS?|CALCS?\.?|CALCULATIONS?|SIZING|ABBREVIATIONS?|LAYOUTS?)\b")
NOT_PLAN = re.compile(r"\b(SCHEDULES?|LEGENDS?|(?:KEY)?NOTES?|DETAILS?|RISERS?|DIAGRAMS?|ISOMETRICS?|SCHEMATICS?|SECTIONS?|"
                      r"ELEVATIONS?|CALCS?\.?|CALCULATIONS?|SIZING|ABBREVIATIONS?|LAYOUTS?)\b")
# a drawing of the piping, not the floor: it tags the plan's fixtures again (isometric, riser, schematic)
SCHEMATIC = re.compile(r"\b(RISERS?|DIAGRAMS?|ISOMETRICS?|SCHEMATICS?)\b")
SCALE_WORD = re.compile(r"""^(\d+(/\d+)?["”]?(=.*)?|=|1'-0["”]?|N\.?T\.?S\.?|SCALE:?)$""", re.I)
SCALE_VALUE = re.compile(r"""(\d+)(?:/(\d+))?["”]\s*=\s*1'""")
DRAWING_ID = re.compile(r"^([A-Z]{1,2}\d?|\d{1,2})$")
# the sheet references printed in a drawing's title bubble ("A1-201 A3-101 CRAFTSMAN PORCH": the drawing is shown on A3-101
# and referenced from A1-201) lead the title line the same way a bare drawing id does (Porterville ADU sets, 2026-12-03)
SHEET_REF = re.compile(r"^[A-Z]{1,3}\d{0,2}[-.]\d{1,3}[A-Z]?$")
NAMED_TITLE_MAX_WORDS = 5     # a bubbled title with no view word ("CRAFTSMAN PORCH") is a drawing name, kept short
ENLARGED = re.compile(r"\bENLARGED\b|\bENLARGEMENT\b|\bPARTIAL\b")
# Words that name the SYSTEM a plan draws, not the part of the building: two plans whose titles differ only in these
# draw the same floor (waste + water, lighting + power), so they show the same fixtures.
SYSTEM_WORDS = frozenset("""PLUMBING WASTE VENT VENTS SANITARY WATER DOMESTIC GAS STORM ROUGH-IN ROUGH IN SUPPLY DRAINAGE
    DRAIN AND & PIPING PLAN PLANS LIGHTING POWER ELECTRICAL MECHANICAL HVAC DUCTWORK DUCT FIXTURE FIXTURES SYSTEM SYSTEMS
    DEVICE DEVICES SIGNAL SPECIAL LOW VOLTAGE FIRE ALARM PROTECTION SPRINKLER NEW WORK REMODEL - / FLOOR""".split())
TITLE_FONT = 1.2          # a title's text is at least this much taller than the sheet's median word
TITLE_REACH = 0.2         # a right-hand scale / drawing id sits within this fraction of the sheet width after the title
TITLE_MAX_WORDS = 9
LEFT_ID_REACH = 0.04      # a drawing id bubble this close (page fraction) left of its title is the title's own
TITLE_BLOCK_X = 0.9       # titles starting this far right are the title block's sheet name, not a drawing
NEAR_ROWS = 0.25          # titles this close in height (page fraction) are side-by-side drawings for a lone title's span
ROW_BAND = 0.02           # titles whose baselines are this close (page fraction) share a row


def _scale(text: str) -> float | None:
    m = SCALE_VALUE.search(text or "")
    return (int(m.group(1)) / int(m.group(2) or 1)) if m else None


def _title_cased(text: str) -> bool:
    """ALL CAPS, or every word that has letters starts with a capital (Title Case)."""
    return text.upper() == text or all(w[0].isupper() for w in re.findall(r"[A-Za-z][A-Za-z'’]*", text))


def views_from_words(words: list, place) -> list[dict]:
    """The titled drawings of a page: [{title, kind ("plan" | "other"), area, scale (inches per foot or None),
    enlarged, y, lo, hi}] where y is the title's baseline and [lo, hi] the x span it covers (visual frame, page
    fractions). ``words``: pymupdf get_text("words") tuples; ``place``: rect -> {"bbox_norm"} in the visual frame."""
    if not words:
        return []
    boxes = [place(w[:4])["bbox_norm"] for w in words]
    heights = [min(b[3] - b[1], b[2] - b[0]) for b in boxes]
    typical = sorted(heights)[len(heights) // 2] or 1e-6
    lines: dict = {}
    for i, w in enumerate(words):
        lines.setdefault((w[5], w[6]), []).append(i)
    titles = []
    for key, idx in lines.items():
        idx.sort(key=lambda i: boxes[i][0])
        toks = [str(words[i][4]) for i in idx]
        n_lead = 0
        while n_lead < len(toks) - 1 and (SHEET_REF.match(toks[n_lead]) or (n_lead == 0 and DRAWING_ID.match(toks[0]))):
            n_lead += 1
        lead = n_lead > 0                    # "1 ELECTRICAL POWER PLAN" (the id boxed at left), "A1-201 A3-101 FLOOR PLAN"
        body = idx[n_lead:]
        text = " ".join(str(words[i][4]) for i in body).strip()
        # Title Case titles count too ("Ground Floor Plan" / "First Floor Plan": 7 of 18 main-plan misses on the public
        # views key, 2026-11-05); body sentences stay out (they carry lower-case words)
        # a drawing named without a view word still is one when its id bubble leads it ("4 CRAFTSMAN PORCH" beside the floor
        # plan): read, so that the plan's span stops at it and its walls and doors are not the plan's
        named = (lead and len(body) <= NAMED_TITLE_MAX_WORDS and sum(c.isalpha() for c in text) >= 4
                 and not re.search(r"\d", text))
        if not text or len(body) > TITLE_MAX_WORDS or not _title_cased(text) or not (VIEW_WORD.search(text.upper()) or named):
            continue
        h = sorted(heights[i] for i in body)[len(body) // 2]
        if h < TITLE_FONT * typical:
            continue
        x0, x1 = min(boxes[i][0] for i in idx), max(boxes[i][2] for i in idx)
        y0, y1 = min(boxes[i][1] for i in body), max(boxes[i][3] for i in body)
        if x0 >= TITLE_BLOCK_X:
            continue                         # the sheet's own name in the title block (P101 "OVERALL ... FLOOR PLAN")
        cy, th = (y0 + y1) / 2, max(y1 - y0, 0.004)
        if not lead:
            # the drawing id in its own bubble left of the title, a separate text line on the same baseline (Office Building
            # P202A, 2026-10-27: "2  AOB - SECOND FLOOR ISOMETRIC" has no scale, so the isometric was never a drawing
            # and its S-1 / OB-1 tags were counted again as fixtures of the plan beside it)
            left = [i for i in range(len(words)) if (words[i][5], words[i][6]) != key
                    and DRAWING_ID.match(str(words[i][4]).strip()) and abs((boxes[i][1] + boxes[i][3]) / 2 - cy) <= th / 2
                    and 0 <= x0 - boxes[i][2] <= LEFT_ID_REACH]
            if left:
                lead = True
                x0 = min(boxes[i][0] for i in left)
        right = [i for i in range(len(words)) if (words[i][5], words[i][6]) != key
                 and abs((boxes[i][1] + boxes[i][3]) / 2 - cy) <= th and x1 - 0.002 <= boxes[i][0] <= x1 + TITLE_REACH
                 and (SCALE_WORD.match(str(words[i][4]).strip()) or DRAWING_ID.match(str(words[i][4]).strip()))]
        # the scale line's centre below the title (its box can touch the title's descent: mo004 P-201 SANITARY PLAN
        # ENLARGED / SCALE: 1/4" = 1'-0", 0.2 pt of overlap hid both views and every fixture counted twice)
        below = [i for i in range(len(words)) if (words[i][5], words[i][6]) != key
                 and 0 < (boxes[i][1] + boxes[i][3]) / 2 - y1 <= 2.5 * th and abs(boxes[i][0] - x0) <= 0.04
                 and SCALE_WORD.match(str(words[i][4]).strip())]
        below_lines = {(words[i][5], words[i][6]) for i in below}       # the whole scale line: SCALE: 1/8" = 1'-0"
        below = [i for i in range(len(words)) if (words[i][5], words[i][6]) in below_lines]
        ids = sorted((i for i in right if DRAWING_ID.match(str(words[i][4]).strip())), key=lambda i: boxes[i][0])
        if len(ids) > 2:
            right = []                       # a run of grid bubbles (2 2.7 3 3.3 4), not one drawing id
        elif ids:
            right = [i for i in right if i not in ids[1:] and boxes[i][0] <= boxes[ids[0]][2]]    # up to its own id
        if not (lead or right or below):
            continue
        scale_text = " ".join(str(words[i][4]) for i in sorted(right + below, key=lambda i: boxes[i][0]))
        anchor = "right" if right and not lead else "left"
        titles.append({"title": text.upper(), "y": y1, "x0": x0,
                       "x1": max([x1] + [boxes[i][2] for i in right]), "x1_text": x1, "anchor": anchor, "scale": _scale(scale_text)})
    titles.sort(key=lambda t: (t["y"], t["x0"]))
    rows: list[list[dict]] = []
    for t in titles:
        if rows and abs(rows[-1][0]["y"] - t["y"]) <= ROW_BAND:
            rows[-1].append(t)
        else:
            rows.append([t])
    views = []
    for row in rows:
        row.sort(key=lambda t: t["x0"])
        row_y = max(t["y"] for t in row)
        for k, t in enumerate(row):
            if t["anchor"] == "right":       # covers back to the previous title's end
                lo, hi = (row[k - 1]["x1"] if k else 0.0), t["x1"]
            else:                            # covers on to the next title's start
                lo, hi = t["x0"], (row[k + 1]["x0"] if k + 1 < len(row) else 1.0)
            if len(row) == 1:
                # a lone title under one side of its plan covered only that side (309/2332 CAD-mine plan sheets, 2026-11-05):
                # it widens to each side that has no title near its height (NEAR_ROWS), or only titles at or above it; never
                # over a lower title, whose drawing reaches up past this one (NAU CP1.1: LEVEL 0 beside the taller LEVEL 1)
                near = [u for u in titles if u is not t and abs(u["y"] - t["y"]) <= NEAR_ROWS]
                left = [u for u in near if u["x1"] <= t["x0"]]
                right = [u for u in near if u["x0"] >= t["x1"]]
                if all(u["y"] <= t["y"] + ROW_BAND for u in left):
                    lo = max([u["x1"] for u in left], default=0.0)
                if all(u["y"] <= t["y"] + ROW_BAND for u in right):
                    hi = min([u["x0"] for u in right], default=1.0)
            title = t["title"]
            plan = bool(re.search(r"\bPLANS?\b", title)) and not NOT_PLAN.search(title)
            area = " ".join(w for w in re.sub(r"[^A-Z0-9&/\- ]", " ", title).split() if w not in SYSTEM_WORDS)
            table = bool(re.search(r"\b(SCHEDULES?|LEGENDS?|CALCS?\.?|CALCULATIONS?|SIZING|ABBREVIATIONS?)\b", title))
            views.append({"title": title, "kind": "plan" if plan else ("table" if table else "other"), "scale": t["scale"],
                          "schematic": bool(SCHEMATIC.search(title)),
                          "enlarged": bool(ENLARGED.search(title)), "area": ENLARGED.sub("", area).strip(),
                          "y": round(row_y, 4), "lo": round(lo, 4), "hi": round(hi, 4),
                          "tx0": round(t["x0"], 4), "tx1": round(t["x1_text"], 4)})
    if not views:
        # no drawing titles: a sheet whose title-block name is a plan is one plan drawing (252/2332 CAD-mine plan sheets name
        # their only plan in the title block alone, 2026-11-05)
        for key, idx in lines.items():
            text = " ".join(str(words[i][4]) for i in sorted(idx, key=lambda i: boxes[i][0])).strip()
            if (min(boxes[i][0] for i in idx) >= TITLE_BLOCK_X and len(idx) <= TITLE_MAX_WORDS and _title_cased(text)
                    and re.search(r"\bPLANS?\b", text.upper()) and not NOT_PLAN.search(text.upper()) and not SCHEMATIC.search(text.upper())):
                title = text.upper()
                area = " ".join(w for w in re.sub(r"[^A-Z0-9&/\- ]", " ", title).split() if w not in SYSTEM_WORDS)
                views.append({"title": title, "kind": "plan", "scale": None, "schematic": False, "enlarged": bool(ENLARGED.search(title)),
                              "area": ENLARGED.sub("", area).strip(), "y": 1.0, "lo": 0.0, "hi": TITLE_BLOCK_X, "from_title_block": True})
                break
    return views


def view_of(point, views: list[dict]) -> int | None:
    """The index of the drawing a point lies in: the first title row under it whose title covers its x (None when no
    title lies under it)."""
    x, y = point
    for y_row in sorted({v["y"] for v in views}):
        if y_row < y:
            continue
        for i, v in enumerate(views):
            if v["y"] == y_row and v["lo"] <= x <= v["hi"]:
                return i
    return None


# A plan of the same floor drawn again for another purpose: its walls, doors and rooms repeat the floor plan's.
DERIVED_PLAN = re.compile(r"\b(FINISH(?:ES)?|CEILING|REFLECTED|RCP|DEMO(?:LITION)?|ROOF|SITE|FURNITURE|FURNISHINGS?|FOUNDATION|"
                          r"FRAMING|ELECTRICAL|POWER|LIGHTING|PLUMBING|MECHANICAL|HVAC|FIRE|LIFE\s+SAFETY|EGRESS|CODE|KEY|"
                          r"PARKING|LANDSCAPE|UTILITY|UTILITIES|GRADING|PAVING|PHASING|SLAB|SHEAR)\b")


def main_plan_boxes(views: list[dict]) -> list[dict]:
    """The box of each main floor plan on a sheet that also draws other things: [{title, box [x0, y0, x1, y1]}] in page
    fractions; [] when the sheet has no titled main plan or nothing else beside it (a model's finds are then all kept).

    Live 2026-12-03, Porterville ADU A1-101: the wall model drew 298 LF over the GROUND FLOOR PLAN, the GROUND FLOOR
    FINISH PLAN above it and three porch details beside it, one floor counted three ways. A drawing sits above its title:
    the box runs up to the nearest title above whose text overlaps the plan title's, and across to the titles beside it."""
    non_key = [v for v in views if not _KEY_PLAN.search(v.get("title") or "")]
    mains = [v for v in non_key if v.get("kind") == "plan" and not v.get("enlarged") and not v.get("from_title_block")
             and "tx0" in v and not DERIVED_PLAN.search(v["title"])]
    if not mains or len(mains) == len(non_key):
        return []
    out = []
    for t in mains:
        tx0, tx1 = t["tx0"], t["tx1"]
        others = [v for v in non_key if v is not t and "tx0" in v]
        top = max((v["y"] for v in others if v["y"] < t["y"] - ROW_BAND and v["tx0"] < tx1 and v["tx1"] > tx0), default=0.0)
        beside = [v for v in others if top < v["y"] <= t["y"] + ROW_BAND and v not in mains]
        lo = max((v["tx1"] for v in beside if v["tx1"] <= tx0), default=0.0)
        hi = min((v["tx0"] for v in beside if v["tx0"] >= tx1), default=TITLE_BLOCK_X)
        out.append({"title": t["title"], "box": [round(lo, 4), round(top, 4), round(hi, 4), round(min(t["y"] + 0.01, 1.0), 4)]})
    return out


def in_boxes(point, boxes: list[dict]) -> bool:
    x, y = point
    return any(b["box"][0] <= x <= b["box"][2] and b["box"][1] <= y <= b["box"][3] for b in boxes)


def local_views(pdf_path, page_index: int) -> list[dict]:
    """views_from_words on this computer, from the page's own text layer (no Plan Indexer): [] when it has none."""
    import pdfdoc
    with pdfdoc.open_pdf(pdf_path) as doc:
        page = doc[page_index]
        rm = page.rotation_matrix if page.rotation else None
        # page.rect is ALREADY in the visual (rotated) frame; multiplying it by rm double-rotates 90/270° sheets
        # and crushes title y-coordinates to ~0.66, clipping the entire lower third of the plan in main_plan_boxes.
        frame = pdfdoc.Rect(page.rect)
        frame.normalize()
        W, H = abs(frame.width) or 1.0, abs(frame.height) or 1.0

        def place(r):
            q = pdfdoc.Rect(r) * rm if rm is not None else pdfdoc.Rect(r)
            q.normalize()
            return {"bbox_norm": [(q.x0 - frame.x0) / W, (q.y0 - frame.y0) / H, (q.x1 - frame.x0) / W, (q.y1 - frame.y0) / H]}
        return views_from_words(page.get_text("words"), place)


def sheet_views(source_dir, sheet_key: str) -> list[dict]:
    """The drawings on one canvas sheet ("file.pdf#11") for main_plan_boxes: read from the page's own text layer here
    (local_views), and only for a page with no text layer from the Plan Indexer's find_tags views.

    Live 2026-12-03, Porterville ADU A3-101: the doors takeoff counted the GROUND FLOOR FINISH PLAN and the three porch
    details beside the GROUND FLOOR PLAN. The main-plan filter read its views from find_tags, and those never gave a box:
    the hosted Plan Indexer's views carry no title extents (tx0 / tx1, which main_plan_boxes needs) nor the bubbled porch
    titles, the free reader answers no views, and the sample project's queries are refused. [] when none can be read."""
    from pathlib import Path
    from canvas_export import _parse_key
    fname, page_no = _parse_key(str(sheet_key))
    pdf = Path(source_dir) / Path(fname).name
    try:
        views = local_views(pdf, page_no)
    except Exception:   # noqa: BLE001 - an unreadable page: the Plan Indexer's read below, else none
        views = []
    if views:
        return views
    try:
        import sheet_image
        return sheet_image.find_tags(Path(source_dir), sheet_key, [], linework=False).get("views") or []
    except Exception:   # noqa: BLE001 - no title strips read (not indexed yet, no Plan Indexer): no views
        return []


# a key plan is the building footprint in the title block, drawn on every sheet: it says nothing of what the sheet draws
_KEY_PLAN = re.compile(r"\bKEY\s+PLANS?\b")
# a sheet title that names a floor plan beside its RCP ("FLOOR PLAN AND REFLECTED CEILING PLAN") is a floor plan sheet
_FLOOR_PLAN_NAME = re.compile(r"\b(?:FLOOR|UNIT|FINISH|FURNITURE|DIMENSION)\s+PLANS?\b", re.I)


def _floor_named(title: str) -> bool:
    """The title names a floor plan once its ceiling-plan words are taken out ("FLOOR PLAN AND RCP" does; "FIRST FLOOR
    REFLECTED CEILING PLAN" does not)."""
    from project_record.sheets import _CEILING_PLAN
    return bool(_FLOOR_PLAN_NAME.search(_CEILING_PLAN.sub(" ", title or "")))


def ceiling_plans_only(views: list[dict], titles: tuple = ()) -> bool:
    """True when every plan drawn on the sheet is a reflected ceiling plan (review 2026-12-03: walls and doors were read
    off the RCPs). ``titles``: the sheet's own names (title block, file name). A key plan is never the sheet's drawing;
    a sheet named a reflected ceiling plan is one unless it, or one of its drawings, is also named a floor plan (review
    2026-12-03, Taunton A104C RCP framed at 2,264 LF: its view titles alone did not say so)."""
    from project_record.sheets import is_ceiling_plan
    plans = [v["title"] for v in views or [] if v.get("kind") == "plan" and not _KEY_PLAN.search(v.get("title") or "")]
    if plans and all(is_ceiling_plan(t) for t in plans):
        return True
    names = [t for t in titles if t and not _KEY_PLAN.search(t)]
    if not any(is_ceiling_plan(t) for t in names) or any(_floor_named(t) for t in names):
        return False
    return not any(_floor_named(t) for t in plans)


def sheet_names(pdf_path, page_index: int, sheet_id: str = "") -> list[str]:
    """The sheet's own names, read locally: the title block's lines (the right-hand strip or the bottom band) and, for
    a one-page file, the file name ("A104C-BUILDING-C-REFLECTED-CEILING-PLAN-Rev.1.pdf"). [] when none can be read."""
    import pdfdoc
    from pathlib import Path
    out = []
    with pdfdoc.open_pdf(pdf_path) as doc:
        page = doc[page_index]
        rm = page.rotation_matrix if page.rotation else None
        # page.rect is ALREADY in the visual (rotated) frame; multiplying it by rm double-rotates 90/270° sheets
        # and crushes title y-coordinates to ~0.66, clipping the entire lower third of the plan in main_plan_boxes.
        frame = pdfdoc.Rect(page.rect)
        frame.normalize()
        W, H = abs(frame.width) or 1.0, abs(frame.height) or 1.0
        lines: dict = {}
        for w in page.get_text("words") or []:
            q = pdfdoc.Rect(w[:4]) * rm if rm is not None else pdfdoc.Rect(w[:4])
            q.normalize()
            x, y = (q.x0 - frame.x0) / W, (q.y0 - frame.y0) / H
            if x >= 0.8 or (y >= 0.88 and x >= 0.5):
                lines.setdefault((w[5], w[6]), []).append((x, str(w[4])))
        # a title is short; a note that mentions the RCP ("SEE REFLECTED CEILING PLAN FOR ...") is not the sheet's name
        out = [" ".join(t for _x, t in sorted(v)).upper() for v in lines.values() if len(v) <= TITLE_MAX_WORDS + 2]
        single = len(doc) == 1
    if single:
        stem = Path(str(sheet_id or pdf_path).split("#")[0]).stem
        out.append(re.sub(r"[-_]+", " ", stem).upper())
    return [t for t in out if re.search(r"\bPLANS?\b|\bRCP\b|\bREFLECTED\s+CEILING\b", t)]
