"""Fictional revision / addenda fixtures: "Maple Street Clinic" by "Example Architects" (everything here is invented).

    python e2e/revision_fixtures.py [OUTDIR]      # default: a new temporary directory (printed); about 20 s

Writes the PDFs and ground_truth.json to OUTDIR; nothing is committed (the PDFs are made on demand). The browser
helper e2e/lib/revisionApp.mjs makes them when OTP_REVISION_FX is unset (e2e/revision-60.mjs, e2e/foreman-addendum.mjs
and the revision scripts that follow). e2e/revision-fixtures.py (with a dash) is the older, smaller two-sheet set that
free-addenda.mjs and revision-known-changes.mjs use: its "clinic_bid_set.pdf" is a different drawing, so keep the two
output directories apart.

Sheets are 36 x 24 in (2592 x 1728 pt), drawn at 1/8" = 1'-0" (9 pt per foot). Plan coordinates below are in FEET in a
"world" frame: the building is x 0..120 (west -> east), y 0..40 (north -> south), walls on their centre lines; room
areas in ground_truth.json are centre-line areas. Files (see ground_truth.json "files" for every change):

  clinic_bid_set.pdf        6 sheets: A0.1, A1.1, A2.1, A5.1, E1.1, S1.1 (bid set, 2026-11-02)
  addendum_01.pdf           narrative (letter size) + A2.1: wall 104/105 moves 6'-0" east (20'-0" -> 26'-0")
  addendum_02.pdf           narrative + A2.1, A1.1, E1.1 (delta 2) + A2.2 NEW
  revision_2_full_set.pdf   every sheet re-issued (A2.2 is page 4)
  scanned_bid_A1.1.pdf / scanned_rev_A1.1.pdf   image-only scans (no text layer), the second rotated, scaled, offset
  renumbered.pdf            the Add 1 A2.1 numbered A2.01
  asi_01.pdf                ASI form + A1.1 with a new vestibule 101A
  large_set_60.pdf / large_set_60_rev.pdf       60 sheets and a 15-sheet re-issue (one box moves on each)
  door_schedule_bid.pdf / door_schedule_add3.pdf   A6.1 door + plumbing fixture schedules, and Addendum 3's re-issue

PDFs are drawn with backend/tests/pdf_fixtures.py (the suite's writer: PyMuPDF is not used outside pdfdoc) and the
scans rendered with PDFium through pdfdoc, then written with reportlab (the JPEG passes through as DCT).
"""
from __future__ import annotations

import io
import json
import math
import random
import sys
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend/tests"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import pdf_fixtures as fitz   # the test suite's PDF writer (the app's only PyMuPDF import is behind pdfdoc)

W, H = 2592, 1728
FT = 9.0                      # pt per foot at 1/8" = 1'-0"
SCALE_TXT = '1/8" = 1\'-0"'
FIRM = "EXAMPLE ARCHITECTS"
FIRM2 = "100 Sample Avenue, Springfield"
PROJECT = "MAPLE STREET CLINIC"
PROJECT2 = "Tenant Improvement - Project No. 2026-014"
TB_X0, TB_X1 = 2262, 2562      # title block strip
BLACK, GREY, LIGHT = (0, 0, 0), (0.45, 0.45, 0.45), (0.7, 0.7, 0.7)

DATES = {"bid": "2026-11-02", "add1": "2026-11-16", "add2": "2026-11-30", "rev2": "2027-01-11", "asi1": "2027-02-01"}


def oval(page, r, width=1.0):
    """An ellipse inscribed in rect r, as four bezier quarters (the fixture writer has no oval primitive)."""
    k = 0.5522847498
    cx, cy, rx, ry = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2, (r.x1 - r.x0) / 2, (r.y1 - r.y0) / 2
    pts = [((cx + rx, cy), (cx + rx, cy + k * ry), (cx + k * rx, cy + ry), (cx, cy + ry)),
           ((cx, cy + ry), (cx - k * rx, cy + ry), (cx - rx, cy + k * ry), (cx - rx, cy)),
           ((cx - rx, cy), (cx - rx, cy - k * ry), (cx - k * rx, cy - ry), (cx, cy - ry)),
           ((cx, cy - ry), (cx + k * rx, cy - ry), (cx + rx, cy - k * ry), (cx + rx, cy))]
    for a, b, c, d in pts:
        page.draw_bezier(fitz.Point(*a), fitz.Point(*b), fitz.Point(*c), fitz.Point(*d), width=width)


def fdim(ft: float) -> str:
    f = int(math.floor(ft + 1e-9)); i = int(round((ft - f) * 12))
    return f"{f}'-{i}\""


# ───────────────────────────── building model ─────────────────────────────
def base_state() -> dict:
    return {
        "w104": 80.0,          # world x of the wall between EXAM 104 and EXAM 105 (Addendum 1 -> 86)
        "split109": False,     # Addendum 2: new partition at x=105 makes room 111 IT
        "door112b": False,     # Addendum 2: second door into CONFERENCE 112
        "door106_flip": False,  # Revision 2: door 106 hinge on the other jamb
        "vestibule": False,    # ASI 001: new vestibule 101A in WAITING 101
        "extraA111": False,    # Addendum 2 E1.1: 4 type A troffers in 111
        "extraB110": False,    # Addendum 2 E1.1: 2 type B downlights in corridor 110
        "removeA101": False,   # Revision 2 E1.1: one type A removed from 101
        "footC3": "F2",        # Revision 2 S1.1: F2 -> F3 at grid C-3
        "finish104": "VCT-1",  # Revision 2 A5.1
        "row111": False,       # Revision 2 A5.1 adds the 111 row
    }


def rooms(st: dict) -> list[tuple]:
    """(number, name, x0, y0, x1, y1) in world feet, centre lines."""
    w = st["w104"]
    r = [("101", "WAITING", 0, 0, 30, 16), ("102", "RECEPTION", 30, 0, 60, 16),
         ("104", "EXAM 1", 60, 0, w, 16), ("105", "EXAM 2", w, 0, 100, 16),
         ("106", "TOILET", 100, 0, 110, 16), ("107", "CLEAN UTILITY", 110, 0, 120, 16),
         ("110", "CORRIDOR", 0, 16, 120, 22),
         ("103", "OFFICE", 0, 22, 20, 40), ("112", "CONFERENCE", 20, 22, 45, 40), ("113", "MECHANICAL", 45, 22, 60, 40),
         ("108", "NURSE STATION", 60, 22, 90, 40)]
    if st["split109"]:
        r += [("109", "STORAGE", 90, 22, 105, 40), ("111", "IT", 105, 22, 120, 40)]
    else:
        r += [("109", "STORAGE", 90, 22, 120, 40)]
    return r


def area(rm, st=None) -> float:
    a = (rm[4] - rm[2]) * (rm[5] - rm[3])
    if st and st.get("vestibule") and rm[0] == "101":
        a -= 10 * 8
    return a


def walls(st: dict) -> list[tuple]:
    """(x0, y0, x1, y1, thickness, openings[(a, b)] along the wall) world feet, axis-aligned."""
    w = st["w104"]
    ws = [(0, 0, 120, 0, 1.0, [(12, 18)]), (120, 0, 120, 40, 1.0, []), (0, 40, 120, 40, 1.0, []), (0, 0, 0, 40, 1.0, [])]
    north_doors = [(20, 28), (40, 43), (74, 77), (94, 97), (103, 106), (113, 116)]
    south_doors = [(5, 8), (30, 33), (50, 53), (70, 73), (95, 98)]
    if st["door112b"]:
        south_doors.append((38, 41))
    if st["split109"]:
        south_doors.append((110, 113))
    ws += [(0, 16, 120, 16, 0.5, north_doors), (0, 22, 120, 22, 0.5, sorted(south_doors))]
    for x in (30, 60, w, 100, 110):
        ws.append((x, 0, x, 16, 0.5, []))
    for x in (20, 45, 60, 90):
        ws.append((x, 22, x, 40, 0.5, []))
    if st["split109"]:
        ws.append((105, 22, 105, 40, 0.5, []))
    if st["vestibule"]:
        ws += [(0, 8, 10, 8, 0.5, []), (10, 0, 10, 8, 0.5, [(3, 6)])]
    return ws


def doors(st: dict) -> list[tuple]:
    """(a, b, y, dir, hinge_at_a, tag) doors in horizontal walls; dir +1 swings south (into y+), -1 north."""
    d = [(40, 43, 16, -1, True, "102"), (74, 77, 16, -1, True, "104"), (94, 97, 16, -1, True, "105"),
         (103, 106, 16, -1, not st["door106_flip"], "106"), (113, 116, 16, -1, True, "107"),
         (5, 8, 22, 1, True, "103"), (30, 33, 22, 1, True, "112"), (50, 53, 22, 1, True, "113"),
         (70, 73, 22, 1, True, "108"), (95, 98, 22, 1, True, "109"),
         (12, 15, 0, 1, True, "101A"), (15, 18, 0, 1, False, "101B")]
    if st["door112b"]:
        d.append((38, 41, 22, 1, False, "112B"))
    if st["split109"]:
        d.append((110, 113, 22, 1, True, "111"))
    return d


