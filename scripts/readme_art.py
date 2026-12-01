"""Draw the README's animated scenes (docs/img/readme/*.svg).

GitHub shows an SVG through <img>, so each file carries its own CSS animation and
draws every letter as a path (no web fonts load there). Run:

    python scripts/readme_art.py      # needs fontTools and the Inter / JetBrains Mono fonts
"""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "img" / "readme"
FONTS = {
    "sans": os.environ.get("ART_SANS", "/usr/share/fonts/opentype/inter/Inter-Medium.otf"),
    "semi": os.environ.get("ART_SEMI", "/usr/share/fonts/opentype/inter/Inter-SemiBold.otf"),
    "bold": os.environ.get("ART_BOLD", "/usr/share/fonts/opentype/inter/InterDisplay-Bold.otf"),
    "mono": os.environ.get("ART_MONO", "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Regular.ttf"),
    "monob": os.environ.get("ART_MONOB", "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Medium.ttf"),
}
_fonts: dict = {}

BG, PANEL, LINE, INK, MUTED, DIM, TEAL = "#0e1a2e", "#13233d", "#24395a", "#eef4fb", "#8fa3bb", "#5b6f8a", "#62d4dc"
W_, H_ = 1280, 600
DUR = 14.0


def font(kind):
    if kind not in _fonts:
        f = TTFont(FONTS[kind])
        _fonts[kind] = (f, f.getGlyphSet(), f.getBestCmap(), f["head"].unitsPerEm, f["hmtx"])
    return _fonts[kind]


def text_w(s, size, kind="sans", track=0.0):
    f, gs, cmap, upm, hmtx = font(kind)
    return sum(hmtx[cmap.get(ord(c), ".notdef")][0] for c in s) * size / upm + track * max(len(s) - 1, 0)


