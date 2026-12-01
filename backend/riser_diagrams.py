"""Riser diagrams: the vertical pipe a plumbing riser diagram draws, per system and size.

A riser diagram draws each floor as a long level line ('FIRST FLOOR', '2ND FL', 'ROOF') and the stacks and risers
as vertical lines crossing them, sized by tags whose leaders end in a tick on the line. It is schematic: the storeys
are drawn at whatever height fits (NIST's medium office P501: the water diagram's first storey 287 pt, the sanitary
diagram's 216 pt, both 'at 1/4"'). So a riser is measured in storeys - the share of each storey between two level
lines it runs - and turned into feet by the building's floor-to-floor heights when the set gives them, else by the
diagram's stated scale (an assumption, said so), else not at all.

A riser here is a vertical pipe that crosses at least one level line; it is counted between the lowest and highest
level lines (the drop below the first floor to the building drain and a vent's stub through the roof are left out).
A fixture's drop or vent that stays within one storey is no riser: the diagram does not say how tall it is.

The system comes from the diagram's title and the line drawn: on a water diagram a solid line is cold water, a
dashed one hot water, a dash-dot one hot water return; on a sanitary diagram solid is waste and dashed is vent. That
is the common legend convention, not read from the set's own legend.
"""
from __future__ import annotations

import re
from collections import defaultdict

import linear_networks as ln

TITLE = re.compile(r"\b(?P<sys>(?:DOMESTIC\s+)?(?:HOT\s+|COLD\s+)?WATER|SANITARY|SOIL|WASTE|VENT|STORM|ROOF\s+DRAIN|"
                   r"GAS)\b[\w&,\s]*?\bRISERS?\b(?:\s+DIAGRAMS?)?", re.I)
LEVEL = re.compile(r"\b(?:(?P<ord>FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|1ST|2ND|3RD|4TH|5TH|6TH|GROUND)\s+"
                   r"(?:FLOOR|FLR|FL|LEVEL)\b\.?|(?:LEVEL|LVL)\s*0?(?P<num>\d{1,2})\b|(?P<base>BASEMENT)\b|"
                   r"(?P<roof>ROOF)\b)", re.I)
SCALE = re.compile(r"(?P<n>\d+(?:/\d+)?)\s*(?:\"|”|'')\s*=\s*1\s*['’]\s*-?\s*0\s*(?:\"|”)?", re.I)
NTS = re.compile(r"\bN\.?\s*T\.?\s*S\.?\b|NOT\s+TO\s+SCALE", re.I)
ORDINAL = {"FIRST": 1, "1ST": 1, "GROUND": 1, "SECOND": 2, "2ND": 2, "THIRD": 3, "3RD": 3, "FOURTH": 4, "4TH": 4,
           "FIFTH": 5, "5TH": 5, "SIXTH": 6, "6TH": 6}

LEVEL_MIN_PT = 300.0     # a level line runs across the diagram
LABEL_REACH_PT = 140.0   # a level's name sits this close past or before an end of its line
LABEL_ABOVE_PT = 26.0    # ...on the line, just above it or just below it
LABEL_PAST_PT = 10.0     # ...within the line's own span (a title block's rules sit beside a diagram's level labels)
STRAIGHT_PT = 0.4        # a stroke this close to vertical is part of a vertical line
SAME_X_PT = 0.6          # strokes this close across are one vertical line
JOIN_GAP_PT = 9.5        # ...joined across a dash's gap or a fitting (NIST's sanitary dashes leave 9.0 pt)
CROSS_PT = 2.0           # a line passes a level line when it runs this far past it on both sides
TICK_X_PT = 5.0          # a size tag's leader ends in a tick this close to its line
LEGEND_ROW_PT = 26.0     # a legend's rows are this far apart at most
SAMPLE_MIN_PT = 60.0     # a legend's line sample is this long at least
SAMPLE_GAP_PT = 40.0     # ...and ends this close to its label

LEADER_END_PT = 4.0      # a line ending this close under or over a word leads from it
TICK_MIN_PT, TICK_MAX_PT = 3.0, 16.0   # a size tick's length
TICK_BOX_PT = 9.0        # a filled tick fits a box this big
TICK_REACH_PT = 2.5      # a leader reaches a tick when its end is this close to the tick's centre
TICK_ROW_PT = 3.0        # ticks of one tag sit level with each other to within this
TICK_GROUP_PT = 12.0     # ...and this close side by side
TICK_ON_PT = 1.5         # a tick sits on the riser whose line passes this close to its centre
LEADER_STEPS = 4         # a size leader is a few strokes at most
TAG_BESIDE_PT = 30.0     # a size tag with no leader sits this close beside its line
LADDER_END_PT = 60.0     # one diagram's level lines start and end together
TITLE_LEFT_PT = 300.0    # a diagram's title, the first below its lowest level line, starts at most this far left of it
                         # (NIST P601: one title under the school's four wings, P501: under the apartment's two)