def fixtures(st: dict) -> tuple[list, list]:
    A = []
    A += [(x, y) for x in (7.5, 15, 22.5) for y in (5, 11)]          # 101: 6
    A += [(x, y) for x in (40, 50) for y in (5, 11)]                 # 102: 4
    A += [(66, 8), (74, 8)]                                          # 104: 2
    A += [(90, 8), (96, 8)]                                          # 105: 2
    A += [(115, 8)]                                                  # 107: 1
    A += [(6, 31), (14, 31)]                                         # 103: 2
    A += [(x, y) for x in (27, 38) for y in (27, 35)]                # 112: 4
    A += [(52.5, 31)]                                                # 113: 1
    A += [(x, y) for x in (67, 75, 83) for y in (27, 35)]            # 108: 6
    A += [(x, y) for x in (94, 100) for y in (27, 35)]               # 109: 4
    if st["extraA111"]:
        A += [(x, y) for x in (109, 115) for y in (27, 35)]          # 111: +4
    if st["removeA101"]:
        A.remove((22.5, 11))
    B = [(x, 19) for x in range(5, 120, 10)] + [(105, 8)]            # corridor 12 + toilet 1
    if st["extraB110"]:
        B += [(60, 19), (90, 19)]
    return A, B


# ───────────────────────────── drawing primitives ─────────────────────────────
class Plan:
    """Maps world feet to page points: page = origin + (x - wx0) * FT."""

    def __init__(self, page, origin, wx0=0.0, wy0=0.0, clip=None):
        self.page, self.ox, self.oy, self.wx0, self.wy0 = page, origin[0], origin[1], wx0, wy0
        self.clip = clip  # (x0, y0, x1, y1) world

    def P(self, x, y):
        return fitz.Point(self.ox + (x - self.wx0) * FT, self.oy + (y - self.wy0) * FT)

    def R(self, x0, y0, x1, y1):
        a, b = self.P(x0, y0), self.P(x1, y1)
        return fitz.Rect(min(a.x, b.x), min(a.y, b.y), max(a.x, b.x), max(a.y, b.y))


def clip_seg(x0, y0, x1, y1, clip):
    if not clip:
        return (x0, y0, x1, y1)
    cx0, cy0, cx1, cy1 = clip
    if y0 == y1:
        if y0 < cy0 or y0 > cy1:
            return None
        a, b = max(min(x0, x1), cx0), min(max(x0, x1), cx1)
        return (a, y0, b, y1) if b > a else None
    a, b = max(min(y0, y1), cy0), min(max(y0, y1), cy1)
    if x0 < cx0 or x0 > cx1:
        return None
    return (x0, a, x1, b) if b > a else None


def draw_walls(pl: Plan, ws, color=BLACK, fill=(0.55, 0.55, 0.55), thin=False):
    for (x0, y0, x1, y1, t, ops) in ws:
        seg = clip_seg(x0, y0, x1, y1, pl.clip)
        if not seg:
            continue
        x0, y0, x1, y1 = seg
        horiz = y0 == y1
        lo, hi = (x0, x1) if horiz else (y0, y1)
        pieces, cur = [], lo
        for a, b in sorted(ops):
            if b <= lo or a >= hi:
                continue
            if a > cur:
                pieces.append((cur, a))
            cur = max(cur, b)
        if cur < hi:
            pieces.append((cur, hi))
        h = t / 2
        for a, b in pieces:
            # exterior corners: extend runs by half a thickness so corners close
            ea = a - h if (a == lo and (lo in (0, 120) or lo in (0, 40))) else a
            eb = b + h if (b == hi) else b
            r = pl.R(ea, y0 - h, eb, y0 + h) if horiz else pl.R(x0 - h, ea, x0 + h, eb)
            if thin:
                pl.page.draw_rect(r, color=LIGHT, width=0.5)
            else:
                pl.page.draw_rect(r, color=color, fill=fill, width=0.6)


def draw_doors(pl: Plan, ds, thin=False):
    col = LIGHT if thin else BLACK
    for (a, b, y, d, hinge_a, tag) in ds:
        if pl.clip and not (pl.clip[0] <= a and b <= pl.clip[2]):
            continue
        hx, fx = (a, b) if hinge_a else (b, a)
        w = abs(b - a)
        hinge, open_end = pl.P(hx, y), pl.P(hx, y + d * w)
        pl.page.draw_line(hinge, open_end, color=col, width=1.0)                    # leaf
        # quarter arc from the free jamb (fx, y) to the open leaf end, centred on the hinge (bezier, k = 0.5523)
        k = 0.5523 * w
        sx = 1 if fx > hx else -1
        p0, p3 = pl.P(fx, y), pl.P(hx, y + d * w)
        c1, c2 = pl.P(fx, y + d * k), pl.P(hx + sx * k, y + d * w)
        sh = pl.page.new_shape()
        sh.draw_bezier(p0, c1, c2, p3)
        sh.finish(color=col, width=0.5)
        sh.commit()
        if not thin:
            mid = pl.P((a + b) / 2, y + d * (w + 1.6))
            pl.page.insert_text(fitz.Point(mid.x - 7, mid.y + 3), tag, fontsize=6, color=GREY)


def draw_room_tags(pl: Plan, rs, st=None, light=False):
    for (num, name, x0, y0, x1, y1) in rs:
        if pl.clip and not (pl.clip[0] <= x0 and x1 <= pl.clip[2] + 1e-6):
            if num != "110":
                continue
            x0, x1 = max(x0, pl.clip[0]), min(x1, pl.clip[2])
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if num == "101" and st and st.get("vestibule"):
            cx, cy = 20, 9
        c = pl.P(cx, cy)
        col = LIGHT if light else BLACK
        tw = fitz.get_text_length(name, fontsize=8)
        pl.page.insert_text(fitz.Point(c.x - tw / 2, c.y - 2), name, fontsize=8, color=col)
        bw = fitz.get_text_length(num, fontsize=9) + 8
        pl.page.draw_rect(fitz.Rect(c.x - bw / 2, c.y + 1, c.x + bw / 2, c.y + 13), color=col, width=0.6)
        pl.page.insert_text(fitz.Point(c.x - bw / 2 + 4, c.y + 10.5), num, fontsize=9, color=col)
    if st and st.get("vestibule") and not light:
        c = pl.P(5, 4)
        pl.page.insert_text(fitz.Point(c.x - 16, c.y - 2), "VESTIBULE", fontsize=6)
        pl.page.draw_rect(fitz.Rect(c.x - 11, c.y + 1, c.x + 11, c.y + 11), width=0.6)
        pl.page.insert_text(fitz.Point(c.x - 9, c.y + 9), "101A", fontsize=7)


def dim_string(pl: Plan, xs, y, above=True):
    """A horizontal chain of dimensions at world y between successive xs."""
    page = pl.page
    a, b = pl.P(xs[0], y), pl.P(xs[-1], y)
    page.draw_line(a, b, width=0.5)
    for x in xs:
        p = pl.P(x, y)
        page.draw_line(fitz.Point(p.x - 3, p.y + 3), fitz.Point(p.x + 3, p.y - 3), width=0.8)
        page.draw_line(fitz.Point(p.x, p.y - 5), fitz.Point(p.x, p.y + 5), width=0.4)
    for x0, x1 in zip(xs, xs[1:]):
        t = fdim(x1 - x0)
        m = pl.P((x0 + x1) / 2, y)
        tw = fitz.get_text_length(t, fontsize=7)
        page.insert_text(fitz.Point(m.x - tw / 2, m.y - 3 if above else m.y + 9), t, fontsize=7)


def dim_vertical(pl: Plan, ys, x):
    page = pl.page
    page.draw_line(pl.P(x, ys[0]), pl.P(x, ys[-1]), width=0.5)
    for y in ys:
        p = pl.P(x, y)
        page.draw_line(fitz.Point(p.x - 3, p.y + 3), fitz.Point(p.x + 3, p.y - 3), width=0.8)
    for y0, y1 in zip(ys, ys[1:]):
        m = pl.P(x, (y0 + y1) / 2)
        page.insert_text(fitz.Point(m.x - 4, m.y + 12), fdim(y1 - y0), fontsize=7, rotate=90)


def cloud(page, rect: fitz.Rect, bump=14.0, color=(0.8, 0, 0)):
    """A revision cloud: a chain of outward arcs (cubic beziers) around rect, clockwise."""
    sh = page.new_shape()
    corners = [rect.tl, rect.tr, rect.br, rect.bl, rect.tl]
    for p, q in zip(corners, corners[1:]):
        L = math.hypot(q.x - p.x, q.y - p.y)
        n = max(2, int(round(L / bump)))
        ux, uy = (q.x - p.x) / L, (q.y - p.y) / L
        nx, ny = uy, -ux                                     # outward for a clockwise (screen) loop
        for i in range(n):
            a = fitz.Point(p.x + ux * L * i / n, p.y + uy * L * i / n)
            b = fitz.Point(p.x + ux * L * (i + 1) / n, p.y + uy * L * (i + 1) / n)
            s = L / n
            c1 = fitz.Point(a.x + ux * s * 0.1 + nx * s * 0.65, a.y + uy * s * 0.1 + ny * s * 0.65)
            c2 = fitz.Point(b.x - ux * s * 0.1 + nx * s * 0.65, b.y - uy * s * 0.1 + ny * s * 0.65)
            sh.draw_bezier(a, c1, c2, b)
    sh.finish(color=color, width=1.2, closePath=False)
    sh.commit()


