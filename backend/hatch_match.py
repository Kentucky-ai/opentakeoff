"""A room's floor hatch against the finish legend's swatches, from the PDF's own vectors: no model, no key, no cost.

Office Building A161A (2026-10-27): the FINISH PLAN LEGEND draws CPT-2 as hexagons, PTF-1 as a running bond, PFT-2 (the sheet's
misprint of PTF-2) as one 47x47 cross, PTF-3 as a 12x24 grid and LVT-1 as planks, and the rooms carry the same hatch. A
legend finder that wants "CODE - DESCRIPTION" lines reads neither. Here each swatch and each room is reduced to the same line statistics
(length-weighted direction shares, line density, median line length) and a room takes a code only when its hatch is
close to that swatch and clearly closer than to any other. A hatch the legend does not draw (the crosshatch over
existing areas) matches nothing: it is reported, never guessed.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

MATCH_MAX = 0.55          # feature distance at or under which a room's hatch IS a swatch's
MARGIN = 1.6              # ... and the next swatch must be this many times farther
MIN_LINES = 8             # fewer segments than this in the window: no hatch to read
WINDOW_PT = 64.0          # a room is read through a window this big: the size legend swatches are drawn at
_TITLE = re.compile(r"\b(FLOOR|FINISH)\b.*\bLEGEND\b|\bLEGEND\b.*\b(FLOOR|FINISH)\b", re.I)
_CODE = re.compile(r"^[A-Z]{1,4}-?\d{1,3}[A-Z]?$")


def _clip(seg, rect):
    x0, y0, x1, y1 = rect
    ax, ay, bx, by = seg
    dx, dy = bx - ax, by - ay
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, ax - x0), (dx, x1 - ax), (-dy, ay - y0), (dy, y1 - ay)):
        if p == 0:
            if q < 0:
                return None
        else:
            t = q / p
            if p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
    if t0 > t1:
        return None
    return ax + t0 * dx, ay + t0 * dy, ax + t1 * dx, ay + t1 * dy


def segments(src: Path, sheet_id: str, rect: tuple, W: float, H: float) -> list:
    """The sheet's vector segments clipped to ``rect`` (page points)."""
    import sheet_image
    x0, y0, x1, y1 = rect
    v = sheet_image.extract_sheet_vectors(src, sheet_id, crop=(max(0.0, x0 / W), max(0.0, y0 / H), min(1.0, x1 / W), min(1.0, y1 / H)))
    s = v.get("segs") or []
    out = []
    for i in range(0, len(s) - 3, 4):
        c = _clip((s[i] * W, s[i + 1] * H, s[i + 2] * W, s[i + 3] * H), rect)
        if c:
            out.append(c)
    return out