TOUCH_PT = 1.0           # strokes this close end to end are one drawn stroke
SOLID_MIN_PT = 40.0      # a drawn stroke this long is solid line, unless the line repeats dashes nearly as long
DOT_PT = 2.5             # a stroke this short is a dot


def _level_key(m) -> str:
    if m.group("ord"):
        return f"L{ORDINAL[m.group('ord').upper()]}"
    if m.group("num"):
        return f"L{int(m.group('num'))}"
    return "L0" if m.group("base") else "ROOF"


def _box(ph):
    return (min(w[0] for w in ph), min(w[1] for w in ph), max(w[2] for w in ph), max(w[3] for w in ph))


def _label_texts(words) -> list[str]:
    """each word, and each two words read together: side by side on a baseline ('2ND FL') or one over the other
    ('FIRST' over 'FLOOR', NIST P501), whatever else sits nearby"""
    out = [w[4] for w in words]
    for a in words:
        h = max(a[3] - a[1], 1.0)
        for b in words:
            if b is a:
                continue
            beside = abs(a[1] - b[1]) < 0.5 * h and 0 <= b[0] - a[2] <= 1.2 * h
            under = -0.3 * h <= b[1] - a[3] <= 0.6 * h and min(a[2], b[2]) > max(a[0], b[0])
            if beside or under:
                out.append(a[4] + " " + b[4])
    return out


def _level_lines(page: dict) -> list[dict]:
    """long horizontal lines with a level's name at one end: [{key, y, x0, x1}]"""
    words = page["words"]
    out = []
    for x0, y0, x1, y1, _pen in page["segs"]:
        if abs(y1 - y0) > STRAIGHT_PT or abs(x1 - x0) < LEVEL_MIN_PT:
            continue
        a, b, y = min(x0, x1), max(x0, x1), (y0 + y1) / 2
        keys = set()
        for lo, hi in ((a - LABEL_REACH_PT, a + LABEL_REACH_PT), (b - LABEL_REACH_PT, b + LABEL_REACH_PT)):
            near = [w for w in words if max(lo, a - LABEL_PAST_PT) <= w[0] and w[2] <= min(hi, b + LABEL_PAST_PT)
                    and y - LABEL_ABOVE_PT <= w[1] and w[3] <= y + LABEL_ABOVE_PT]
            found = set()
            for t in _label_texts(near):
                found |= {_level_key(m) for m in LEVEL.finditer(t)}
            if len(found) == 1:
                keys |= found
        if len(keys) == 1:
            out.append({"key": keys.pop(), "y": y, "x0": a, "x1": b})
    # one line per level and place: a line stroked twice is one
    seen, uniq = set(), []
    for lv in sorted(out, key=lambda lv: (lv["y"], lv["x0"])):
        k = (lv["key"], round(lv["y"]), round(lv["x0"] / 20))
        if k not in seen:
            seen.add(k)
            uniq.append(lv)
    return uniq


def _ladders(levels: list[dict]) -> list[list[dict]]:
    """level lines grouped into one diagram's floors: lines starting and ending together, each level once (NIST P501
    draws its water, sanitary and gas diagrams side by side and one over another, their level lines overlapping)"""
    groups = []
    for lv in sorted(levels, key=lambda lv: lv["y"]):
        for g in groups:
            if abs(g[0]["x0"] - lv["x0"]) <= LADDER_END_PT and abs(g[0]["x1"] - lv["x1"]) <= LADDER_END_PT and \
                    lv["key"] not in {o["key"] for o in g}:
                g.append(lv)
                break
        else:
            groups.append([lv])
    return [sorted(g, key=lambda lv: lv["y"]) for g in groups if len(g) >= 2]