def delta(page, at: fitz.Point, label: str, size=22, color=(0.8, 0, 0)):
    p1, p2, p3 = fitz.Point(at.x, at.y - size * 0.8), fitz.Point(at.x - size / 2, at.y + size * 0.2), fitz.Point(at.x + size / 2, at.y + size * 0.2)
    page.draw_polyline([p1, p2, p3, p1], color=color, width=1.2)
    tw = fitz.get_text_length(label, fontsize=9)
    page.insert_text(fitz.Point(at.x - tw / 2, at.y + 1), label, fontsize=9, color=color)


def wrap(text, width_pt, fs):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if fitz.get_text_length(t, fontsize=fs) > width_pt and cur:
            lines.append(cur); cur = w
        else:
            cur = t
    if cur:
        lines.append(cur)
    return lines


def title_block(page, number, title, revs, date, scale=SCALE_TXT, issue="BID SET"):
    x0, x1 = TB_X0, TB_X1
    page.draw_rect(fitz.Rect(30, 30, W - 30, H - 30), width=2)
    page.draw_line(fitz.Point(x0, 30), fitz.Point(x0, H - 30), width=2)
    T = lambda x, y, t, fs=8, col=BLACK: page.insert_text(fitz.Point(x, y), t, fontsize=fs, color=col)
    T(x0 + 14, 70, FIRM, 16); T(x0 + 14, 88, FIRM2, 8); T(x0 + 14, 100, "Fictional firm for testing", 7, GREY)
    page.draw_line(fitz.Point(x0, 120), fitz.Point(x1, 120), width=1)
    T(x0 + 14, 140, "PROJECT", 7); T(x0 + 14, 162, PROJECT, 14); T(x0 + 14, 178, PROJECT2, 8)
    page.draw_line(fitz.Point(x0, 200), fitz.Point(x1, 200), width=1)
    # revision block
    T(x0 + 14, 222, "REVISIONS", 9)
    ytop = 232
    page.draw_rect(fitz.Rect(x0 + 10, ytop, x1 - 10, ytop + 20 + 18 * 6), width=0.6)
    page.draw_line(fitz.Point(x0 + 10, ytop + 20), fitz.Point(x1 - 10, ytop + 20), width=0.6)
    page.draw_line(fitz.Point(x0 + 44, ytop), fitz.Point(x0 + 44, ytop + 20 + 18 * 6), width=0.6)
    page.draw_line(fitz.Point(x1 - 80, ytop), fitz.Point(x1 - 80, ytop + 20 + 18 * 6), width=0.6)
    T(x0 + 16, ytop + 14, "NO.", 7); T(x0 + 50, ytop + 14, "DESCRIPTION", 7); T(x1 - 74, ytop + 14, "DATE", 7)
    for i, (no, desc, d) in enumerate(revs):
        y = ytop + 20 + 18 * i + 13
        T(x0 + 18, y, str(no), 8); T(x0 + 50, y, desc, 7); T(x1 - 74, y, d, 7)
        page.draw_line(fitz.Point(x0 + 10, ytop + 20 + 18 * (i + 1)), fitz.Point(x1 - 10, ytop + 20 + 18 * (i + 1)), width=0.3)
    T(x0 + 14, 420, "ISSUE", 7); T(x0 + 14, 436, issue, 10)
    # title / scale / date / number
    page.draw_line(fitz.Point(x0, 1360), fitz.Point(x1, 1360), width=1)
    T(x0 + 14, 1376, "SHEET TITLE", 7)
    for i, line in enumerate(wrap(title, x1 - x0 - 28, 13)):
        T(x0 + 14, 1396 + 16 * i, line, 13)
    page.draw_line(fitz.Point(x0, 1450), fitz.Point(x1, 1450), width=1)
    page.draw_line(fitz.Point((x0 + x1) / 2, 1450), fitz.Point((x0 + x1) / 2, 1510), width=1)
    T(x0 + 14, 1466, "SCALE", 7); T(x0 + 14, 1488, scale, 10)
    T((x0 + x1) / 2 + 10, 1466, "DATE", 7); T((x0 + x1) / 2 + 10, 1488, date, 10)
    page.draw_line(fitz.Point(x0, 1510), fitz.Point(x1, 1510), width=1)
    T(x0 + 14, 1528, "SHEET NUMBER", 8)
    T(x0 + 60, 1610, number, 44)


def drawing_title(page, at, title, scale=SCALE_TXT):
    x, y = at
    page.draw_circle(fitz.Point(x + 18, y - 6), 16, width=1)
    page.insert_text(fitz.Point(x + 11, y - 2), "1", fontsize=12)
    page.insert_text(fitz.Point(x + 44, y - 6), title, fontsize=16)
    page.draw_line(fitz.Point(x + 44, y), fitz.Point(x + 420, y), width=1.5)
    page.insert_text(fitz.Point(x + 44, y + 14), f"SCALE: {scale}", fontsize=10)


def north_arrow(page, at):
    x, y = at
    page.draw_circle(fitz.Point(x, y), 20, width=1)
    page.draw_polyline([fitz.Point(x, y - 26), fitz.Point(x - 7, y + 8), fitz.Point(x, y + 2), fitz.Point(x + 7, y + 8), fitz.Point(x, y - 26)], width=1, fill=BLACK)
    page.insert_text(fitz.Point(x - 4, y - 30), "N", fontsize=10)


def general_notes(page, at, notes):
    x, y = at
    page.insert_text(fitz.Point(x, y), "GENERAL NOTES", fontsize=10)
    for i, n in enumerate(notes):
        page.insert_text(fitz.Point(x, y + 16 + 13 * i), f"{i + 1}. {n}", fontsize=7.5)


# ───────────────────────────── sheets ─────────────────────────────
SHEETS = [("A0.1", "COVER SHEET AND SHEET INDEX"), ("A1.1", "FLOOR PLAN"), ("A2.1", "ENLARGED PLAN - EXAM SUITE"),
          ("A5.1", "ROOM FINISH SCHEDULE"), ("E1.1", "LIGHTING PLAN"), ("S1.1", "FOUNDATION PLAN")]
A1_ORIGIN = (600, 520)
A2_ORIGIN = (700, 480)          # world x 60 maps here


def plan_floor(page, st, origin=A1_ORIGIN, clip=None, wx0=0.0, dims=True):
    pl = Plan(page, origin, wx0=wx0, clip=clip)
    draw_walls(pl, walls(st))
    draw_doors(pl, doors(st))
    rs = rooms(st)
    draw_room_tags(pl, rs, st)
    if dims:
        lo = clip[0] if clip else 0
        hi = clip[2] if clip else 120
        xs = sorted({x for x in [0, 30, 60, st["w104"], 100, 110, 120] if lo <= x <= hi})
        dim_string(pl, xs, -5)
        xs2 = sorted({x for x in [0, 20, 45, 60, 90, 120] + ([105] if st["split109"] else []) if lo <= x <= hi})
        dim_string(pl, xs2, 45, above=False)
        dim_vertical(pl, [0, 16, 22, 40], lo - 5)
        dim_string(pl, [lo, hi], -9)
    return pl


def sheet_A01(doc, revs, date, index_cols, issue):
    page = doc.new_page(width=W, height=H)
    page.insert_text(fitz.Point(140, 260), PROJECT, fontsize=48)
    page.insert_text(fitz.Point(140, 300), "TENANT IMPROVEMENT", fontsize=20)
    page.insert_text(fitz.Point(140, 330), "123 Maple Street, Springfield (fictional project for software testing)", fontsize=12)
    page.insert_text(fitz.Point(140, 380), f"ARCHITECT: {FIRM}", fontsize=12)
    page.insert_text(fitz.Point(140, 398), "OWNER: Maple Street Health Partners (fictional)", fontsize=12)
    # sheet index
    x, y = 140, 520
    page.insert_text(fitz.Point(x, y - 14), "SHEET INDEX", fontsize=16)
    cols = ["SHEET NO.", "SHEET TITLE"] + [c[0] for c in index_cols]
    widths = [100, 360] + [70] * len(index_cols)
    rows = index_cols[0][1]  # list of (num, title)
    allrows = []
    seen = set()
    for _, rs in index_cols:
        for r in rs:
            if r[0] not in seen:
                seen.add(r[0]); allrows.append(r)
    total = sum(widths)
    page.draw_rect(fitz.Rect(x, y, x + total, y + 22 * (len(allrows) + 1)), width=1)
    cx = x
    for c, w in zip(cols, widths):
        page.insert_text(fitz.Point(cx + 6, y + 15), c, fontsize=9)
        cx += w
        page.draw_line(fitz.Point(cx, y), fitz.Point(cx, y + 22 * (len(allrows) + 1)), width=0.5)
    for i, (num, title) in enumerate(allrows):
        yy = y + 22 * (i + 1)
        page.draw_line(fitz.Point(x, yy), fitz.Point(x + total, yy), width=0.5)
        page.insert_text(fitz.Point(x + 6, yy + 15), num, fontsize=9)
        page.insert_text(fitz.Point(x + 106, yy + 15), title, fontsize=9)
        cx = x + 460
        for _, rs in index_cols:
            if any(r[0] == num for r in rs):
                page.insert_text(fitz.Point(cx + 30, yy + 15), "X", fontsize=9)
            cx += 70
    general_notes(page, (140, 1000), ["ALL DRAWINGS ARE FICTIONAL AND FOR SOFTWARE TESTING ONLY.",
                                      "DRAWN SCALE ON PLAN SHEETS: 1/8\" = 1'-0\" UNLESS NOTED.",
                                      "DIMENSIONS ARE TO CENTERLINE OF WALL UNLESS NOTED."])
    title_block(page, "A0.1", "COVER SHEET AND SHEET INDEX", revs, date, scale="NONE", issue=issue)
    return page