def signature(segs: list, rect: tuple) -> dict | None:
    """{dens, h, v, d, med}: line length per point of area, the horizontal / vertical / diagonal shares of that length,
    and the median segment length. None when the window holds too few lines to be a hatch."""
    area = max(1.0, (rect[2] - rect[0]) * (rect[3] - rect[1]))
    tot, h, v, lens = 0.0, 0.0, 0.0, []
    for ax, ay, bx, by in segs:
        ln = math.hypot(bx - ax, by - ay)
        if ln < 0.2:
            continue
        a = math.degrees(math.atan2(by - ay, bx - ax)) % 180
        if a < 10 or a > 170:
            h += ln
        elif 80 < a < 100:
            v += ln
        tot += ln
        lens.append(ln)
    if len(lens) < MIN_LINES or not tot:
        return None
    lens.sort()
    return {"dens": tot / area, "h": h / tot, "v": v / tot, "d": 1 - (h + v) / tot, "med": lens[len(lens) // 2]}


def distance(a: dict, b: dict) -> float:
    return math.sqrt((math.log(a["dens"] + 1e-3) - math.log(b["dens"] + 1e-3)) ** 2 * 0.15
                     + (a["h"] - b["h"]) ** 2 + (a["v"] - b["v"]) ** 2 + (a["d"] - b["d"]) ** 2
                     + (math.log(a["med"] + 0.1) - math.log(b["med"] + 0.1)) ** 2 * 0.25)


def _code_for(word: str, floor_codes: dict) -> str | None:
    """The legend code a printed word names: itself, or a floor code with the same letters in another order and the same
    number (the sheet's PFT-2 for its schedule's PTF-2)."""
    import floor_auto
    n = floor_auto._norm(word)
    if n in floor_codes:
        return floor_codes[n]
    m = re.match(r"^([A-Z]+)(\d+[A-Z]?)$", n)
    if not m:
        return None
    hits = [c for k, c in floor_codes.items() if (mm := re.match(r"^([A-Z]+)(\d+[A-Z]?)$", k))
            and mm.group(2) == m.group(2) and sorted(mm.group(1)) == sorted(m.group(1))]
    return hits[0] if len(hits) == 1 else None


def swatches(src: Path, sheet_id: str, words: list, W: float, H: float, legend: dict) -> dict:
    """{code: {sig, rect, printed}} the floor finish legend's swatches on a sheet; {} when it draws none. words are
    (x0, y0, x1, y1, text, ...) page points (plan_words.sheet_words)."""
    import plan_words
    floor_codes = {k: v["code"] for k, v in legend.items() if v.get("role") == "floor"}
    out: dict = {}
    for title in (l for l in plan_words.lines(words) if _TITLE.search(l["text"]) and len(l["text"]) <= 60):
        below = sorted((w for w in words if _CODE.match(str(w[4]).upper()) and title["y1"] < w[1] < title["y1"] + 0.4 * H
                        and title["x0"] - 0.02 * W <= w[0] <= title["x1"] + 0.08 * W), key=lambda w: w[1])
        for i, w in enumerate(below):
            code = _code_for(w[4], floor_codes)
            if not code or code in out:
                continue
            cy = (w[1] + w[3]) / 2
            top = (below[i - 1][3] + w[1]) / 2 if i else cy - 45
            bot = (w[3] + below[i + 1][1]) / 2 if i + 1 < len(below) else cy + 45
            win = (w[0] - 110, max(top, cy - 45), w[0] - 6, min(bot, cy + 45))
            segs = segments(src, sheet_id, win, W, H)
            if len(segs) < 4:
                continue
            box = (min(min(s[0], s[2]) for s in segs) + 2, min(min(s[1], s[3]) for s in segs) + 2,
                   max(max(s[0], s[2]) for s in segs) - 2, max(max(s[1], s[3]) for s in segs) - 2)
            if box[2] - box[0] < 8 or box[3] - box[1] < 8:
                continue
            sig = signature(segments(src, sheet_id, box, W, H), box)
            if sig:
                out[code] = {"sig": sig, "rect": box, "printed": str(w[4])}
        if len(out) >= 2:
            return out
    return out


NOT_IN_SCOPE = "NOT IN SCOPE"
# A hatch the sheet says is outside the job (Office Building, every plan sheet: a crosshatched swatch beside "CROSS HATCH
# INDICATES / AREAS NOT PART OF SCOPE."). Short note lines only: a general note that merely mentions scope is no key.
_SCOPE_NOTE = re.compile(r"\bNOT\s+(?:PART\s+OF|IN)\s+(?:THE\s+)?(?:SCOPE|CONTRACT)\b|\bN\.\s?I\.\s?C\.?|\bBY\s+OTHERS\b|"
                         r"\bOUTSIDE\s+(?:OF\s+)?(?:THE\s+)?SCOPE\b", re.I)


# "BY OTHERS" names a SPACE as someone else's only standing alone or after a floor/space word ("BY OTHERS", "(BY OTHERS)",
# "FLOORING BY OTHERS", "AREA BY OTHERS"). After an item it is about that item (Kamai bench sheet_09, 2026-11-01: the swatch
# note "INSULATE UNDERNEATH SECOND FLR. PER ENERGY CALCS (PROVIDED BY OTHERS)" keyed the insulation hatch as out of scope and
# 7 of the second floor's rooms were taken out as "not this job's floor").
BY_OTHERS_SPACE_WORDS = {"FLOOR", "FLOORS", "FLOORING", "FINISH", "FINISHES", "CARPET", "TILE", "AREA", "AREAS", "SPACE", "WORK",
                         "SCOPE", "ALL", "TENANT", "BUILDOUT", "BUILD-OUT", "FIT-OUT", "FITOUT"}


def by_others_marks_space(text: str) -> bool:
    """False when every BY OTHERS in the text follows an item ("PROVIDED BY OTHERS", "MILLWORK BY OTHERS")."""
    for m in re.finditer(r"\bBY\s+OTHERS\b", text, re.I):
        before = re.findall(r"[A-Z][A-Z-]*", text[:m.start()].upper())
        if not before or before[-1] in BY_OTHERS_SPACE_WORDS:
            return True
    return False


def _scope_note(text: str) -> bool:
    """the note keys a swatch as outside the job: a scope phrase, or BY OTHERS naming the space (by_others_marks_space)"""
    stripped = re.sub(r"\bBY\s+OTHERS\b", " ", text, flags=re.I)
    return bool(_SCOPE_NOTE.search(stripped)) or (bool(re.search(r"\bBY\s+OTHERS\b", text, re.I)) and by_others_marks_space(text))


def scope_swatches(src: Path, sheet_id: str, words: list, W: float, H: float) -> list[dict]:
    """[{sig, rect, note}] the swatches a sheet keys as NOT in the job's scope, from the short note beside each."""
    import plan_words
    lines = plan_words.lines(words)
    out = []
    for l in lines:
        if len(l["text"]) > 60 or not _SCOPE_NOTE.search(l["text"]):
            continue
        h = max(l["y1"] - l["y0"], 4.0)
        above = [a for a in lines if 0 < l["y0"] - a["y1"] <= 1.5 * h and abs(a["x0"] - l["x0"]) <= 3 * h]
        top = min([l["y0"], *(a["y0"] for a in above)])
        win = (l["x0"] - 110, top - 30, l["x0"] - 6, l["y1"] + 30)
        segs = segments(src, sheet_id, win, W, H)
        if len(segs) < 4:
            continue
        box = (min(min(s[0], s[2]) for s in segs) + 2, min(min(s[1], s[3]) for s in segs) + 2,
               max(max(s[0], s[2]) for s in segs) - 2, max(max(s[1], s[3]) for s in segs) - 2)
        if box[2] - box[0] < 8 or box[3] - box[1] < 8:
            continue
        note = (" ".join(a["text"] for a in sorted(above, key=lambda a: a["y0"])) + " " + l["text"]).strip()
        if not _scope_note(note):
            continue        # the note's BY OTHERS is about an item, not the area (by_others_marks_space)
        sig = signature(segments(src, sheet_id, box, W, H), box)
        if sig:
            out.append({"sig": sig, "rect": box, "note": note})
    return out


def room_hatch(src: Path, sheet_id: str, verts_norm: list, words: list, W: float, H: float, legend_sw: dict,
               scope_sw: list | None = None) -> dict:
    """{code | None, dist, next, sig}: the legend code the room's hatch is, or None (no hatch read, or one the legend
    does not draw)."""
    import plan_words
    rect = plan_words.tight_rect([verts_norm], words, W, H)
    if rect:
        # read the room through a window the size of a legend swatch: a hatch's long lines (a crosshatch's diagonals)
        # are as long as the window that clips them, so a room and a swatch only compare at the same size
        cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
        hw, hh = min(WINDOW_PT, rect[2] - rect[0]) / 2, min(WINDOW_PT, rect[3] - rect[1]) / 2
        rect = (cx - hw, cy - hh, cx + hw, cy + hh)
    sig = signature(segments(src, sheet_id, rect, W, H), rect) if rect else None
    if not sig or not (legend_sw or scope_sw):
        return {"code": None, "dist": None, "next": None, "sig": sig}
    ranked = sorted((distance(sig, v["sig"]), c) for c, v in legend_sw.items())
    if scope_sw:
        d_out, note = min((distance(sig, v["sig"]), v["note"]) for v in scope_sw)
        if d_out <= MATCH_MAX and (not ranked or ranked[0][0] >= MARGIN * d_out):
            return {"code": NOT_IN_SCOPE, "dist": round(d_out, 3), "note": note, "nearest": NOT_IN_SCOPE,
                    "swatches": {c: round(d, 3) for d, c in ranked}, "sig": {k: round(v, 3) for k, v in sig.items()}}
    if not ranked:
        return {"code": None, "dist": None, "next": None, "sig": sig}
    per = {c: round(d, 3) for d, c in ranked}
    best, code = ranked[0]
    nxt = ranked[1][0] if len(ranked) > 1 else float("inf")
    ok = best <= MATCH_MAX and nxt >= MARGIN * best
    return {"code": code if ok else None, "dist": round(best, 3), "next": round(nxt, 3) if nxt != float("inf") else None,
            "nearest": code, "swatches": per, "sig": {k: round(v, 3) for k, v in sig.items()}}