def _title(phrases, ladder):
    """(title text, system word, scale ft per pt or None, 'NTS' / scale text) of the diagram below this ladder"""
    x0, x1 = min(lv["x0"] for lv in ladder), max(lv["x1"] for lv in ladder)
    bottom = max(lv["y"] for lv in ladder)
    best = None
    for ph in phrases:
        text = " ".join(w[4] for w in ph)
        m = TITLE.search(text)
        if not m or "RISER" not in text.upper():
            continue
        bx = _box(ph)
        if x0 - TITLE_LEFT_PT <= bx[0] <= x1 and bottom < bx[1] and (best is None or bx[1] < best[0][1]):
            best = (bx, text, m.group("sys").upper())
    if best is None:
        return None
    bx, text, sysw = best
    scale_ft, scale_txt = None, None
    for ph in phrases:
        b = _box(ph)
        if bx[1] < b[1] <= bx[3] + 30 and abs(b[0] - bx[0]) <= 80:
            t = " ".join(w[4] for w in ph)
            if NTS.search(t):
                scale_txt = "NTS"
            m = SCALE.search(t.replace("''", '"'))
            if m and scale_txt != "NTS":
                n = m.group("n")
                inch = float(n.split("/")[0]) / float(n.split("/")[1]) if "/" in n else float(n)
                scale_ft, scale_txt = 1.0 / (inch * 72.0), t.strip()
    return text, sysw, scale_ft, scale_txt


def _vertical_lines(page: dict, x0: float, x1: float, top: float, bottom: float) -> list[dict]:
    """vertical strokes in the box joined into lines across dash gaps: [{x, t, b, pieces}]"""
    sym = page.get("symbol_segs") or set()      # a fixture's or valve's outline (NIST P503's P-3 across the floor line)
    vs = sorted(((round((a + c) / 2, 2), min(b, d), max(b, d)) for k, (a, b, c, d, _pen) in enumerate(page["segs"])
                 if k not in sym and abs(a - c) <= STRAIGHT_PT and x0 <= a <= x1 and max(b, d) >= top
                 and min(b, d) <= bottom and abs(d - b) > 0.2), key=lambda v: (v[0], v[1]))
    lines = []
    open_by_x = []
    for x, t, b in vs:
        for ln_ in open_by_x:
            if abs(ln_["x"] - x) <= SAME_X_PT and t <= ln_["b"] + JOIN_GAP_PT:
                ln_["b"] = max(ln_["b"], b)
                ln_["pieces"].append((t, b))
                break
        else:
            ln_ = {"x": x, "t": t, "b": b, "pieces": [(t, b)]}
            lines.append(ln_)
            open_by_x.append(ln_)
        open_by_x = [o for o in open_by_x if abs(o["x"] - x) <= 2 * SAME_X_PT]
    return lines


def _stretches(pieces) -> list[tuple]:
    """a line cut where its drawing changes: [(top, bottom, pattern)]. Strokes that touch run solid; a run of strokes
    with gaps between them is one broken stretch, its pattern its signature (see _signature)."""
    pieces = sorted(pieces)
    chains = []
    for t, b in pieces:
        if chains and t <= chains[-1][1] + TOUCH_PT:
            chains[-1][1] = max(chains[-1][1], b)
            chains[-1][2].append((t, b))
        else:
            chains.append([t, b, [(t, b)]])
    solid_pt = _solid_threshold([c[1] - c[0] for c in chains])
    out, broken = [], []

    def flush():
        if broken:
            out.append((broken[0][0], broken[-1][1], _signature([(c[0], c[1]) for c in broken])))
            broken.clear()
    for c in chains:
        if c[1] - c[0] >= solid_pt:
            # a dash drawn end to end with the solid line it meets is the broken line's last dash (NIST P601: each
            # fixture's dashed vent runs down into its solid waste at the tee)
            first = c[2][0]
            dash = [c_[1] - c_[0] for c_ in broken[-3:]] if len(broken) >= 2 else []
            if dash and len(c[2]) > 1 and abs((first[1] - first[0]) - sum(dash) / len(dash)) <= 0.25 * max(dash):
                broken.append([first[0], first[1], [first]])
                c = [first[1], c[1], c[2][1:]]
            flush()
            out.append((c[0], c[1], "solid"))
        else:
            broken.append(c)
    flush()
    merged = []
    for t, b, sig in out:                     # a stretch of one pattern broken by a fitting is one stretch
        if merged and merged[-1][2] == sig and t - merged[-1][1] <= JOIN_GAP_PT:
            merged[-1] = (merged[-1][0], b, sig)
        elif merged and t - merged[-1][1] <= JOIN_GAP_PT:
            merged[-1] = (merged[-1][0], t, merged[-1][2])  # one line changing its drawing: no gap between them
            merged.append((t, b, sig))
        else:
            merged.append((t, b, sig))
    return merged