def sheet_A11(doc, st, revs, date, issue, clouds=(), deltas=()):
    page = doc.new_page(width=W, height=H)
    plan_floor(page, st)
    drawing_title(page, (600, 1000), "FLOOR PLAN")
    north_arrow(page, (1800, 560))
    general_notes(page, (1500, 1100), ["SEE A2.1 FOR ENLARGED PLAN OF EXAM SUITE.", "SEE A5.1 FOR ROOM FINISHES.",
                                       "ALL INTERIOR PARTITIONS TYPE P1 UNLESS NOTED."])
    for c in clouds:
        cloud(page, Plan(page, A1_ORIGIN).R(*c))
    for (x, y, lab) in deltas:
        delta(page, Plan(page, A1_ORIGIN).P(x, y), lab)
    title_block(page, "A1.1", "FLOOR PLAN", revs, date, issue=issue)
    return page


def sheet_A21(doc, st, revs, date, issue, number="A2.1", clouds=(), deltas=()):
    page = doc.new_page(width=W, height=H)
    clip = (60, -1, 120, 41)
    plan_floor(page, st, origin=A2_ORIGIN, clip=clip, wx0=60)
    drawing_title(page, (700, 980), "ENLARGED PLAN - EXAM SUITE")
    north_arrow(page, (1450, 500))
    general_notes(page, (1300, 1100), ["PARTIAL PLAN; SEE A1.1 FOR OVERALL FLOOR PLAN.",
                                       "PROVIDE BLOCKING FOR WALL-MOUNTED EQUIPMENT IN EXAM ROOMS."])
    pl = Plan(page, A2_ORIGIN, wx0=60)
    for c in clouds:
        cloud(page, pl.R(*c))
    for (x, y, lab) in deltas:
        delta(page, pl.P(x, y), lab)
    title_block(page, number, "ENLARGED PLAN - EXAM SUITE", revs, date, issue=issue)
    return page


FINISH_ROWS = [("101", "WAITING", "LVT-1", "RB-1", "PT-1", "ACT-1", "9'-0\"", ""),
               ("102", "RECEPTION", "LVT-1", "RB-1", "PT-1", "ACT-1", "9'-0\"", ""),
               ("103", "OFFICE", "CPT-1", "RB-1", "PT-1", "ACT-1", "9'-0\"", ""),
               ("104", "EXAM 1", "VCT-1", "RB-1", "PT-2", "ACT-1", "9'-0\"", ""),
               ("105", "EXAM 2", "VCT-1", "RB-1", "PT-2", "ACT-1", "9'-0\"", ""),
               ("106", "TOILET", "CT-1", "CTB-1", "CT-2", "GYP-1", "8'-0\"", "FULL HEIGHT TILE AT WET WALL"),
               ("107", "CLEAN UTILITY", "VCT-1", "RB-1", "PT-2", "ACT-1", "9'-0\"", ""),
               ("108", "NURSE STATION", "LVT-1", "RB-1", "PT-1", "ACT-1", "9'-0\"", ""),
               ("109", "STORAGE", "SC-1", "RB-1", "PT-1", "EXP", "10'-0\"", ""),
               ("110", "CORRIDOR", "VCT-1", "RB-1", "PT-1", "ACT-1", "9'-0\"", ""),
               ("112", "CONFERENCE", "CPT-1", "RB-1", "PT-1", "ACT-1", "9'-0\"", ""),
               ("113", "MECHANICAL", "SC-1", "RB-1", "PT-1", "EXP", "--", "")]


def sheet_A51(doc, st, revs, date, issue, clouds=False):
    page = doc.new_page(width=W, height=H)
    rows = [list(r) for r in FINISH_ROWS]
    for r in rows:
        if r[0] == "104":
            r[2] = st["finish104"]
    if st["row111"]:
        rows.insert(9, ["111", "IT", "SC-1", "RB-1", "PT-1", "ACT-1", "9'-0\"", "ADDED REV 2"])
    x, y = 200, 260
    page.insert_text(fitz.Point(x, y - 20), "ROOM FINISH SCHEDULE", fontsize=18)
    cols = ["ROOM NO.", "ROOM NAME", "FLOOR", "BASE", "WALLS", "CEILING", "CLG HT", "REMARKS"]
    widths = [90, 220, 90, 90, 90, 90, 80, 300]
    total, rh = sum(widths), 26
    page.draw_rect(fitz.Rect(x, y, x + total, y + rh * (len(rows) + 1)), width=1.2)
    cx = x
    for c, w in zip(cols, widths):
        page.insert_text(fitz.Point(cx + 6, y + 17), c, fontsize=10)
        cx += w
        page.draw_line(fitz.Point(cx, y), fitz.Point(cx, y + rh * (len(rows) + 1)), width=0.6)
    for i, r in enumerate(rows):
        yy = y + rh * (i + 1)
        page.draw_line(fitz.Point(x, yy), fitz.Point(x + total, yy), width=0.6)
        cx = x
        for v, w in zip(r, widths):
            page.insert_text(fitz.Point(cx + 6, yy + 17), v, fontsize=10)
            cx += w
        if clouds and r[0] in ("104", "111"):
            cloud(page, fitz.Rect(x - 6, yy - 4, x + total + 6, yy + rh + 4), bump=12)
            delta(page, fitz.Point(x - 26, yy + 18), "2")
    legend = [("LVT-1", "LUXURY VINYL TILE"), ("VCT-1", "VINYL COMPOSITION TILE"), ("CPT-1", "CARPET TILE"),
              ("CT-1", "CERAMIC FLOOR TILE"), ("CT-2", "CERAMIC WALL TILE"), ("SC-1", "SEALED CONCRETE"),
              ("RB-1", "4\" RUBBER BASE"), ("CTB-1", "CERAMIC TILE BASE"), ("PT-1", "PAINT, EGGSHELL"),
              ("PT-2", "PAINT, SEMI-GLOSS"), ("ACT-1", "2x2 ACOUSTICAL CEILING TILE"), ("GYP-1", "PAINTED GYPSUM BOARD"),
              ("EXP", "EXPOSED STRUCTURE")]
    ly = y + rh * (len(rows) + 1) + 80
    page.insert_text(fitz.Point(x, ly), "FINISH LEGEND", fontsize=14)
    for i, (k, v) in enumerate(legend):
        page.insert_text(fitz.Point(x, ly + 22 + 16 * i), k, fontsize=10)
        page.insert_text(fitz.Point(x + 90, ly + 22 + 16 * i), v, fontsize=10)
    title_block(page, "A5.1", "ROOM FINISH SCHEDULE", revs, date, scale="NONE", issue=issue)
    return page


def sheet_E11(doc, st, revs, date, issue, clouds=(), deltas=()):
    page = doc.new_page(width=W, height=H)
    pl = Plan(page, A1_ORIGIN)
    draw_walls(pl, walls(st), thin=True)
    draw_doors(pl, doors(st), thin=True)
    draw_room_tags(pl, rooms(st), light=True)
    A, B = fixtures(st)
    for (x, y) in A:
        r = pl.R(x - 1, y - 2, x + 1, y + 2)
        page.draw_rect(r, width=1.0)
        page.draw_line(r.tl, r.br, width=0.4)
        page.insert_text(fitz.Point(r.x1 + 2, r.y0 + 6), "A", fontsize=6)
    for (x, y) in B:
        c = pl.P(x, y)
        page.draw_circle(c, 0.75 * FT, width=1.0)
        page.insert_text(fitz.Point(c.x + 8, c.y - 4), "B", fontsize=6)
    for c in clouds:
        cloud(page, pl.R(*c))
    for (x, y, lab) in deltas:
        delta(page, pl.P(x, y), lab)
    drawing_title(page, (600, 1000), "LIGHTING PLAN")
    north_arrow(page, (1800, 560))
    # fixture schedule
    fx, fy = 1500, 1100
    page.insert_text(fitz.Point(fx, fy), "LIGHT FIXTURE SCHEDULE", fontsize=11)
    for i, (t, d) in enumerate([("A", "2x4 LED TROFFER, RECESSED, 4000K"), ("B", "6\" LED DOWNLIGHT, RECESSED, 3500K")]):
        page.insert_text(fitz.Point(fx, fy + 18 + 14 * i), f"TYPE {t}   {d}", fontsize=8)
    title_block(page, "E1.1", "LIGHTING PLAN", revs, date, issue=issue)
    return page