def T(s, x, y, size, kind="sans", fill=INK, anchor="start", cls="", op=None, track=0.0):
    """Text as one path."""
    f, gs, cmap, upm, hmtx = font(kind)
    w = text_w(s, size, kind, track)
    x0 = x - (w / 2 if anchor == "middle" else w if anchor == "end" else 0)
    k = size / upm
    pen = SVGPathPen(gs, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
    cx = x0
    for c in s:
        g = cmap.get(ord(c), ".notdef")
        gs[g].draw(TransformPen(pen, (k, 0, 0, -k, cx, y)))
        cx += hmtx[g][0] * k + track
    d = pen.getCommands()
    a = f' class="{cls}"' if cls else ""
    o = f' opacity="{op}"' if op is not None else ""
    return f'<path{a}{o} fill="{fill}" d="{d}"/>' if d else ""


class Anim:
    """Keyframes on one loop of DUR seconds; everything fades out together at the end."""

    def __init__(self):
        self.css, self.n = [], 0
        self.out0, self.out1 = 93.0, 98.5

    def p(self, t):
        return round(100 * t / DUR, 2)

    def _name(self):
        self.n += 1
        return f"a{self.n}"

    def fade(self, t, dur=0.35, pop=False, until=None):
        n = self._name()
        a, b = self.p(t), self.p(t + dur)
        end = self.p(until) if until else self.out0
        tr = "transform:scale(.7)" if pop else "transform:translateY(6px)"
        ease = "cubic-bezier(.3,1.6,.5,1)" if pop else "ease-out"
        tail = (f"{end}%{{opacity:1;transform:none}}{min(end + .6, 100)}%,100%{{opacity:0;transform:none}}" if until
                else f"{self.out0}%{{opacity:1;transform:none}}{self.out1}%,100%{{opacity:0;transform:none}}")
        self.css.append(f".{n}{{animation:{n} {DUR}s {ease} infinite;transform-box:fill-box;transform-origin:center}}"
                        f"@keyframes {n}{{0%,{a}%{{opacity:0;{tr}}}{b}%{{opacity:1;transform:none}}{tail}}}")
        return n

    def window(self, t0, t1):
        """Visible only between t0 and t1 (hard cut): counters, swapped labels."""
        n = self._name()
        a, b = self.p(t0), self.p(t1)
        self.css.append(f".{n}{{animation:{n} {DUR}s steps(1) infinite}}"
                        f"@keyframes {n}{{0%{{opacity:0}}{a}%{{opacity:1}}{b}%,100%{{opacity:0}}}}")
        return n + " tmp"

    def draw(self, t, dur, length):
        n = self._name()
        L = math.ceil(length) + 2
        a, b = self.p(t), self.p(t + dur)
        self.css.append(f".{n}{{stroke-dasharray:{L};animation:{n} {DUR}s cubic-bezier(.45,0,.3,1) infinite}}"
                        f"@keyframes {n}{{0%,{a}%{{stroke-dashoffset:{L};opacity:1}}{b}%,{self.out0}%{{stroke-dashoffset:0;opacity:1}}"
                        f"{self.out1}%,100%{{stroke-dashoffset:0;opacity:0}}}}")
        return n

    def glow(self, t, dur=0.9):
        """A row lights up, then settles."""
        n = self._name()
        a, b, c = self.p(t), self.p(t + 0.25), self.p(t + dur)
        self.css.append(f".{n}{{animation:{n} {DUR}s ease-out infinite}}"
                        f"@keyframes {n}{{0%,{a}%{{opacity:0}}{b}%{{opacity:1}}{c}%,100%{{opacity:0}}}}")
        return n

    def sweep(self, t, dur, dy):
        n = self._name()
        a, b = self.p(t), self.p(t + dur)
        self.css.append(f".{n}{{animation:{n} {DUR}s linear infinite}}"
                        f"@keyframes {n}{{0%,{a}%{{transform:translateY(0);opacity:0}}{a + .3}%{{opacity:1}}"
                        f"{b - .3}%{{opacity:1}}{b}%,100%{{transform:translateY({dy}px);opacity:0}}}}")
        return n

    def style(self):
        return ("<style>" + "".join(self.css) +
                ".caret{animation:caret 1.1s steps(1) infinite}@keyframes caret{50%{opacity:0}}"
                "@media (prefers-reduced-motion: reduce){*{animation:none!important}.tmp,.sweep{display:none}}</style>")


def frame(title, desc, body, A, h=H_):
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W_} {h}" width="{W_}" height="{h}" role="img" aria-labelledby="t d">
<title id="t">{title}</title><desc id="d">{desc}</desc>
<defs>
<pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse"><path d="M32,0H0V32" fill="none" stroke="{TEAL}" stroke-opacity=".06"/></pattern>
<linearGradient id="scan" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="{TEAL}" stop-opacity="0"/><stop offset=".85" stop-color="{TEAL}" stop-opacity=".18"/><stop offset="1" stop-color="{TEAL}" stop-opacity=".9"/></linearGradient>
<radialGradient id="glow" cx=".25" cy=".35" r=".6"><stop offset="0" stop-color="{TEAL}" stop-opacity=".10"/><stop offset="1" stop-color="{TEAL}" stop-opacity="0"/></radialGradient>
<clipPath id="frame"><rect width="{W_}" height="{h}" rx="22"/></clipPath>
<filter id="soft" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="3"/></filter>
</defs>
{A.style()}
<g clip-path="url(#frame)">
<rect width="{W_}" height="{h}" fill="{BG}"/><rect width="{W_}" height="{h}" fill="url(#grid)"/><rect width="{W_}" height="{h}" fill="url(#glow)"/>
{body}
</g>
<rect x=".5" y=".5" width="{W_ - 1}" height="{h - 1}" rx="22" fill="none" stroke="{TEAL}" stroke-opacity=".18"/>
</svg>
"""


def plen(pts):
    return sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))


def poly(pts, stroke, w, cls="", extra=""):
    d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    c = f' class="{cls}"' if cls else ""
    return f'<path{c} d="{d}" fill="none" stroke="{stroke}" stroke-width="{w}" stroke-linecap="square" stroke-linejoin="miter" {extra}/>'


def chip(x, y, label, color, kind="monob", size=12):
    w = text_w(label, size, kind) + 18
    return (f'<rect x="{x}" y="{y - 14}" width="{w:.1f}" height="21" rx="10.5" fill="{color}" fill-opacity=".14" stroke="{color}" stroke-opacity=".7"/>'
            + T(label, x + w / 2, y + 1.5, size, kind, color, "middle")), w


# ---------------------------------------------------------------- the plan
# One small building, shared by the walls and doors scenes. Plan units are pixels.
PX, PY = 64, 96          # plan box origin
PW, PH = 640, 440
EXT = [(110, 140), (650, 140), (650, 500), (110, 500), (110, 140)]
WALLS = [  # (type, points)
    ("C8B", EXT),
    ("S6A", [(300, 140), (300, 290)]),
    ("S6A", [(470, 140), (470, 290)]),
    ("S6B", [(110, 290), (250, 290)]),
    ("S6B", [(300, 290), (420, 290)]),
    ("S6B", [(520, 290), (650, 290)]),
    ("S8A", [(110, 350), (180, 350)]),
    ("S8A", [(230, 350), (400, 350)]),
    ("S8A", [(450, 350), (650, 350)]),
    ("S8B", [(260, 350), (260, 500)]),
    ("S8B", [(480, 350), (480, 500)]),
]
TYPES = {  # colour, label, legend text, LF
    "C8B": ("#f59e0b", "C8B", "exterior · 8\" CMU", 172.5),
    "S6A": ("#a78bfa", "S6A", "6\" stud · 1 layer", 120.0),
    "S6B": ("#38bdf8", "S6B", "6\" stud · sound", 128.0),
    "S8A": ("#84cc16", "S8A", "8\" stud · rated", 152.0),
    "S8B": ("#f43f5e", "S8B", "8\" stud · shaft", 93.5),
}
ROOMS = [("OFFICE", "101", 205, 215), ("CONF", "102", 385, 215), ("IDF", "103", 560, 215),
         ("CORRIDOR", "110", 380, 325), ("STORAGE", "104", 185, 430), ("OPEN OFFICE", "105", 370, 430),
         ("BREAK", "106", 565, 430)]
# doors: hinge point, leaf direction, swing end, label, hardware set colour
DOORS = [
    ((250, 290), (0, -1), "101", "HW-1"), ((420, 290), (0, -1), "102", "HW-1"), ((520, 290), (0, -1), "103", "HW-3"),
    ((180, 350), (0, 1), "104", "HW-2"), ((400, 350), (0, 1), "105", "HW-2"), ((650 - 0, 420), (-1, 0), "100", "HW-4"),
]
HW = {"HW-1": "#38bdf8", "HW-2": "#a78bfa", "HW-3": "#f59e0b", "HW-4": "#84cc16"}


def plan_base(show_rooms=True):
    g = [f'<rect x="{PX}" y="{PY}" width="{PW}" height="{PH}" rx="14" fill="#0b1626" stroke="{LINE}"/>']
    # grid bubbles + dims, like a real sheet
    for i, x in enumerate((110, 300, 470, 650)):
        g.append(f'<line x1="{x}" y1="118" x2="{x}" y2="128" stroke="{DIM}"/><circle cx="{x}" cy="110" r="9" fill="none" stroke="{DIM}"/>')
        g.append(T(str(i + 1), x, 114, 10, "mono", MUTED, "middle"))
    g.append(T("50'-0\"", 380, 124, 10, "mono", DIM, "middle"))
    for t, pts in WALLS:
        g.append(poly(pts, "#33507a", 7))
    if show_rooms:
        for name, num, x, y in ROOMS:
            g.append(T(name, x, y, 11, "mono", MUTED, "middle", track=0.6))
            w = text_w(num, 10, "mono") + 12
            g.append(f'<rect x="{x - w / 2:.1f}" y="{y + 8}" width="{w:.1f}" height="16" rx="3" fill="none" stroke="{DIM}"/>')
            g.append(T(num, x, y + 20, 10, "mono", MUTED, "middle"))
    return g


def door_geom(h, d, r=40):
    hx, hy = h
    dx, dy = d
    # leaf along the wall direction rotated: wall runs horizontally for vertical swing dirs
    if dx == 0:
        leaf_end = (hx, hy + dy * r)
        swing_end = (hx + r if hx < 380 else hx - r, hy)
        sweep = 1 if (dy < 0) == (hx < 380) else 0
    else:
        leaf_end = (hx + dx * r, hy)
        swing_end = (hx, hy - r)
        sweep = 1
    return leaf_end, swing_end, sweep


# ---------------------------------------------------------------- scene: walls
def walls():
    A = Anim()
    b = []
    b.append(T("find_walls  ·  A101 FLOOR PLAN  ·  1/8\" = 1'-0\"", PX + 4, 72, 13, "mono", MUTED, track=0.4))
    b += plan_base()
    # the scan
    s = A.sweep(0.4, 1.6, PH - 40)
    b.append(f'<g class="{s} sweep"><rect x="{PX + 2}" y="{PY - 30}" width="{PW - 4}" height="44" fill="url(#scan)"/></g>')
    # walls trace in by type
    t = 2.2
    order = ["C8B", "S6A", "S6B", "S8A", "S8B"]
    starts = {}
    for typ in order:
        col = TYPES[typ][0]
        starts[typ] = t
        for _, pts in [w for w in WALLS if w[0] == typ]:
            L = plen(pts)
            dur = 1.1 if typ == "C8B" else 0.55
            b.append(f'<path class="{A.draw(t, dur, L)}" d="M{" L".join(f"{x},{y}" for x, y in pts)}" fill="none" stroke="{col}" stroke-width="7" stroke-linecap="square" filter="url(#soft)" opacity=".55"/>')
            b.append(poly(pts, col, 5, A.draw(t, dur, L)))
        t += 1.05 if typ == "C8B" else 0.8
    t_faces = t + 1.6
    # faces: each wall's two faces, offset ±6
    fc = A.fade(t_faces, 0.5)
    fl = []
    for typ, pts in WALLS:
        col = TYPES[typ][0]
        for off in (-5.5, 5.5):
            if pts[0][0] == pts[-1][0] and len(pts) == 2:   # vertical
                q = [(x + off, y) for x, y in pts]
            elif len(pts) == 2:
                q = [(x, y + off) for x, y in pts]
            else:
                x0, y0, x1, y1 = 110 - off, 140 - off, 650 + off, 500 + off
                q = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
            fl.append(poly(q, col, 1.6))
    b.append(f'<g class="{fc}"><rect x="{PX + 4}" y="{PY + 4}" width="{PW - 8}" height="{PH - 8}" rx="12" fill="{BG}" fill-opacity=".88"/>{"".join(fl)}</g>')

    # ---- the panel
    X, Y, PWD = 744, 64, 476
    b.append(f'<rect x="{X}" y="{Y}" width="{PWD}" height="472" rx="16" fill="{PANEL}" stroke="{LINE}"/>')
    b.append(T("Walls on A101", X + 24, Y + 40, 22, "semi", INK))
    b.append(T("wall detector + plan indexer", X + PWD - 24, Y + 38, 11, "mono", TEAL, "end", track=0.3))
    # stat tiles
    tiles = [("27", "found on this sheet", TEAL), ("16", "typed from the legend", "#84cc16"), ("1", "needs your answer", "#f59e0b")]
    tw = (PWD - 48 - 16) / 3
    for i, (n, lab, col) in enumerate(tiles):
        tx = X + 24 + i * (tw + 8)
        cls = A.fade(2.4 + i * 0.25, 0.4, pop=True)
        b.append(f'<g class="{cls}"><rect x="{tx:.1f}" y="{Y + 62}" width="{tw:.1f}" height="74" rx="10" fill="#0e1c31" stroke="{col}" stroke-opacity=".45"/>'
                 + T(n, tx + 14, Y + 98, 28, "bold", col) + T(lab, tx + 14, Y + 122, 11, "sans", MUTED) + "</g>")
    # legend rows, lit in sync
    ry = Y + 176
    b.append(T("WALL TYPES · FROM THE LEGEND ON A601", X + 24, ry - 14, 10.5, "mono", DIM, track=0.8))
    total = 0.0
    totals = []
    for i, typ in enumerate(order):
        col, lab, desc, lf = TYPES[typ]
        y = ry + i * 40
        g = A.glow(starts[typ], 1.2)
        on = A.fade(starts[typ] + 0.15, 0.35)
        b.append(f'<rect x="{X + 16}" y="{y}" width="{PWD - 32}" height="34" rx="8" fill="#0e1c31"/>')
        b.append(f'<rect class="{g}" x="{X + 16}" y="{y}" width="{PWD - 32}" height="34" rx="8" fill="{col}" fill-opacity=".16" stroke="{col}" stroke-opacity=".6"/>')
        b.append(f'<line x1="{X + 30}" y1="{y + 17}" x2="{X + 62}" y2="{y + 17}" stroke="{col}" stroke-width="5"/>')
        b.append(T(lab, X + 74, y + 22, 13, "monob", INK))
        b.append(T(desc, X + 118, y + 22, 12, "sans", MUTED))
        b.append(f'<g class="{on}">' + T(f"{lf:,.1f} LF", X + PWD - 30, y + 22, 13, "monob", col, "end") + "</g>")
        total += lf
        totals.append((starts[typ], total))
    # total counter + mode switch
    cy = ry + 5 * 40 + 22
    b.append(f'<line x1="{X + 24}" y1="{cy - 12}" x2="{X + PWD - 24}" y2="{cy - 12}" stroke="{LINE}"/>')
    b.append(T("On this sheet", X + 24, cy + 16, 13, "sans", MUTED))
    prev = 0.0
    for i, (ts, tot) in enumerate(totals):
        end = totals[i + 1][0] if i + 1 < len(totals) else t_faces
        b.append(f'<g class="{A.window(ts, end)}">' + T(f"{tot:,.0f} LF", X + PWD - 24, cy + 18, 20, "bold", INK, "end") + "</g>")
    b.append(f'<g class="{A.fade(t_faces, 0.3)}">' + T("1,372 LF of faces  ·  13,720 SF at 10 ft", X + PWD - 24, cy + 18, 16, "bold", TEAL, "end") + "</g>")
    # the switch
    sy = cy + 40
    b.append(f'<rect x="{X + 24}" y="{sy}" width="220" height="34" rx="9" fill="#0e1c31" stroke="{LINE}"/>')
    knob = A._name()
    A.css.append(f".{knob}{{animation:{knob} {DUR}s cubic-bezier(.5,0,.2,1) infinite}}@keyframes {knob}{{0%,{A.p(t_faces)}%{{transform:translateX(0)}}{A.p(t_faces + .35)}%,100%{{transform:translateX(108px)}}}}")
    b.append(f'<rect class="{knob}" x="{X + 28}" y="{sy + 4}" width="104" height="26" rx="7" fill="{TEAL}" fill-opacity=".22" stroke="{TEAL}" stroke-opacity=".7"/>')
    b.append(T("Centreline", X + 80, sy + 22, 12, "semi", INK, "middle") + T("Faces", X + 188, sy + 22, 12, "semi", INK, "middle"))
    btn = A.fade(t_faces + 0.9, 0.4, pop=True)
    b.append(f'<g class="{btn}"><rect x="{X + 256}" y="{sy}" width="{PWD - 280}" height="34" rx="9" fill="#1f7f86"/>'
             + T("Add to estimate", X + 256 + (PWD - 280) / 2, sy + 22, 13, "semi", "#ffffff", "middle") + "</g>")
    b.append(T("Every wall typed from the set's own legend. Centreline or both faces, wall area from the height.", 64, 572, 14, "sans", MUTED))
    return frame("Wall detector", "Every wall on a floor plan traced and coloured by its wall type from the legend, with running lengths, then switched from centreline to both faces.", "\n".join(b), A)


# ---------------------------------------------------------------- scene: doors
def doors():
    A = Anim()
    b = [T("find_doors  ·  A101 FLOOR PLAN  ·  matched to the door schedule on A611", PX + 4, 72, 13, "mono", MUTED, track=0.4)]
    b += plan_base()
    for _, pts in WALLS:
        b.append(poly(pts, "#456791", 5))
    s = A.sweep(0.3, 1.5, PH - 40)
    b.append(f'<g class="{s} sweep"><rect x="{PX + 2}" y="{PY - 30}" width="{PW - 4}" height="44" fill="url(#scan)"/></g>')
    t0 = 2.0
    sched = []
    for i, (h, d, num, hw) in enumerate(DOORS):
        col = HW[hw]
        t = t0 + i * 0.75
        leaf, swing, sw = door_geom(h, d)
        r = 40
        # opening cut out of the wall
        if d[0] == 0:
            gap = [(h[0], h[1]), (swing[0], swing[1])]
        else:
            gap = [(h[0], h[1]), (h[0], h[1] - r)]
        b.append(poly(gap, "#0b1626", 8))
        arc = f"M{leaf[0]},{leaf[1]} A{r},{r} 0 0 {sw} {swing[0]},{swing[1]}"
        L = math.pi * r / 2
        b.append(f'<path class="{A.fade(t, .3)}" d="M{h[0]},{h[1]} L{leaf[0]},{leaf[1]} A{r},{r} 0 0 {sw} {swing[0]},{swing[1]} Z" fill="{col}" fill-opacity=".16"/>')
        b.append(f'<path class="{A.draw(t, .5, L)}" d="{arc}" fill="none" stroke="{col}" stroke-width="1.6" stroke-dasharray="4 3"/>')
        b.append(f'<line class="{A.fade(t, .25)}" x1="{h[0]}" y1="{h[1]}" x2="{leaf[0]}" y2="{leaf[1]}" stroke="{col}" stroke-width="4" stroke-linecap="round"/>')
        # tag
        mx, my = (leaf[0] + swing[0]) / 2, (leaf[1] + swing[1]) / 2
        tx, ty = mx + (mx - h[0]) * 0.6, my + (my - h[1]) * 0.6
        tg = A.fade(t + .2, .35, pop=True)
        b.append(f'<g class="{tg}"><rect x="{tx - 16:.1f}" y="{ty - 10:.1f}" width="32" height="20" rx="10" fill="{BG}" stroke="{col}"/>'
                 + T(num, tx, ty + 4.5, 11, "monob", col, "middle") + "</g>")
        sched.append((num, hw, t))
    # ---- schedule + card
    X, Y, PWD = 744, 64, 476
    b.append(f'<rect x="{X}" y="{Y}" width="{PWD}" height="472" rx="16" fill="{PANEL}" stroke="{LINE}"/>')
    b.append(T("Doors on A101", X + 24, Y + 40, 22, "semi", INK))
    b.append(T("6 openings · 6 matched", X + PWD - 24, Y + 38, 12, "mono", TEAL, "end"))
    cols = [("MARK", 24), ("SIZE", 82), ("TYPE", 186), ("FRAME", 250), ("HDW", 320)]
    hy = Y + 76
    for c, dx in cols:
        b.append(T(c, X + dx, hy, 10.5, "mono", DIM, track=0.8))
    rows = {"100": ("3'-0\" x 7'-0\"", "A", "HM"), "101": ("3'-0\" x 7'-0\"", "B", "HM"), "102": ("3'-0\" x 7'-0\"", "B", "HM"),
            "103": ("3'-6\" x 7'-0\"", "C", "HM"), "104": ("3'-0\" x 7'-0\"", "B", "WD"), "105": ("6'-0\" x 7'-0\"", "D", "HM")}
    for i, num in enumerate(sorted(rows)):
        y = hy + 14 + i * 34
        hw = next(s[1] for s in sched if s[0] == num)
        t = next(s[2] for s in sched if s[0] == num)
        col = HW[hw]
        b.append(f'<rect x="{X + 16}" y="{y}" width="{PWD - 32}" height="30" rx="7" fill="#0e1c31"/>')
        b.append(f'<rect class="{A.glow(t + .2, 1.3)}" x="{X + 16}" y="{y}" width="{PWD - 32}" height="30" rx="7" fill="{col}" fill-opacity=".18" stroke="{col}" stroke-opacity=".7"/>')
        size, typ, fr = rows[num]
        b.append(T(num, X + 24, y + 20, 13, "monob", INK) + T(size, X + 82, y + 20, 12, "mono", MUTED)
                 + T(typ, X + 186, y + 20, 12, "mono", MUTED) + T(fr, X + 250, y + 20, 12, "mono", MUTED))
        c, _ = chip(X + 318, y + 15, hw, col, size=11)
        b.append(c)
        b.append(f'<g class="{A.fade(t + .3, .3, pop=True)}"><circle cx="{X + PWD - 36}" cy="{y + 15}" r="9" fill="#84cc16" fill-opacity=".2"/>'
                 f'<path d="M{X + PWD - 40},{y + 15} l3,3.5 l6,-7" fill="none" stroke="#84cc16" stroke-width="2" stroke-linecap="round"/></g>')
    # door card
    tc = t0 + 6 * 0.75 + 0.8
    cy = hy + 14 + 6 * 34 + 10
    card = A.fade(tc, .45)
    g = [f'<rect x="{X + 16}" y="{cy}" width="{PWD - 32}" height="150" rx="12" fill="#0e1c31" stroke="{HW["HW-1"]}" stroke-opacity=".6"/>']
    # door elevation
    ex, ey = X + 36, cy + 18
    g.append(f'<rect x="{ex}" y="{ey}" width="70" height="116" fill="none" stroke="{MUTED}" stroke-width="2"/>'
             f'<rect x="{ex + 6}" y="{ey + 6}" width="58" height="110" fill="{HW["HW-1"]}" fill-opacity=".12" stroke="{HW["HW-1"]}"/>'
             f'<rect x="{ex + 20}" y="{ey + 20}" width="12" height="44" fill="none" stroke="{HW["HW-1"]}"/>'
             f'<line x1="{ex + 54}" y1="{ey + 62}" x2="{ex + 60}" y2="{ey + 62}" stroke="{INK}" stroke-width="3" stroke-linecap="round"/>')
    g.append(T("Door 101  ·  OFFICE 101", X + 126, cy + 34, 15, "semi", INK))
    g.append(T("3'-0\" x 7'-0\" · type B · HM frame · 20 min", X + 126, cy + 56, 12, "mono", MUTED))
    hwl = ["3 hinges", "office lockset", "closer", "wall stop", "silencers"]
    for i, h in enumerate(hwl):
        c = A.fade(tc + .4 + i * .18, .3)
        g.append(f'<g class="{c}">' + T("·  " + h, X + 126 + (i % 3) * 104, cy + 84 + (i // 3) * 22, 12, "sans", INK) + "</g>")
    c2, _ = chip(X + 126, cy + 128, "HW-1 · from the spec, 08 71 00", HW["HW-1"], size=11)
    g.append(c2)
    b.append(f'<g class="{card}">' + "".join(g) + "</g>")
    b.append(T("Every swing on the plan in its hardware set's colour, matched row by row to the door schedule.", 64, 572, 14, "sans", MUTED))
    return frame("Door detector", "Doors found on a floor plan: each swing drawn in its hardware set's colour and matched to its door schedule row, then one door's card with its elevation and hardware.", "\n".join(b), A)


# ---------------------------------------------------------------- scene: windows
def windows():
    A = Anim()
    b = [T("find_windows  ·  A201 EXTERIOR ELEVATIONS  ·  matched to the window schedule", 68, 72, 13, "mono", MUTED, track=0.4)]
    # a building elevation
    ex, ey, ew, eh = 64, 96, 640, 440
    b.append(f'<rect x="{ex}" y="{ey}" width="{ew}" height="{eh}" rx="14" fill="#0b1626" stroke="{LINE}"/>')
    gx0, gx1, gy = 100, 668, 470
    b.append(f'<line x1="{ex + 10}" y1="{gy}" x2="{ex + ew - 10}" y2="{gy}" stroke="{MUTED}" stroke-width="2"/>')
    b.append(f'<path d="M{gx0},{gy} V190 H{gx1} V{gy}" fill="none" stroke="#456791" stroke-width="3"/>')
    b.append(f'<path d="M{gx0 - 14},190 H{gx1 + 14} M{gx0 - 14},178 H{gx1 + 14}" stroke="#456791" stroke-width="2"/>')
    for yy in range(206, gy, 16):
        b.append(f'<line x1="{gx0}" y1="{yy}" x2="{gx1}" y2="{yy}" stroke="#1c2f4d" stroke-width="1"/>')
    b.append(T("T.O. PARAPET  +18'-0\"", gx1 + 4, 170, 10, "mono", DIM, "end") + T("LEVEL 1  0'-0\"", gx1 - 4, gy - 8, 10, "mono", DIM, "end"))
    marks = {"W1": "#38bdf8", "W2": "#a78bfa", "W3": "#f59e0b", "W4": "#84cc16"}
    wins = [("W1", 130, 260, 70, 110), ("W1", 220, 260, 70, 110), ("W2", 330, 230, 110, 140), ("W3", 470, 280, 60, 90),
            ("W1", 560, 260, 70, 110), ("W4", 330, 400, 110, 70)]
    s = A.sweep(0.3, 1.5, eh - 40)
    b.append(f'<g class="{s} sweep"><rect x="{ex + 2}" y="{ey - 30}" width="{ew - 4}" height="44" fill="url(#scan)"/></g>')
    t0 = 2.0
    times = {}
    for i, (m, x, y, w, h) in enumerate(wins):
        col = marks[m]
        b.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#10213a" stroke="{MUTED}" stroke-width="1.6"/>'
                 f'<line x1="{x + w / 2}" y1="{y}" x2="{x + w / 2}" y2="{y + h}" stroke="{MUTED}"/>'
                 f'<line x1="{x}" y1="{y + h * .4}" x2="{x + w}" y2="{y + h * .4}" stroke="{MUTED}"/>')
        t = t0 + i * 0.55
        times.setdefault(m, t)
        b.append(f'<rect class="{A.fade(t, .4, pop=True)}" x="{x - 6}" y="{y - 6}" width="{w + 12}" height="{h + 12}" rx="4" fill="{col}" fill-opacity=".12" stroke="{col}" stroke-width="2.5"/>')
        tg = A.fade(t + .3, .3, pop=True)
        b.append(f'<g class="{tg}"><rect x="{x + w / 2 - 17}" y="{y - 30}" width="34" height="20" rx="10" fill="{BG}" stroke="{col}"/>'
                 + T(m, x + w / 2, y - 15.5, 11, "monob", col, "middle") + "</g>")
    # ---- schedule
    X, Y, PWD = 744, 64, 476
    b.append(f'<rect x="{X}" y="{Y}" width="{PWD}" height="472" rx="16" fill="{PANEL}" stroke="{LINE}"/>')
    b.append(T("Windows on A201", X + 24, Y + 40, 22, "semi", INK))
    b.append(T("6 windows · 4 marks", X + PWD - 24, Y + 38, 12, "mono", TEAL, "end"))
    rows = [("W1", "3'-0\" x 4'-6\"", "fixed / awning", "3", "98%"), ("W2", "4'-6\" x 6'-0\"", "storefront", "1", "96%"),
            ("W3", "2'-6\" x 3'-8\"", "single hung", "1", "91%"), ("W4", "4'-6\" x 2'-10\"", "fixed", "1", "88%")]
    for i, (m, size, op, n, conf) in enumerate(rows):
        y = Y + 70 + i * 74
        col = marks[m]
        t = times[m]
        b.append(f'<rect x="{X + 16}" y="{y}" width="{PWD - 32}" height="64" rx="10" fill="#0e1c31"/>')
        b.append(f'<rect class="{A.glow(t + .3, 1.4)}" x="{X + 16}" y="{y}" width="{PWD - 32}" height="64" rx="10" fill="{col}" fill-opacity=".16" stroke="{col}" stroke-opacity=".7"/>')
        # little elevation of the unit
        b.append(f'<rect x="{X + 30}" y="{y + 10}" width="44" height="44" rx="3" fill="none" stroke="{col}" stroke-width="1.6"/>'
                 f'<line x1="{X + 30}" y1="{y + 28}" x2="{X + 74}" y2="{y + 28}" stroke="{col}"/>'
                 f'<path d="M{X + 34},{y + 50} L{X + 52},{y + 32} L{X + 70},{y + 50}" fill="none" stroke="{col}" stroke-opacity=".7" stroke-dasharray="3 2"/>')
        b.append(T(m, X + 90, y + 27, 15, "monob", col) + T(size, X + 130, y + 27, 13, "mono", INK))
        b.append(T(op, X + 90, y + 48, 12, "sans", MUTED))
        on = A.fade(t + .4, .35, pop=True)
        c, cw = chip(X + PWD - 140, y + 27, f"{conf} · high", "#84cc16", size=11)
        b.append(f'<g class="{on}">' + c + T(f"× {n}", X + PWD - 34, y + 49, 13, "monob", INK, "end") + "</g>")
    tb = t0 + 6 * .55 + 1.2
    b.append(f'<g class="{A.fade(tb, .4, pop=True)}"><rect x="{X + 16}" y="{Y + 380}" width="{PWD - 32}" height="44" rx="10" fill="#1f7f86"/>'
             + T("Add 6 windows to estimate", X + PWD / 2, Y + 408, 14, "semi", "#ffffff", "middle") + "</g>")
    b.append(T("Each window boxed in its mark's colour and matched to its schedule row: size, operation, count.", 64, 572, 14, "sans", MUTED))
    return frame("Window detector", "Windows on an exterior elevation boxed in their mark's colour and matched to the window schedule with size, operation, count and confidence.", "\n".join(b), A)


# ---------------------------------------------------------------- scene: your agent
def agent():
    A = Anim()
    h = 520
    b = []
    X, Y, WD, HT = 64, 48, 1152, 424
    b.append(f'<rect x="{X}" y="{Y}" width="{WD}" height="{HT}" rx="14" fill="#0a1424" stroke="{LINE}"/>')
    b.append(f'<path d="M{X},{Y + 36} H{X + WD}" stroke="{LINE}"/>')
    for i, c in enumerate(("#f43f5e", "#f59e0b", "#84cc16")):
        b.append(f'<circle cx="{X + 22 + i * 18}" cy="{Y + 18}" r="5.5" fill="{c}" fill-opacity=".8"/>')
    b.append(T("your agent  ·  opentakeoff-mcp", X + WD / 2, Y + 23, 12, "mono", MUTED, "middle"))
    lx, ly, lh = X + 28, Y + 74, 30
    # typed command
    cmd = "npx -y opentakeoff-mcp"
    b.append(T("$", lx, ly, 16, "monob", TEAL))
    cw = text_w("a", 16, "mono")
    for i, ch in enumerate(cmd):
        if ch != " ":
            b.append(f'<g class="{A.fade(0.4 + i * 0.06, 0.01)}">' + T(ch, lx + 22 + i * cw, ly, 16, "mono", INK) + "</g>")
    b.append(f'<g class="{A.fade(1.9, .3)}">' + T("✓ OpenTakeoff connected  ·  188 tools  ·  every change waits for your review", lx, ly + lh, 13, "mono", "#84cc16") + "</g>")
    # the ask
    q = "Take off the walls on A101 and price the drywall on both faces."
    qy = ly + lh * 2 + 18
    b.append(f'<g class="{A.fade(2.8, .4)}"><rect x="{lx - 8}" y="{qy - 22}" width="{text_w(q, 15, "sans") + 40:.0f}" height="34" rx="10" fill="{TEAL}" fill-opacity=".12" stroke="{TEAL}" stroke-opacity=".4"/>'
             + T("›", lx + 2, qy, 16, "monob", TEAL) + T(q, lx + 20, qy, 15, "sans", INK) + "</g>")
    steps = [
        ("find_walls", "sheet A101", "27 walls · 666 LF centreline", "#62d4dc"),
        ("read_legend", "A601 wall types", "16 typed · 1 waits for you", "#a78bfa"),
        ("measure", "faces · height 10'-0\"", "1,372 LF · 13,720 SF", "#38bdf8"),
        ("price", "company assemblies", "gyp. bd. 5/8\" type X · 2 layers", "#f59e0b"),
    ]
    sy = qy + 44
    for i, (tool, arg, res, col) in enumerate(steps):
        t = 3.8 + i * 1.15
        y = sy + i * lh
        sp = A.window(t, t + .7)
        b.append(f'<g class="{sp}">' + T("◌", lx, y, 15, "mono", col) + "</g>")
        b.append(f'<g class="{A.fade(t + .7, .2)}">' + T("●", lx, y, 15, "mono", col) + "</g>")
        b.append(f'<g class="{A.fade(t, .25)}">' + T(tool, lx + 22, y, 15, "monob", INK) + T(arg, lx + 22 + text_w(tool, 15, "monob") + 14, y, 14, "mono", MUTED) + "</g>")
        b.append(f'<g class="{A.fade(t + .7, .3)}">' + T("→  " + res, lx + 520, y, 14, "mono", col) + "</g>")
    ty = sy + 4 * lh + 20
    done = A.fade(3.8 + 4 * 1.15 + .4, .4, pop=True)
    b.append(f'<g class="{done}"><rect x="{lx - 8}" y="{ty - 22}" width="740" height="36" rx="10" fill="#84cc16" fill-opacity=".1" stroke="#84cc16" stroke-opacity=".5"/>'
             + T("✓  Drywall: $18,416.40  ·  waiting for your review in OpenTakeoff", lx + 6, ty + 1, 15, "semi", "#c7f08a") + "</g>")
    b.append(f'<rect class="caret" x="{lx + 760}" y="{ty - 14}" width="9" height="18" fill="{TEAL}"/>')
    b.append(T("Claude, ChatGPT, Cursor or any MCP client gets the same takeoff engine. Nothing is kept until you say so.", 64, h - 22, 14, "sans", MUTED))
    return frame("Your AI agent", "A terminal starts the OpenTakeoff MCP server; an agent asks for a wall and drywall takeoff, calls the takeoff tools one by one, and leaves the result waiting for review.", "\n".join(b), A, h)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("walls", walls), ("doors", doors), ("windows", windows), ("agent", agent)):
        p = OUT / f"{name}.svg"
        p.write_text(fn())
        print(p.relative_to(ROOT), f"{p.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    sys.exit(main())