def _solid_threshold(lens) -> float:
    """how long a drawn stroke must be to be solid line here: SOLID_MIN_PT, or half again the longest dash this line
    repeats (NIST's water lines repeat a 54 pt dash; its waste is solid 62 pt below a fixture's dashed vent)"""
    longest = 0.0
    for L in lens:
        if L > DOT_PT and sum(1 for o in lens if abs(o - L) <= 0.15 * L) >= 3:
            longest = max(longest, L)
    return max(SOLID_MIN_PT, 1.5 * longest)


def _signature(pieces) -> str:
    """a broken line's pattern: 'dashed' (dashes of one length) or 'long+N' (long dashes, N short ones between)"""
    lens = [b - t for t, b in pieces]
    if len(lens) < 2:
        return "dashed"
    lo, hi = min(lens), max(lens)
    if hi <= 2.0 * lo:
        return "dashed"
    counts, n, seen_long = [], 0, False
    for L in lens:
        if L >= 2.5 * lo and L >= 0.5 * hi:
            if seen_long:
                counts.append(n)
            n, seen_long = 0, True
        else:
            n += 1
    n = max(set(counts), key=counts.count) if counts else 0
    return f"long+{n}" if n else "dashed"


LEGEND_WORDS = [("HWR", re.compile(r"HOT\s+WATER\s+(?:RE-?C\w*|RETURN)|\bHWR\b|\bHWC\b", re.I)),
                ("HW", re.compile(r"HOT\s+WATER", re.I)), ("CW", re.compile(r"COLD\s+WATER", re.I)),
                ("TW", re.compile(r"TEMPERED\s+WATER", re.I)), ("V", re.compile(r"\bVENT\b", re.I)),
                ("SAN", re.compile(r"SANITARY|\bWASTE\b|\bSOIL\b", re.I)), ("G", re.compile(r"\bGAS\b", re.I)),
                ("ST", re.compile(r"STORM|ROOF\s+DRAIN", re.I))]


LEGEND_NOT_LINE = re.compile(r"METER|VALVE|PREVENTER|ARREST|CLEANOUT|HYDRANT|BIBB|GAU?GE|SLEEVE|COCK|STRAINER|PUMP|"
                             r"THERMOMETER|BREAKER|UNION|ANCHOR|GUIDE|\bUP\b|\bDOWN\b|\bDROP|CAP", re.I)


def legend_linetypes(page: dict) -> dict:
    """{pattern: system} from a plumbing legend's line samples: a row naming a system ('HOT WATER PIPING') with a
    broken horizontal line just left of it (NIST P001: cold water long-short, hot water long-short-short, its
    recirculation long-short-short-short, vent even dashes). A legend that draws each system twice - lettered
    ('--CW--'), then on the next row single-line - names the single-line row by the lettered one above it (NIST P001's
    recirculation row reads 'HOT WATER ... PIPING (SINGLE LINE)', its middle word not in the text layer)."""
    rows = []
    for ph in ln._phrases(ln._merged_words(page["words"])):
        text = " ".join(w[4] for w in ph)
        if len(text) > 60 or LEGEND_NOT_LINE.search(text):
            continue
        bx = _box(ph)
        cy = (bx[1] + bx[3]) / 2
        segs = sorted((min(a, c), max(a, c)) for a, b, c, d, _pen in page["segs"]
                      if abs(b - d) <= STRAIGHT_PT and abs((b + d) / 2 - cy) <= 3.0 and bx[0] - 260 <= min(a, c)
                      and max(a, c) <= bx[0] - 2)
        if not segs:
            continue
        lo, hi = segs[0][0], max(b for _, b in segs)
        if hi - lo < SAMPLE_MIN_PT or bx[0] - hi > SAMPLE_GAP_PT:
            continue                              # no sample line drawn right beside the label (an abbreviation list)
        lettered = any(w[0] > lo and w[2] < hi and abs((w[1] + w[3]) / 2 - cy) <= 3.0 and re.fullmatch(r"[A-Z]{1,4}", w[4])
                       for w in page["words"])
        sysk = next((k for k, rx in LEGEND_WORDS if rx.search(text)), None)
        rows.append({"x": bx[0], "y": cy, "sys": sysk, "lettered": lettered, "segs": segs})
    rows.sort(key=lambda r: (round(r["x"]), r["y"]))
    out = {}
    for k, r in enumerate(rows):
        if r["lettered"] or len(r["segs"]) < 3:
            continue
        sysk = r["sys"]
        prev = rows[k - 1] if k else None
        if prev and abs(prev["x"] - r["x"]) <= 3.0 and 0 < r["y"] - prev["y"] <= LEGEND_ROW_PT and prev["lettered"] \
                and prev["sys"] and (sysk is None or {sysk, prev["sys"]} <= _DIAGRAM_SYSTEMS["water"]):
            sysk = prev["sys"]                    # ...a water system named more fully on the row above
        if sysk is None:
            continue
        sig = _signature(r["segs"])
        if sig in out and out[sig] != sysk:
            out[sig] = None                       # two systems drawn alike: the pattern names neither
        else:
            out.setdefault(sig, sysk)
    return {k: v for k, v in out.items() if v}