def sheet_S11(doc, st, revs, date, issue, clouds=(), deltas=()):
    page = doc.new_page(width=W, height=H)
    pl = Plan(page, A1_ORIGIN)
    gx = {"A": 0, "B": 30, "C": 60, "D": 90, "E": 120}
    gy = {"1": 0, "2": 20, "3": 40}
    for k, x in gx.items():
        page.draw_line(pl.P(x, -8), pl.P(x, 48), width=0.5, dashes="[6 3] 0")
        c = pl.P(x, -11)
        page.draw_circle(c, 10, width=0.8)
        page.insert_text(fitz.Point(c.x - 3.5, c.y + 4), k, fontsize=10)
    for k, y in gy.items():
        page.draw_line(pl.P(-8, y), pl.P(128, y), width=0.5, dashes="[6 3] 0")
        c = pl.P(-11, y)
        page.draw_circle(c, 10, width=0.8)
        page.insert_text(fitz.Point(c.x - 3, c.y + 4), k, fontsize=10)
    # continuous perimeter footing (2'-0" wide) as dashed lines either side of the exterior wall
    for off in (-1, 1):
        page.draw_rect(pl.R(0 + off, 0 + off, 120 - off, 40 - off), width=0.6, dashes="[4 2] 0")
    page.draw_rect(pl.R(0, 0, 120, 40), width=1.4)
    for gk, x in gx.items():
        for rk, y in gy.items():
            t = st["footC3"] if (gk, rk) == ("C", "3") else "F2"
            s = 2.5 if t == "F3" else 2.0
            page.draw_rect(pl.R(x - s, y - s, x + s, y + s), width=1.0, dashes="[3 2] 0")
            c = pl.P(x + s + 0.5, y - s - 0.5)
            page.insert_text(fitz.Point(c.x, c.y), t, fontsize=7)
    for c in clouds:
        cloud(page, pl.R(*c))
    for (x, y, lab) in deltas:
        delta(page, pl.P(x, y), lab)
    drawing_title(page, (600, 1000), "FOUNDATION PLAN")
    fx, fy = 1500, 1100
    page.insert_text(fitz.Point(fx, fy), "FOOTING SCHEDULE", fontsize=11)
    page.insert_text(fitz.Point(fx, fy + 18), "F2   4'-0\" x 4'-0\" x 1'-0\" DEEP, (5) #5 E.W.", fontsize=8)
    page.insert_text(fitz.Point(fx, fy + 32), "F3   5'-0\" x 5'-0\" x 1'-2\" DEEP, (6) #5 E.W.", fontsize=8)
    page.insert_text(fitz.Point(fx, fy + 46), "CONTINUOUS FOOTING 2'-0\" WIDE x 1'-0\" DEEP AT PERIMETER", fontsize=8)
    title_block(page, "S1.1", "FOUNDATION PLAN", revs, date, issue=issue)
    return page


def sheet_A22(doc, revs, date, issue):
    page = doc.new_page(width=W, height=H)
    st = base_state(); st.update(w104=86.0, split109=True, door112b=True)
    pl = Plan(page, (900, 500), wx0=100, clip=(100, -1, 110, 17))
    draw_walls(pl, walls(st)); draw_doors(pl, doors(st))
    # WC, lavatory, grab bars
    oval(page, pl.R(101.2, 2, 103.2, 5), width=1); page.draw_rect(pl.R(101, 1, 103.4, 2), width=1)
    page.draw_rect(pl.R(106.5, 1, 109, 3), width=1); oval(page, pl.R(107, 1.4, 108.5, 2.7), width=0.6)
    page.draw_line(pl.P(100.6, 3), pl.P(100.6, 7), width=1.5); page.draw_line(pl.P(101, 0.6), pl.P(104.5, 0.6), width=1.5)
    page.insert_text(pl.P(103.2, 10), "TOILET", fontsize=8)
    page.insert_text(pl.P(103.6, 11.4), "106", fontsize=9)
    dim_string(pl, [100, 110], -4)
    drawing_title(page, (900, 760), "ENLARGED TOILET PLAN")
    # interior elevation
    ex, ey = 1350, 400
    page.draw_rect(fitz.Rect(ex, ey, ex + 90, ey + 72), width=1)
    for i in range(1, 9):
        page.draw_line(fitz.Point(ex, ey + 8 * i), fitz.Point(ex + 90, ey + 8 * i), width=0.3)
    page.insert_text(fitz.Point(ex, ey + 90), "ELEVATION - WET WALL (CT-2 FULL HEIGHT)", fontsize=9)
    drawing_title(page, (1350, 760), "TOILET 106 - INTERIOR ELEVATION")
    title_block(page, "A2.2", "ENLARGED TOILET PLAN AND ELEVATIONS", revs, date, issue=issue)
    return page


def narrative(doc, title_lines, items, attached):
    page = doc.new_page(width=612, height=792)
    y = 72
    page.insert_text(fitz.Point(72, y), FIRM, fontsize=14); y += 16
    page.insert_text(fitz.Point(72, y), FIRM2 + " (fictional)", fontsize=9); y += 34
    for i, t in enumerate(title_lines):
        page.insert_text(fitz.Point(72, y), t, fontsize=16 if i == 0 else 10); y += 22 if i == 0 else 14
    y += 10
    page.insert_text(fitz.Point(72, y), "This addendum forms part of the Contract Documents and modifies them as follows:", fontsize=9); y += 22
    for head, body in items:
        page.insert_text(fitz.Point(72, y), head, fontsize=10); y += 14
        for line in wrap(body, 460, 9):
            page.insert_text(fitz.Point(90, y), line, fontsize=9); y += 12
        y += 8
    y += 10
    page.insert_text(fitz.Point(72, y), "ATTACHED DRAWINGS:", fontsize=10); y += 14
    for a in attached:
        page.insert_text(fitz.Point(90, y), a, fontsize=9); y += 12
    page.insert_text(fitz.Point(72, 740), "Acknowledge receipt of this addendum on the bid form. Failure to do so may disqualify the bidder.", fontsize=8)
    return page


# ───────────────────────────── states ─────────────────────────────
BID_REVS = [("0", "BID SET", DATES["bid"])]
ADD1_REVS = BID_REVS + [("1", "ADDENDUM NO. 1", DATES["add1"])]
ADD2_REVS_A21 = ADD1_REVS + [("2", "ADDENDUM NO. 2", DATES["add2"])]
ADD2_REVS = BID_REVS + [("2", "ADDENDUM NO. 2", DATES["add2"])]
REV2_REVS = BID_REVS + [("1", "ADDENDUM NO. 1", DATES["add1"]), ("2", "REVISION 2 (INCL. ADDENDUM NO. 2)", DATES["rev2"])]


def st_bid():
    return base_state()


def st_add1():
    s = base_state(); s["w104"] = 86.0; return s


def st_add2():
    s = st_add1(); s.update(split109=True, door112b=True, extraA111=True, extraB110=True); return s


def st_rev2():
    s = st_add2(); s.update(door106_flip=True, removeA101=True, footC3="F3", finish104="LVT-1", row111=True); return s


def write_bid(out: Path):
    d = fitz.open(); st = st_bid()
    sheet_A01(d, BID_REVS, DATES["bid"], [("BID", SHEETS)], "BID SET")
    sheet_A11(d, st, BID_REVS, DATES["bid"], "BID SET")
    sheet_A21(d, st, BID_REVS, DATES["bid"], "BID SET")
    sheet_A51(d, st, BID_REVS, DATES["bid"], "BID SET")
    sheet_E11(d, st, BID_REVS, DATES["bid"], "BID SET")
    sheet_S11(d, st, BID_REVS, DATES["bid"], "BID SET")
    d.save(out / "clinic_bid_set.pdf")


