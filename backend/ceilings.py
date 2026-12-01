"""Ceilings per room from the reflected ceiling plan, never "not done".

Live 2026-10-19 (Restaurant, Bank): asked for ceilings, the chat answered that the RCP has no
confirmed scale and measured nothing. A ceiling follows the room it covers, and the rooms are already taken off on the floor
plan, so this reads, for every room shape on the floor plan:

  * its ceiling: the room finish schedule's ceiling column for the room's number; else the ceiling tag the RCP prints
    inside the room ("ACT-1", "GYP"); else the type most rooms have (option A, a Decision);
  * its height: the schedule's ceiling height; else the RCP's "9'-0" AFF" inside the room; else the most common height;
  * where to draw it: on the RCP when the RCP is the same drawing as the floor plan (same page size, the plan's long wall
    lines drawn where the RCP draws them: CAD sheets share one model space), so the ceiling shapes sit on the RCP at the
    plan's positions. Otherwise the areas are reported from the plan rooms and nothing is drawn.

Deterministic, no model call. Points in page space unless named _norm.
"""
from __future__ import annotations

import math
import re
from collections import Counter

ALIGN_MIN = 0.25         # share of the plan's long lines the RCP draws at the same place (measured: same drawing 0.32-0.55,
                         # other sheets 0.04-0.12; an RCP leaves out doors, furniture and dimensions)
LINE_MIN_PT = 40.0
ENDPOINT_PT = 2.5
RCP_TITLE = re.compile(r"REFLECTED\s+CEILING|\bR\.?C\.?P\.?\b", re.I)
# a sheet TITLE as the index keeps it, often cut short ("REFLECTED" on Coffee Shop Georgetown A-2.0)
RCP_SHEET_TITLE = re.compile(r"REFLECTED|\bR\.?C\.?P\.?\b|CEILING\s+PLAN", re.I)
CEILING_CODE = re.compile(r"^(?:ACT|ACP|APC|GYP|GWB|GB|CLG|CL|SAT|ETR|WD|MTL|EXP|WP|PNL|PL|CP|MP)[-.]?\d{0,2}[A-Z]?$"
                          r"|^C-?\d{1,2}[A-Z]?$|^EXPOSED$|^OPEN$", re.I)
# a height: "9'-0" AFF", or on the line with a ceiling code ("10' - 0" ACT-2", Restaurant A150)
HEIGHT = re.compile(r"(\d{1,2})\s*'\s*-?\s*(\d{1,2}(?:\s+\d/\d)?)?\s*\"?")
AFF = re.compile(r"A\.?F\.?F\.?", re.I)


def _long_lines(page) -> list[tuple]:
    out = []
    for dr in page.get_drawings():
        for it in dr["items"]:
            if it[0] == "l" and math.dist((it[1].x, it[1].y), (it[2].x, it[2].y)) >= LINE_MIN_PT:
                out.append((it[1].x, it[1].y, it[2].x, it[2].y))
    return out


def same_size(plan_page, rcp_page) -> bool:
    return abs(plan_page.rect.width - rcp_page.rect.width) <= 1 and abs(plan_page.rect.height - rcp_page.rect.height) <= 1


def aligned(plan_page, rcp_page, plan_lines: list | None = None) -> float:
    """Share of the plan's long lines the RCP draws at the same place (0 when the pages differ in size). plan_lines:
    _long_lines(plan_page) when the caller already has them (a page's drawings take seconds on a dense CAD sheet)."""
    if not same_size(plan_page, rcp_page):
        return 0.0
    a, b = (plan_lines if plan_lines is not None else _long_lines(plan_page)), _long_lines(rcp_page)
    if not a or not b:
        return 0.0
    cell = ENDPOINT_PT * 2
    grid: dict = {}
    for x0, y0, x1, y1 in b:
        for x, y in ((x0, y0), (x1, y1)):
            grid.setdefault((int(x // cell), int(y // cell)), []).append((x, y))

    def has(x, y):
        gx, gy = int(x // cell), int(y // cell)
        return any(math.dist((x, y), q) <= ENDPOINT_PT for i in (-1, 0, 1) for j in (-1, 0, 1) for q in grid.get((gx + i, gy + j), ()))
    step = max(1, len(a) // 600)
    sample = a[::step]
    return sum(1 for x0, y0, x1, y1 in sample if has(x0, y0) and has(x1, y1)) / len(sample)


def labels_in(poly_norm, lines: list, W: float, H: float) -> dict:
    """{"codes": [...], "height_ft"} printed inside one room (page-fraction polygon) on the RCP. ``lines``: rcp_lines()."""
    from shapely.geometry import Point, Polygon
    try:
        poly = Polygon(poly_norm).buffer(0)
    except (ValueError, TypeError):
        return {"codes": [], "height_ft": None}
    codes, heights = [], []
    for ln in lines:
        c = Point((ln[0] + ln[2]) / 2 / W, (ln[1] + ln[3]) / 2 / H)
        if not poly.contains(c):
            continue
        text = str(ln[4])
        found = [t.strip("()[]{},.:;").upper() for t in re.split(r"\s+|/", text) if CEILING_CODE.match(t.strip("()[]{},.:;"))]
        codes += found
        m = HEIGHT.search(text)
        if m and (found or AFF.search(text)):
            heights.append(round(int(m.group(1)) + _inches(m.group(2) or "0") / 12, 3))
    return {"codes": list(dict.fromkeys(codes)), "height_ft": Counter(heights).most_common(1)[0][0] if heights else None}


def _inches(text: str) -> float:
    """'6' / '6 1/2' -> inches."""
    total = 0.0
    for part in text.split():
        if "/" in part:
            a, b = part.split("/", 1)
            total += float(a) / float(b) if b.strip("0") else 0.0
        else:
            total += float(part)
    return total


def rcp_lines(words: list) -> list:
    """Words joined into short lines (a height note "9'-0" AFF" is several words): (x0, y0, x1, y1, text)."""
    rows: dict = {}
    for w in words:
        rows.setdefault((round(w[1] / 3), ), []).append(w)
    out = []
    for ws in rows.values():
        ws.sort(key=lambda w: w[0])
        cur = None
        for w in ws:
            h = max(w[3] - w[1], 1)
            if cur and w[0] - cur[2] <= 1.2 * h:
                cur = (cur[0], min(cur[1], w[1]), w[2], max(cur[3], w[3]), cur[4] + " " + str(w[4]))
            else:
                if cur:
                    out.append(cur)
                cur = tuple(w[:4]) + (str(w[4]),)
        if cur:
            out.append(cur)
    return out


def choose(room_codes: dict, schedule_code: str | None, rcp: dict, typical_code: str | None) -> tuple[str, str]:
    """(ceiling code, where it came from) for one room."""
    if schedule_code:
        return schedule_code, "room finish schedule"
    if rcp.get("codes"):
        return rcp["codes"][0], "RCP tag in the room"
    if typical_code:
        return typical_code, "carried: the type most rooms have (Decision)"
    return "CLG", "carried: no ceiling type stated (Decision)"