_DIAGRAM_SYSTEMS = {"water": {"CW", "HW", "HWR", "TW"}, "sanitary": {"SAN", "V"}, "vent": {"V"}, "gas": {"G"},
                    "storm": {"ST"}}


def _kind(word: str) -> str:
    w = word.upper()
    return ("gas" if "GAS" in w else "storm" if "STORM" in w or "ROOF" in w else "water" if "WATER" in w else
            "vent" if w == "VENT" else "sanitary")


def _system(word: str, pattern: str, linetypes: dict | None) -> str:
    """the system a line on a diagram titled ``word`` is: the set's legend pattern first, then the title, then the
    common convention (solid cold water / waste, dashed hot water / vent), said so by a '?'"""
    if linetypes and linetypes.get(pattern) in _DIAGRAM_SYSTEMS.get(_kind(word), set()):
        return linetypes[pattern]
    if "GAS" in word:
        return "G"
    if "STORM" in word or "ROOF" in word:
        return "ST"
    if "WATER" in word:
        if "HOT" in word:
            return "HW"
        if "COLD" in word:
            return "CW"
        return "CW" if pattern == "solid" else f"water? ({pattern})"
    if "VENT" in word:
        return "V"
    return "SAN" if pattern == "solid" else "V"


def _size_tags(page: dict, x0: float, x1: float, top: float, bottom: float):
    """[(box, size key)] of the pipe sizes inside the diagram's box"""
    out = []
    for ph in ln._phrases(ln._merged_words(page["words"])):
        bx = _box(ph)
        if not (x0 - 40 <= bx[0] <= x1 + 40 and top - 60 <= bx[1] <= bottom + 60):
            continue
        sizes = [s for s in (ln._parse_size(t) for t in ln._join_fractions([w[4] for w in ph])) if s]
        if len(sizes) == 1 and sizes[0]["kind"] == "pipe":
            out.append((bx, ln.size_key(sizes[0])))
    return out


def _storeys(t: float, b: float, ladder) -> dict:
    """{storey (lower level key): share of it} the stretch t..b (page y, down) covers between the level lines"""
    out = {}
    for hi, lo in zip(ladder, ladder[1:]):            # hi above (smaller y), lo below
        ov = min(b, lo["y"]) - max(t, hi["y"])
        if ov > 0:
            out[lo["key"]] = ov / (lo["y"] - hi["y"])
    return out


def _leader(page: dict, r: dict, phrases) -> bool:
    """a vertical line that is a note's leader (NIST P501: '3" DOMESTIC WATER 4 FT. BELOW GRADE' led by a tail and
    a drop across the first floor line to the service), not pipe: it starts at the text, or a leader traced from the
    text ends where it does. A broken line is pipe whatever it ends at (NIST P503: a 4" stack's dashed vent up to its
    '4"VTR' tag)."""
    if len(r["pieces"]) >= 3:
        return False
    for x0, y0, x1, y1, _t in page["words"]:
        if x0 - LEADER_END_PT <= r["x"] <= x1 + LEADER_END_PT and \
                (abs(r["t"] - y1) <= LEADER_END_PT or abs(r["b"] - y0) <= LEADER_END_PT):
            return True
    for ph in phrases:
        toks = ln._join_fractions([w[4] for w in ph])
        if len(toks) <= 2 and any(ln._parse_size(t) for t in toks):
            continue                              # a size tag's leader ends on the pipe it sizes
        bx = _box(ph)
        if abs((bx[0] + bx[2]) / 2 - r["x"]) > 200 or not (r["t"] - 200 <= bx[1] <= r["b"] + 200):
            continue
        tip = ln._leader_tip(page, bx, set())
        if tip and abs(tip[0] - r["x"]) <= LEADER_END_PT and \
                min(abs(tip[1] - r["t"]), abs(tip[1] - r["b"])) <= LEADER_END_PT:
            return True
    return False