def write_add1(out: Path, number="A2.1", name="addendum_01.pdf", with_narrative=True):
    d = fitz.open()
    if with_narrative:
        narrative(d, ["ADDENDUM NO. 1", f"Project: {PROJECT} - {PROJECT2}", f"Date: {DATES['add1']}"],
                  [("ITEM 1 - SHEET A2.1 ENLARGED PLAN - EXAM SUITE: REVISED (DELTA 1).",
                    "The wall between EXAM 1 (104) and EXAM 2 (105) is moved 6'-0\" east. EXAM 104 is now 26'-0\" x 16'-0\" "
                    "(416 SF); EXAM 105 is now 14'-0\" x 16'-0\" (224 SF). Doors 104 and 105 are unchanged."),
                   ("ITEM 2 - BID DATE.", "The bid date is unchanged. Questions are due 2026-11-20."),
                   ("ITEM 3 - SHEET A1.1.", "A1.1 will be revised to match in a later addendum; A2.1 governs.")],
                  ["A2.1 ENLARGED PLAN - EXAM SUITE (REV 1)"])
    sheet_A21(d, st_add1(), ADD1_REVS, DATES["add1"], "ADDENDUM NO. 1", number=number,
              clouds=[(77, -2, 89, 17.5)], deltas=[(92, -3, "1")])
    d.save(out / name)


def write_add2(out: Path):
    d = fitz.open(); st = st_add2()
    narrative(d, ["ADDENDUM NO. 2", f"Project: {PROJECT} - {PROJECT2}", f"Date: {DATES['add2']}"],
              [("ITEM 1 - SHEET A1.1 FLOOR PLAN: REVISED (DELTA 2).",
                "Incorporates Addendum No. 1 (wall between 104 and 105 moved 6'-0\" east). Add door 112B from CORRIDOR 110 "
                "into CONFERENCE 112. STORAGE 109 is divided: new partition 15'-0\" east of the 108/109 wall; new room 111 IT "
                "with door 111 from the corridor."),
               ("ITEM 2 - SHEET A2.1 ENLARGED PLAN - EXAM SUITE: REVISED (DELTA 2).",
                "STORAGE 109 divided as above: 109 is now 15'-0\" x 18'-0\" (270 SF), new 111 IT 15'-0\" x 18'-0\" (270 SF)."),
               ("ITEM 3 - SHEET E1.1 LIGHTING PLAN: REVISED (DELTA 2).",
                "Add four (4) type A troffers in 111 IT and two (2) type B downlights in CORRIDOR 110."),
               ("ITEM 4 - NEW SHEET A2.2 ENLARGED TOILET PLAN AND ELEVATIONS.", "Added. Supersedes no sheet.")],
              ["A1.1 FLOOR PLAN (REV 2)", "A2.1 ENLARGED PLAN - EXAM SUITE (REV 2)", "E1.1 LIGHTING PLAN (REV 2)",
               "A2.2 ENLARGED TOILET PLAN AND ELEVATIONS (NEW)"])
    sheet_A21(d, st, ADD2_REVS_A21, DATES["add2"], "ADDENDUM NO. 2",
              clouds=[(103, 20.5, 121.5, 41.5)], deltas=[(92, -3, "1"), (123, 20, "2")])
    sheet_A11(d, st, ADD2_REVS, DATES["add2"], "ADDENDUM NO. 2",
              clouds=[(77, -2, 89, 17.5), (36, 20.5, 43, 26), (103, 20.5, 121.5, 41.5)],
              deltas=[(92, -3, "2"), (44, 28, "2"), (123, 20, "2")])
    sheet_E11(d, st, ADD2_REVS, DATES["add2"], "ADDENDUM NO. 2",
              clouds=[(105.5, 23.5, 119.5, 38.5), (57, 17, 63, 21), (87, 17, 93, 21)],
              deltas=[(123, 24, "2"), (60, 14.5, "2"), (90, 14.5, "2")])
    sheet_A22(d, [("2", "ADDENDUM NO. 2", DATES["add2"])], DATES["add2"], "ADDENDUM NO. 2")
    d.save(out / "addendum_02.pdf")


def write_rev2(out: Path):
    d = fitz.open(); st = st_rev2()
    rows = SHEETS[:3] + [("A2.2", "ENLARGED TOILET PLAN AND ELEVATIONS")] + SHEETS[3:]
    sheet_A01(d, REV2_REVS, DATES["rev2"], [("BID", SHEETS), ("ADD 1", [("A2.1", "")]), ("REV 2", rows)], "REVISION 2")
    sheet_A11(d, st, REV2_REVS, DATES["rev2"], "REVISION 2", clouds=[(101.5, 9, 108.5, 17.5)], deltas=[(110, 9, "2")])
    sheet_A21(d, st, REV2_REVS, DATES["rev2"], "REVISION 2", clouds=[(101.5, 9, 108.5, 17.5)], deltas=[(110, 9, "2")])
    sheet_A22(d, REV2_REVS, DATES["rev2"], "REVISION 2")
    sheet_A51(d, st, REV2_REVS, DATES["rev2"], "REVISION 2", clouds=True)
    sheet_E11(d, st, REV2_REVS, DATES["rev2"], "REVISION 2", clouds=[(19, 7.5, 26, 14.5)], deltas=[(28, 6, "2")])
    sheet_S11(d, st, REV2_REVS, DATES["rev2"], "REVISION 2", clouds=[(56, 36, 64, 44)], deltas=[(66, 44, "2")])
    d.save(out / "revision_2_full_set.pdf")


def write_asi(out: Path):
    d = fitz.open()
    page = d.new_page(width=612, height=792)
    T = lambda y, t, fs=9, x=72: page.insert_text(fitz.Point(x, y), t, fontsize=fs)
    T(72, FIRM, 14); T(86, FIRM2 + " (fictional)", 8)
    T(120, "ARCHITECT'S SUPPLEMENTAL INSTRUCTION", 15); T(140, "ASI No. 001", 12)
    page.draw_rect(fitz.Rect(72, 155, 540, 260), width=0.8)
    for i, (k, v) in enumerate([("PROJECT:", f"{PROJECT} - {PROJECT2}"), ("OWNER:", "Maple Street Health Partners (fictional)"),
                                ("CONTRACTOR:", "Sample Builders Co. (fictional)"), ("DATE OF ISSUANCE:", DATES["asi1"]),
                                ("ARCHITECT'S PROJECT NO.:", "2026-014")]):
        T(172 + 18 * i, k, 9, 80); T(172 + 18 * i, v, 9, 240)
    T(290, "The Work shall be carried out in accordance with the following supplemental instructions issued in accordance", 8)
    T(301, "with the Contract Documents without change in Contract Sum or Contract Time.", 8)
    T(330, "DESCRIPTION:", 10)
    y = 348
    for line in wrap("Provide new entry VESTIBULE 101A inside the main entrance of WAITING 101: new partition P1 10'-0\" long "
                     "8'-0\" south of the exterior wall and a 8'-0\" return with a 3'-0\" cased opening. WAITING 101 is reduced "
                     "by 80 SF (480 SF to 400 SF). See revised sheet A1.1 (delta 3).", 460, 9):
        T(y, line, 9, 90); y += 12
    T(y + 20, "ATTACHMENTS: A1.1 FLOOR PLAN (ASI 001)", 9)
    T(700, "ISSUED BY: EXAMPLE ARCHITECTS (fictional)            ACCEPTED BY CONTRACTOR: ____________", 8)
    st = st_add2(); st["vestibule"] = True
    sheet_A11(d, st, ADD2_REVS + [("3", "ASI NO. 001", DATES["asi1"])], DATES["asi1"], "ASI NO. 001",
              clouds=[(-1.5, -2, 12, 10)], deltas=[(14, 4, "3")])
    d.save(out / "asi_01.pdf")


# ───────────────────────────── door and plumbing schedules (revisions plan 3.4) ─────────────────────────────
# A6.1 DOOR SCHEDULE + PLUMBING FIXTURE SCHEDULE, bid and Addendum 3. The door schedule is laid out the way the
# open-source Doors Suite reads it (frontend/src/lib/os/doorSuite.ts readDoorSchedule); the plumbing schedule is another
# trade's schedule (paid to read). Addendum 3: door 106 HDW SET HW-3 -> HW-5, door 103 WIDTH 3'-0" -> 3'-6", new door
# 112B (HW-2); plumbing P-2 DESCRIPTION changes. Separate files, so the clinic set's own sheets are unchanged.
DOOR_ROWS = [["101", "VESTIBULE", "WAITING", "6'-0\"", "7'-0\"", "A", "AL", "F1", "HW-1", "PAIR"],
             ["102", "WAITING", "RECEPTION", "3'-0\"", "7'-0\"", "B", "WD", "F2", "HW-2", ""],
             ["103", "CORRIDOR", "OFFICE", "3'-0\"", "7'-0\"", "B", "WD", "F2", "HW-2", ""],
             ["104", "CORRIDOR", "EXAM 1", "3'-0\"", "7'-0\"", "B", "WD", "F2", "HW-2", ""],
             ["105", "CORRIDOR", "EXAM 2", "3'-0\"", "7'-0\"", "B", "WD", "F2", "HW-2", ""],
             ["106", "CORRIDOR", "TOILET", "3'-0\"", "7'-0\"", "B", "WD", "F2", "HW-3", "PRIVACY"],
             ["112A", "CORRIDOR", "CONFERENCE", "3'-0\"", "7'-0\"", "B", "WD", "F2", "HW-2", ""]]
