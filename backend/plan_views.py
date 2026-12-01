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
        lead = bool(len(toks) > 1 and DRAWING_ID.match(toks[0]))     # "1 ELECTRICAL POWER PLAN" (the id boxed at left)
        body = idx[1:] if lead else idx
        text = " ".join(str(words[i][4]) for i in body).strip()
        # Title Case titles count too ("Ground Floor Plan" / "First Floor Plan": 7 of 18 main-plan misses on the public
        # views key, 2026-11-05); body sentences stay out (they carry lower-case words)
        if not text or len(body) > TITLE_MAX_WORDS or not _title_cased(text) or not VIEW_WORD.search(text.upper()):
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
                       "x1": max([x1] + [boxes[i][2] for i in right]), "anchor": anchor, "scale": _scale(scale_text)})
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
                          "y": round(row_y, 4), "lo": round(lo, 4), "hi": round(hi, 4)})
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