def page_ticks(pdf_path, page_no: int) -> list[tuple]:
    """the centres of the small slanted marks a pipe's size leader ends on, in the page frame read_page uses: small
    filled marks (NIST's CAD export fills each tick, a 5 pt box) and short slanted strokes. ``page_no`` is 0-based."""
    import pdfdoc
    doc = pdfdoc.open_pdf(str(pdf_path))
    try:
        page = doc[page_no]
        rm = page.rotation_matrix if page.rotation else None
        out = []
        for dr in page.get_drawings():
            filled = dr.get("fill") is not None
            for it in dr["items"]:
                if it[0] == "l":
                    pts, slanted = [it[1], it[2]], True
                elif it[0] == "re" and filled:
                    pts, slanted = [it[1].tl, it[1].br], False
                elif it[0] == "qu" and filled:
                    pts, slanted = list(it[1]), False
                else:
                    continue
                pts = [(pdfdoc.Point(q) * rm) if rm else q for q in pts]
                xs, ys = [q.x for q in pts], [q.y for q in pts]
                w, h = max(xs) - min(xs), max(ys) - min(ys)
                if slanted and not (w >= 1.0 and h >= 1.0):
                    continue                      # a square stroke is pipe or leader, not a tick
                size = (w * w + h * h) ** 0.5
                if TICK_MIN_PT <= size <= TICK_MAX_PT and (slanted or max(w, h) <= TICK_BOX_PT):
                    out.append(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2))
        return out
    finally:
        doc.close()


def _trace_to_tick(page: dict, bx, ticks) -> tuple | None:
    """the tick a size tag's leader ends on: its strokes followed from the text, a few at most, stopping at the first
    tick reached (NIST P501's '2"' at the 4" stack: its leader turns down to a tick on the branch vent, which runs on
    into the stack - followed past the tick it would end on the stack)"""
    import numpy as np
    if not ticks:
        return None
    if "_segs_np" not in page:
        page["_segs_np"] = np.array([q[:4] for q in page["segs"]], dtype=float).reshape(-1, 4)
    a = page["_segs_np"]
    tk = np.array([t[:2] for t in ticks], dtype=float)

    def off(x, y):
        return np.hypot(np.maximum(np.maximum(bx[0] - x, 0), x - bx[2]), np.maximum(np.maximum(bx[1] - y, 0), y - bx[3]))

    def tick_at(x, y):
        d = np.hypot(tk[:, 0] - x, tk[:, 1] - y)
        k = int(np.argmin(d))
        return ticks[k] if d[k] <= TICK_REACH_PT else None
    o0, o1 = off(a[:, 0], a[:, 1]), off(a[:, 2], a[:, 3])
    L = np.hypot(a[:, 2] - a[:, 0], a[:, 3] - a[:, 1])
    starts = np.flatnonzero((L >= 1.0) & (((o0 <= 6.0) & (o1 > o0 + 1.0)) | ((o1 <= 6.0) & (o0 > o1 + 1.0))))
    for k in starts:
        k = int(k)
        tip = (a[k, 2], a[k, 3]) if o0[k] < o1[k] else (a[k, 0], a[k, 1])
        seen = {k}
        for _ in range(LEADER_STEPS):
            t = tick_at(*tip)
            if t is not None:
                return t
            d0 = np.hypot(a[:, 0] - tip[0], a[:, 1] - tip[1])
            d1 = np.hypot(a[:, 2] - tip[0], a[:, 3] - tip[1])
            nxt = [int(j) for j in np.flatnonzero((d0 <= 1.0) | (d1 <= 1.0)) if int(j) not in seen]
            if len(nxt) != 1:
                break
            j = nxt[0]
            seen.add(j)
            tip = (a[j, 2], a[j, 3]) if d0[j] <= 1.0 else (a[j, 0], a[j, 1])
        else:
            t = tick_at(*tip)
            if t is not None:
                return t
    return None