PLUMB_ROWS = [["P-1", "WATER CLOSET, FLOOR MOUNTED", "ADA, 1.28 GPF"], ["P-2", "LAVATORY, WALL HUNG", "ADA"],
              ["P-3", "SERVICE SINK", "FLOOR MOUNTED"]]


def sheet_A61(doc, doors_rows, plumb_rows, revs, date, issue):
    page = doc.new_page(width=W, height=H)
    # below the title block's REVISIONS table (y 232-380): its "NO." header must not read as the door-number column,
    # and no door row may share a baseline with a revision row (the reader groups text by line across the sheet)
    x, y = 200, 560
    page.insert_text(fitz.Point(x, y - 20), "DOOR SCHEDULE", fontsize=18)
    cols = ["DOOR NO.", "FROM", "TO", "WIDTH", "HEIGHT", "TYPE", "MATL", "FRAME TYPE", "HDW SET", "REMARKS"]
    widths = [90, 140, 140, 80, 80, 70, 70, 100, 90, 160]
    total, rh = sum(widths), 26
    page.draw_rect(fitz.Rect(x, y, x + total, y + rh * (len(doors_rows) + 1)), width=1.2)
    cx = x
    for c, w in zip(cols, widths):
        page.insert_text(fitz.Point(cx + 6, y + 17), c, fontsize=10)
        cx += w
        page.draw_line(fitz.Point(cx, y), fitz.Point(cx, y + rh * (len(doors_rows) + 1)), width=0.6)
    for i, r in enumerate(doors_rows):
        yy = y + rh * (i + 1)
        page.draw_line(fitz.Point(x, yy), fitz.Point(x + total, yy), width=0.6)
        cx = x
        for v, w in zip(r, widths):
            if v:
                page.insert_text(fitz.Point(cx + 6, yy + 17), v, fontsize=10)
            cx += w
    px, py = 200, 1000
    page.insert_text(fitz.Point(px, py - 20), "PLUMBING FIXTURE SCHEDULE", fontsize=18)
    pcols, pw = ["MARK", "DESCRIPTION", "REMARKS"], [90, 360, 260]
    page.draw_rect(fitz.Rect(px, py, px + sum(pw), py + rh * (len(plumb_rows) + 1)), width=1.2)
    cx = px
    for c, w in zip(pcols, pw):
        page.insert_text(fitz.Point(cx + 6, py + 17), c, fontsize=10)
        cx += w
    for i, r in enumerate(plumb_rows):
        yy = py + rh * (i + 1)
        page.draw_line(fitz.Point(px, yy), fitz.Point(px + sum(pw), yy), width=0.6)
        cx = px
        for v, w in zip(r, pw):
            page.insert_text(fitz.Point(cx + 6, yy + 17), v, fontsize=10)
            cx += w
    title_block(page, "A6.1", "DOOR SCHEDULE AND PLUMBING FIXTURES", revs, date, scale="NONE", issue=issue)
    return page


def write_door_schedules(out: Path):
    d = fitz.open()
    sheet_A61(d, DOOR_ROWS, PLUMB_ROWS, BID_REVS, DATES["bid"], "BID SET")
    d.save(out / "door_schedule_bid.pdf")
    rows = deepcopy(DOOR_ROWS)
    for r in rows:
        if r[0] == "106":
            r[8] = "HW-5"
        if r[0] == "103":
            r[3] = "3'-6\""
    rows.append(["112B", "CORRIDOR", "CONFERENCE", "3'-0\"", "7'-0\"", "B", "WD", "F2", "HW-2", "ADDED ADD 3"])
    plumb = deepcopy(PLUMB_ROWS)
    plumb[1][1] = "LAVATORY, COUNTERTOP"
    d = fitz.open()
    sheet_A61(d, rows, plumb, BID_REVS + [("3", "ADDENDUM NO. 3", "2026-12-07")], "2026-12-07", "ADDENDUM NO. 3")
    d.save(out / "door_schedule_add3.pdf")