def _tagged(page: dict, bx, risers: list, lines: list, ticks=None) -> list:
    """[(riser index, y)] a size tag names. Its leader ends in a tick drawn across a line: the riser through
    that tick (NIST P501: '1-1/4"' set right of the 2" riser, its leader running past it to the tick on the 1-1/4"
    one); a tick on no riser is a branch's tag. Without the ticks, the riser where the leader ends; a tag with no
    leader names the riser right beside it."""
    tick = _trace_to_tick(page, bx, ticks)
    if tick is not None:
        # a tick drawn once per pipe of a pair, side by side ('//', NIST P501's apartment CW and HW risers): the tag
        # sizes every riser through the group
        group = [t for t in ticks if abs(t[1] - tick[1]) <= TICK_ROW_PT and abs(t[0] - tick[0]) <= TICK_GROUP_PT]
        hits = {}
        for t in group:
            for k, r in enumerate(risers):
                if abs(r["x"] - t[0]) <= TICK_ON_PT and r["t"] - 1 <= t[1] <= r["b"] + 1:
                    hits[k] = t[1]
        if tick not in group or not hits or not any(abs(risers[k]["x"] - tick[0]) <= TICK_ON_PT for k in hits):
            return []
        return list(hits.items())
    tip = ln._leader_tip(page, bx, set())
    if tip is not None:
        cand = [(abs(r["x"] - tip[0]), k) for k, r in enumerate(risers)
                if abs(r["x"] - tip[0]) <= TICK_X_PT and r["t"] - 4 <= tip[1] <= r["b"] + 4]
        return [(min(cand)[1], tip[1])] if cand else []
    cy = (bx[1] + bx[3]) / 2
    cand = [(min(abs(r["x"] - bx[0]), abs(r["x"] - bx[2])), k) for k, r in enumerate(risers)
            if r["t"] <= cy <= r["b"] and min(abs(r["x"] - bx[0]), abs(r["x"] - bx[2])) <= TAG_BESIDE_PT]
    return [(min(cand)[1], cy)] if cand else []


def _size_at(marks, bounds, y) -> str:
    """the size of the stretch around y: the tags between the size changes either side of it, else the nearest tag"""
    if not marks:
        return "unsized"
    lo = max([b for b in bounds if b <= y], default=float("-inf"))
    hi = min([b for b in bounds if b > y], default=float("inf"))
    within = [m for m in marks if lo <= m[0] < hi]
    return (within or [min(marks, key=lambda m: abs(m[0] - y))])[0][1]


def read(page: dict, floor_to_floor: dict | None = None, linetypes: dict | None = None,
         ticks: list | None = None) -> list[dict]:
    """Every riser diagram on the page: its title, system, levels and risers, each riser cut where its size tags
    change, with storeys and (when heights are known) feet per piece, and totals by system and size.
    ``floor_to_floor``: {storey key (the level at its bottom, 'L1'): height ft}, from the set's levels.
    ``linetypes``: {line pattern: system} from the set's legend (legend_linetypes). ``ticks``: page_ticks."""
    phrases = ln._phrases(ln._merged_words(page["words"]))
    out = []
    for ladder in _ladders(_level_lines(page)):
        head = _title(phrases, ladder)
        if head is None:
            continue
        title, sysw, scale_ft, scale_txt = head
        x0, x1 = min(lv["x0"] for lv in ladder), max(lv["x1"] for lv in ladder)
        top, bottom = ladder[0]["y"], ladder[-1]["y"]
        lines = _vertical_lines(page, x0, x1, top - 80, bottom + 120)
        risers = [r for r in lines if any(r["t"] < lv["y"] - CROSS_PT and r["b"] > lv["y"] + CROSS_PT
                                          for lv in ladder) and not _leader(page, r, phrases)]
        tags = _size_tags(page, x0, x1, top, bottom)
        by_riser = defaultdict(list)
        for bx, size in tags:
            for k, y in _tagged(page, bx, risers, lines, ticks):
                by_riser[k].append((y, size))
        got = []
        for k, r in enumerate(risers):
            marks = sorted(by_riser.get(k, []))
            stretches = _stretches(r["pieces"])
            edges = [e for st0, st1, _p in stretches for e in (st0, st1)]
            bounds = set()
            for (ya, sa), (yb, sb) in zip(marks, marks[1:]):
                if sa != sb:
                    # a size changes between two tags that differ: where the line's drawing changes between them
                    # (NIST P501: a 1-1/2" vent dashed down to the floor, its 3" waste solid below), else halfway
                    inside = [e for e in edges if ya < e < yb]
                    mid = (ya + yb) / 2
                    bounds.add(min(inside, key=lambda e: abs(e - mid)) if inside else mid)
            pieces = []
            for st0, st1, pattern in stretches:
                t, b = max(st0, top), min(st1, bottom)
                if b <= t:
                    continue
                system = _system(sysw, pattern, linetypes)
                cuts = [t] + sorted(c for c in bounds if t < c < b) + [b]
                for p0, p1 in zip(cuts, cuts[1:]):
                    if p1 - p0 < 0.5:
                        continue
                    mid = (p0 + p1) / 2
                    size = _size_at(marks, sorted(bounds), mid)
                    st = _storeys(p0, p1, ladder)
                    if not st:
                        continue
                    if floor_to_floor and all(s_ in floor_to_floor for s_ in st):
                        lf, basis = sum(v * floor_to_floor[s_] for s_, v in st.items()), "the set's level elevations"
                    elif scale_ft:
                        lf, basis = (p1 - p0) * scale_ft, f"drawn length at the diagram's stated scale ({scale_txt})"
                    else:
                        lf, basis = None, "no heights: storeys only"
                    pieces.append({"y_top": round(p0, 1), "y_bottom": round(p1, 1), "size": size, "system": system,
                                   "line": pattern, "storeys": {s_: round(v, 3) for s_, v in st.items()},
                                   "storeys_total": round(sum(st.values()), 3),
                                   "lf": round(lf, 2) if lf is not None else None, "lf_basis": basis})
            if pieces:
                got.append({"x": r["x"], "y_top": pieces[0]["y_top"], "y_bottom": pieces[-1]["y_bottom"],
                            "pieces": pieces})
        totals = defaultdict(lambda: {"storeys": 0.0, "lf": 0.0})
        for r in got:
            for p in r["pieces"]:
                tt = totals[f'{p["system"]} {p["size"]}']
                tt["storeys"] = round(tt["storeys"] + p["storeys_total"], 3)
                tt["lf"] = None if p["lf"] is None or tt["lf"] is None else round(tt["lf"] + p["lf"], 2)
        out.append({"title": title, "system_word": sysw, "scale": scale_txt,
                    "levels": [{"key": lv["key"], "y": round(lv["y"], 1)} for lv in ladder],
                    "risers": got, "totals": dict(totals)})
    return out


def floor_heights(levels: dict | None) -> dict | None:
    """{storey key (the level at its bottom): height ft} from set_levels: each storey between two headed levels, the
    typical floor-to-floor for one the set does not head. None when the set heads no levels."""
    if not levels or not levels.get("levels"):
        return None
    el = {lv["level"]: lv["elevation_ft"] for lv in levels["levels"]}
    floors = sorted((k for k in el if k != "ROOF"), key=lambda k: int(k[1:]) if k[1:].isdigit() else 0)
    out = {}
    for lo, hi in zip(floors, floors[1:] + (["ROOF"] if "ROOF" in el else [])):
        out[lo] = round(el[hi] - el[lo], 2)
    ftf = levels.get("floor_to_floor_ft")
    if ftf:
        for n in range(0, 10):
            out.setdefault(f"L{n}", ftf)
    return out or None


def set_linetypes(pdf_path) -> dict:
    """{pattern: system} from every legend in the set's file (legend_linetypes over its pages), cached on the file"""
    from pathlib import Path
    pdf_path = Path(pdf_path)
    return dict(_set_linetypes_cached(str(pdf_path), pdf_path.stat().st_mtime_ns))


_LT_CACHE: dict = {}


def _set_linetypes_cached(path_str: str, mtime_ns: int) -> tuple:
    key = (path_str, mtime_ns)
    if key not in _LT_CACHE:
        import pdfdoc
        doc = pdfdoc.open_pdf(path_str)
        try:
            pages = [k for k in range(len(doc)) if LEGEND_PAGE.search(doc[k].get_text() or "")]
        finally:
            doc.close()
        found: dict = {}
        for k in pages[:LEGEND_PAGES_MAX]:
            for sig, sysk in legend_linetypes(ln.read_page(path_str, k)).items():
                if found.get(sig, sysk) != sysk:
                    found[sig] = None
                else:
                    found[sig] = sysk
        _LT_CACHE[key] = tuple((k, v) for k, v in found.items() if v)
    return _LT_CACHE[key]


LEGEND_PAGE = re.compile(r"(?:COLD|HOT)\s+WATER\s+PIPING|VENT\s+PIPING|SANITARY\s+(?:WASTE\s+)?PIPING", re.I)
LEGEND_PAGES_MAX = 8


def summary(diagrams: list[dict]) -> dict:
    """the sheet's risers totalled by system and size across its diagrams: storeys, and feet where known"""
    tot = defaultdict(lambda: {"storeys": 0.0, "lf": 0.0})
    for d in diagrams:
        for g, v in d["totals"].items():
            t = tot[g]
            t["storeys"] = round(t["storeys"] + v["storeys"], 3)
            t["lf"] = None if v["lf"] is None or t["lf"] is None else round(t["lf"] + v["lf"], 2)
    return dict(tot)