# ───────────────────────────── rasters ─────────────────────────────
def raster_from(src_doc_page, dpi, rot_deg, scale, offset_pt, seed, out_path):
    from PIL import Image, ImageFilter
    import numpy as np
    pix = src_doc_page.get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72))   # PDFium through pdfdoc (the app's renderer)
    img = pix.image.convert("L")
    w0, h0 = img.size
    if scale != 1.0:
        img = img.resize((int(w0 * scale), int(h0 * scale)), Image.BICUBIC)
    img = img.rotate(rot_deg, resample=Image.BICUBIC, expand=False, fillcolor=255)
    canvas = Image.new("L", (w0, h0), 245)
    ox, oy = int(offset_pt[0] * dpi / 72), int(offset_pt[1] * dpi / 72)
    canvas.paste(img, (ox - (img.size[0] - w0) // 2, oy - (img.size[1] - h0) // 2))
    canvas = canvas.filter(ImageFilter.GaussianBlur(0.6))
    rng = np.random.default_rng(seed)
    a = np.asarray(canvas, dtype=np.int16)
    a = a + rng.normal(0, 14, a.shape).astype(np.int16)
    speck = rng.random(a.shape) < 0.0008
    a[speck] = 40
    a = np.clip(a, 0, 255).astype(np.uint8)
    canvas = Image.fromarray(a, "L")
    buf = io.BytesIO()
    canvas.save(buf, format="JPEG", quality=70)
    # the JPEG goes in as it is (DCT): reportlab passes a JPEG through, the fixture writer would store raw pixels (25 MB)
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas as rl_canvas
    buf.seek(0)
    c = rl_canvas.Canvas(str(out_path), pagesize=(W, H))
    c.drawImage(ImageReader(buf), 0, 0, W, H)
    c.showPage()
    c.save()
    return canvas.size


# ───────────────────────────── 60-sheet set ─────────────────────────────
DISC = [("A", 20, "ARCHITECTURAL"), ("S", 10, "STRUCTURAL"), ("M", 10, "MECHANICAL"), ("E", 10, "ELECTRICAL"), ("P", 10, "PLUMBING")]
KINDS = {"A": ["FLOOR PLAN", "REFLECTED CEILING PLAN", "ENLARGED PLAN", "EXTERIOR ELEVATIONS", "WALL SECTIONS"],
         "S": ["FOUNDATION PLAN", "FRAMING PLAN", "ROOF FRAMING PLAN", "DETAILS"],
         "M": ["HVAC PLAN", "DUCTWORK PLAN", "PIPING PLAN", "SCHEDULES"],
         "E": ["LIGHTING PLAN", "POWER PLAN", "SYSTEMS PLAN", "ONE-LINE DIAGRAM"],
         "P": ["PLUMBING PLAN", "WASTE AND VENT PLAN", "DOMESTIC WATER PLAN", "RISER DIAGRAMS"]}
LARGE_REV = ["A1.03", "A1.07", "A1.11", "A1.15", "A1.19", "S1.02", "S1.06", "M1.01", "M1.05", "M1.09",
             "E1.03", "E1.04", "E1.08", "P1.02", "P1.10"]


def large_sheet(d, num, title, seed, revs, date, issue, change=None):
    page = d.new_page(width=W, height=H)
    rng = random.Random(seed)
    pl = Plan(page, (300, 300))
    # a block of rooms: 6 x 4 grid of 20 ft bays with random merges
    for i in range(7):
        page.draw_line(pl.P(i * 25, 0), pl.P(i * 25, 80), width=1.6 if i in (0, 6) else 0.8)
    for j in range(5):
        page.draw_line(pl.P(0, j * 20), pl.P(150, j * 20), width=1.6 if j in (0, 4) else 0.8)
    items = []
    for k in range(10):
        x, y = rng.randrange(2, 140), rng.randrange(2, 72)
        items.append((x, y))
        page.draw_rect(pl.R(x, y, x + 4, y + 3), width=0.8)
    for i in range(6):
        for j in range(4):
            c = pl.P(i * 25 + 12.5, j * 20 + 10)
            page.insert_text(fitz.Point(c.x - 8, c.y), f"{num[0]}{100 + i * 4 + j}", fontsize=8)
    clouds = []
    if change:
        x, y, dx, dy = change
        page.draw_rect(pl.R(x + dx, y + dy, x + dx + 8, y + dy + 6), width=1.2)
        clouds.append(pl.R(x + dx - 2, y + dy - 2, x + dx + 10, y + dy + 8))
    else:
        x, y = 60, 30
        page.draw_rect(pl.R(x, y, x + 8, y + 6), width=1.2)
    for c in clouds:
        cloud(page, c)
        delta(page, fitz.Point(c.x1 + 16, c.y0), "1")
    drawing_title(page, (300, 1100), title)
    title_block(page, num, title, revs, date, issue=issue)


def write_large(out: Path):
    sheets = []
    for disc, n, long in DISC:
        for i in range(1, n + 1):
            num = f"{disc}1.{i:02d}"
            kind = KINDS[disc][(i - 1) % len(KINDS[disc])]
            level = (i - 1) // len(KINDS[disc]) + 1
            sheets.append((num, f"{kind} - LEVEL {level}" if "PLAN" in kind else f"{kind} {level}"))
    d = fitz.open()
    for k, (num, title) in enumerate(sheets):
        large_sheet(d, num, title, k, BID_REVS, DATES["bid"], "BID SET")
    d.save(out / "large_set_60.pdf")
    d = fitz.open()
    changes = {}
    for k, (num, title) in enumerate(sheets):
        if num in LARGE_REV:
            ch = (60, 30, 12 if k % 2 else 0, 0 if k % 2 else 10)  # a 8x6 ft box moves 12 ft east or 10 ft south
            changes[num] = {"title": title, "box_moved_ft": {"dx": ch[2], "dy": ch[3]}, "page_in_bid": k + 1}
            large_sheet(d, num, title, k, BID_REVS + [("1", "REVISION 1", DATES["add2"])], DATES["add2"], "REVISION 1", change=ch)
    d.save(out / "large_set_60_rev.pdf")
    return sheets, changes


# ───────────────────────────── ground truth ─────────────────────────────
def room_table(st):
    return {r[0]: {"name": r[1], "x0": r[2], "y0": r[3], "x1": r[4], "y1": r[5], "w_ft": r[4] - r[2], "d_ft": r[5] - r[3],
                   "area_sf": area(r, st), "perimeter_lf": 2 * ((r[4] - r[2]) + (r[5] - r[3]))} for r in rooms(st)}


def main(out: Path):
    out.mkdir(parents=True, exist_ok=True)
    write_bid(out); write_add1(out); write_add2(out); write_rev2(out); write_asi(out)
    write_add1(out, number="A2.01", name="renumbered.pdf", with_narrative=False)
    bid = fitz.open(out / "clinic_bid_set.pdf"); a2 = fitz.open(out / "addendum_02.pdf")
    raster_from(bid[1], 150, -0.15, 1.0, (0, 0), 1, out / "scanned_bid_A1.1.pdf")
    raster_from(a2[2], 200, 0.7, 1.015, (30, 18), 2, out / "scanned_rev_A1.1.pdf")
    large, large_changes = write_large(out)
    write_door_schedules(out)

    def fx(st):
        A, B = fixtures(st); return {"type_A": len(A), "type_B": len(B)}
    gt = {
        "units": "feet; areas to wall centre lines; world frame x 0..120 west->east, y 0..40 north->south",
        "page": {"width_pt": W, "height_pt": H, "pt_per_ft": FT, "scale": SCALE_TXT,
                 "A1.1_world_origin_pt": A1_ORIGIN, "A2.1_world_x60_origin_pt": A2_ORIGIN,
                 "to_page": "A1.1/E1.1/S1.1: page_pt = A1.1_world_origin_pt + 9*(x, y); A2.1: page_pt = (700,480) + 9*(x-60, y)"},
        "files": {
            "clinic_bid_set.pdf": {"pages": [s[0] for s in SHEETS], "titles": dict(SHEETS), "date": DATES["bid"]},
            "addendum_01.pdf": {"pages": ["(narrative, letter size)", "A2.1"],
                                "changes": ["A2.1: wall 104/105 moved 6'-0\" east (world x 80 -> 86)",
                                            "A2.1: dimension text 20'-0\"/20'-0\" -> 26'-0\"/14'-0\"",
                                            "A2.1: revision cloud + delta 1 + rev row 1"]},
            "addendum_02.pdf": {"pages": ["(narrative, letter size)", "A2.1", "A1.1", "E1.1", "A2.2 (NEW)"],
                                "changes": ["A2.1 (delta 2, keeps delta 1 triangle, cloud 1 removed): 109 split at x=105 -> 109 STORAGE 270 SF + new 111 IT 270 SF, door 111",
                                            "A1.1 (delta 2): 104/105 wall moved (catches up with Add 1), new door 112B, 109 split/111 IT + door 111",
                                            "E1.1 (delta 2): +4 type A in 111, +2 type B in corridor 110 (x=60, x=90)",
                                            "A2.2: new sheet, supersedes nothing"]},
            "revision_2_full_set.pdf": {"pages": ["A0.1", "A1.1", "A2.1", "A2.2", "A5.1", "E1.1", "S1.1"],
                                        "geometry": "Addendum 1 + Addendum 2 state PLUS these Rev 2 changes (clouded, delta 2)",
                                        "changes_vs_add2": ["A1.1 + A2.1: door 106 hinge on the other jamb (swing reversed)",
                                                            "A5.1: 104 FLOOR VCT-1 -> LVT-1; new row 111 IT (SC-1/RB-1/PT-1/ACT-1/9'-0\")",
                                                            "E1.1: one type A removed from 101 WAITING (world 22.5, 11)",
                                                            "S1.1: footing at grid C-3 F2 (4'-0\" sq) -> F3 (5'-0\" sq)",
                                                            "A0.1: index adds A2.2 and ADD 1 / REV 2 columns",
                                                            "A2.2: unchanged drawing, rev rows only"],
                                        "page_order_note": "A2.2 is page 4 (between A2.1 and A5.1)"},
            "scanned_bid_A1.1.pdf": {"source": "clinic_bid_set.pdf p.2 (A1.1 bid)", "dpi": 150, "rotation_deg": -0.15,
                                     "scale": 1.0, "offset_pt": [0, 0], "noise": "gaussian sigma 14 + specks, JPEG q70, blur 0.6px", "text_layer": False},
            "scanned_rev_A1.1.pdf": {"source": "addendum_02.pdf p.3 (A1.1 Add 2)", "dpi": 200, "rotation_deg": 0.7,
                                     "scale": 1.015, "offset_pt": [30, 18], "noise": "as above", "text_layer": False,
                                     "real_changes_vs_scanned_bid": ["104/105 wall moved 6 ft", "door 112B", "109 split / 111 IT + door 111", "clouds + deltas + rev row"]},
            "renumbered.pdf": {"pages": ["A2.01"], "note": "identical to addendum_01.pdf page 2 (A2.1 Add 1 geometry, delta 1) but numbered A2.01; same title ENLARGED PLAN - EXAM SUITE; no narrative"},
            "asi_01.pdf": {"pages": ["(ASI form, letter size)", "A1.1"], "base": "A1.1 as in addendum_02.pdf",
                           "changes": ["A1.1 (delta 3, rev row 3 'ASI NO. 001'): new VESTIBULE 101A 10'x8' (80 SF) in WAITING 101 (new walls (0,8)-(10,8) and (10,0)-(10,8) with 3' opening); 101 480 -> 400 SF",
                                       "clouds/deltas of Add 2 are NOT shown on the ASI sheet (only the delta 3 cloud)"]},
            "door_schedule_bid.pdf": {"pages": ["A6.1 DOOR SCHEDULE AND PLUMBING FIXTURES"], "date": DATES["bid"]},
            "door_schedule_add3.pdf": {"pages": ["A6.1"], "date": "2026-12-07",
                                       "changes": ["door 106 HDW SET HW-3 -> HW-5", "door 103 WIDTH 3'-0\" -> 3'-6\"",
                                                   "door 112B added (HW-2)", "plumbing P-2 DESCRIPTION LAVATORY, WALL HUNG -> LAVATORY, COUNTERTOP"]},
            "large_set_60.pdf": {"pages": [s[0] for s in large], "count": len(large)},
            "large_set_60_rev.pdf": {"pages": [k for k in [s[0] for s in large] if k in LARGE_REV], "count": len(large_changes),
                                     "changes": large_changes,
                                     "note": "each re-issued sheet: the 8x6 ft box at world (60,30) moved; cloud + delta 1 + rev row 1; nothing else"},
        },
        "rooms": {"bid": room_table(st_bid()), "add1": room_table(st_add1()), "add2": room_table(st_add2()),
                  "rev2": room_table(st_rev2()), "asi1": room_table({**st_add2(), "vestibule": True})},
        "fixtures_E1.1": {"bid": fx(st_bid()), "add2": fx(st_add2()), "rev2": fx(st_rev2())},
        "footings_S1.1": {"bid": {"F2": 15, "F3": 0}, "rev2": {"F2": 14, "F3": 1}},
        "doors_A1.1": {"bid": len(doors(st_bid())), "add2": len(doors(st_add2())), "rev2_note": "same count as add2; door 106 hinge flipped"},
        "key_quantities": {
            "room_104_area_sf": {"bid": 320, "add1": 416}, "room_105_area_sf": {"bid": 320, "add1": 224},
            "room_104_perimeter_lf": {"bid": 72, "add1": 84}, "room_105_perimeter_lf": {"bid": 72, "add1": 60},
            "room_109_area_sf": {"bid": 540, "add2": 270}, "room_111_area_sf": {"add2": 270},
            "room_101_area_sf": {"bid": 480, "asi1": 400},
            "wall_104_105_length_lf": 16, "wall_move_ft": 6,
            "building_gross_sf": 4800},
    }
    (out / "ground_truth.json").write_text(json.dumps(gt, indent=1))
    print("wrote", ", ".join(sorted(p.name for p in out.iterdir())), "to", out)


if __name__ == "__main__":
    import tempfile
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="otp-revision-fixtures-")))
