"""Standard drawing-scale labels: the list the canvas offers (lib/sheets.js STANDARD_SCALES), each label's units per px,
and the labels a line of text states. Text in, labels out: nothing is read off a sheet here (the printed scale is the
open-source reader's free read, os_reading.scale_suggestion, or the Plan Indexer's stored read, scale_reads.py).

The free half of the former plan_scale.py; its dimension-measured scale read belongs to the Plan Indexer and left the
repository (scripts/paid_code_removed.txt).
"""
from __future__ import annotations

import math
import re

PX_PER_PT = 2.0          # the canvas renders 2 px per PDF point: units_per_px = ft_per_pt / 2
ARCH = [(1 / 16, '1/16" = 1\'-0"'), (3 / 32, '3/32" = 1\'-0"'), (1 / 8, '1/8" = 1\'-0"'), (3 / 16, '3/16" = 1\'-0"'),
        (1 / 4, '1/4" = 1\'-0"'), (3 / 8, '3/8" = 1\'-0"'), (1 / 2, '1/2" = 1\'-0"'), (3 / 4, '3/4" = 1\'-0"'),
        (1.0, '1" = 1\'-0"'), (1.5, '1-1/2" = 1\'-0"'), (3.0, '3" = 1\'-0"')]
# Site and civil sheets draw 1" = 20' to 1" = 100' and beyond (a landscape plan 1" = 15' or 1" = 25', a grading plan
# 1" = 100', a vicinity or overall site 1" = 200' to 1" = 500'). Pass 2 landscaping: 1" = 100' read as no scale.
ENG = [(10, '1" = 10\''), (15, '1" = 15\''), (20, '1" = 20\''), (25, '1" = 25\''), (30, '1" = 30\''), (40, '1" = 40\''),
       (50, '1" = 50\''), (60, '1" = 60\''), (70, '1" = 70\''), (80, '1" = 80\''), (90, '1" = 90\''),
       (100, '1" = 100\''), (150, '1" = 150\''), (200, '1" = 200\''), (300, '1" = 300\''), (400, '1" = 400\''),
       (500, '1" = 500\'')]
# label -> feet per PDF point
SCALES = {label: 1.0 / (72.0 * inch) for inch, label in ARCH} | {label: ft / 72.0 for ft, label in ENG}
# Service fix 6: metric ratio notes ("SCALE 1:100"), the ones lib/sheets.js STANDARD_SCALES already offers: 1:R is one paper
# inch to R real inches. Notes only: the dimension checks (SCALES) measure feet-and-inch strings, and 1:100 lies 4 % from
# 1/8", so a metric label never takes an imperial sheet's vote.
METRIC = {f"1:{r}": r / 12.0 / 72.0 for r in (20, 25, 50, 75, 100, 125, 200, 250, 500)}
NOTE_SCALES = SCALES | METRIC
# a ratio that states a slope or a time, never a drawing scale: "1:20 MAX SLOPE", "1:12 RAMP", "1:20PM"
METRIC_RE = re.compile(r"(?<![\d.:/])1\s*:\s*(\d{2,3})(?![\d.:])")
NOT_SCALE_RATIO = re.compile(r"\b(SLOPES?|SLOPED|RAMPS?|GRADES?|GRADIENT|PITCH|FALLS?|RISE|BATTER|TAPER|MAX\.?|MIN\.?|"
                             r"[AP]\.?M\.?)\b", re.I)

PLAN_TITLE = re.compile(r"\bPLANS?\b", re.I)
NOT_PLAN = re.compile(r"\b(DETAILS?|SECTIONS?|ELEVATIONS?|ENLARGED|WALL\s+BASE|TYP\.?|TYPICAL|PROFILE|SCHEDULES?|"
                      r"KEY\s*PLAN|VICINITY|LOCATION\s+MAP|SITE\s+PLAN)\b", re.I)
SITE_PLAN = re.compile(r"\bSITE\s+PLAN\b", re.I)
NOT_PLAN_BUT_SITE = re.compile(NOT_PLAN.pattern.replace(r"|SITE\s+PLAN", ""), re.I)


WORD_SCALE = re.compile(r"(?<![\w\-./])(1)\s*(?:INCH(?:ES)?|IN\.?)\s*=\s*(\d{1,3})\s*(?:FEET|FOOT|FT\.?)(?![A-Za-z])", re.I)
STACKED = re.compile(r"(?<![\w\-./])(\d{1,2})\s+(\d{1,2})\s*\"(?=\s*=\s*1\s*')")


def _unstack(m) -> str:
    """A scale's fraction drawn stacked reads "1 8" = 1'-0"" in the text layer (live 2026-10-20, Theater ID-2.0's
    "SCALE: 1 8" = 1'-0"", its elevations' "3 16" = 1'0""): N D" before "= 1'" is N/D" when N/D is a drawing scale."""
    n, d = int(m.group(1)), int(m.group(2))
    return f'{n}/{d}"' if d in (2, 4, 8, 16, 32) and 0 < n < d else m.group(0)


def _canon(s: str) -> str:
    s = WORD_SCALE.sub(lambda m: f"{m.group(1)}\"={m.group(2)}'", s)   # "1 INCH = 20 FEET" is 1" = 20'
    s = s.replace("“", '"').replace("”", '"').replace("″", '"').replace("‘", "'").replace("’", "'").replace("′", "'")
    s = STACKED.sub(_unstack, s)
    s = re.sub(r"=\s*1\s*'\s*0\s*\"", "=1'-0\"", s)        # 1'0" is 1'-0"
    s = re.sub(r"(?<![\w\-./])(\d)\s+(\d/\d+)", r"\1-\2", s)   # 1 1/2" is 1-1/2", never 1/2" ("A-121 1/4"" stays)
    s = re.sub(r"(\d)\s+(?=\d)", r"\1|", s)               # two numbers from different items stay apart
    return re.sub(r"\s+", "", s).upper()


def _keys():
    out = []
    for label in SCALES:
        full = _canon(label)
        keys = {full}
        if full.endswith("=1'-0\""):
            keys.add(full[:-3])
        elif full.endswith("'"):
            keys.add(full + '-0"')
        out.append((label, sorted(keys, key=len, reverse=True)))
    return out


_KEYS = _keys()


def scales_in(text: str) -> list[str]:
    """The standard scale labels a line states, boundary-guarded: "11/8"" is no 1/8", "1-1/2"" no 1/2"."""
    canon = _canon(text)
    out = []
    for label, keys in _KEYS:
        for k in keys:
            i = canon.find(k)
            while i != -1:
                prev = canon[i - 1] if i else ""
                nxt = canon[i + len(k)] if i + len(k) < len(canon) else ""
                if not prev.isdigit() and prev not in ("/", "-") and not nxt.isdigit():
                    out.append(label)
                    break
                i = canon.find(k, i + 1)
            if out and out[-1] == label:
                break
    if not NOT_SCALE_RATIO.search(text):
        for m in METRIC_RE.finditer(text):
            label = f"1:{int(m.group(1))}"
            if label in METRIC and label not in out:
                out.append(label)
    return out


def label_upp(label: str) -> float | None:
    """units_per_px of a standard label (the canvas frame, 2 px per point); None for a label not in the list."""
    f = NOTE_SCALES.get(label)
    return f / PX_PER_PT if f else None


NOTE_START = re.compile(r"^\s*(\d+\.\s*)?(SEE|REFER|NOTE|PROVIDE|VERIFY|COORDINATE|CONTRACTOR|ALL|DIMENSIONS)\b", re.I)


def is_view_title(text: str) -> bool:
    """A view title: short, and no sentence of a note ("SEE SITE PLAN FOR TRUE NORTH" is the north arrow's note)."""
    return len(text) <= 48 and not NOTE_START.match(text) and bool(PLAN_TITLE.search(text) or NOT_PLAN.search(text))

# the name the callers used before (plan_scale.py)
_is_title = is_view_title


def provenance(label: str, sheet: str, *, printed: bool, confirmed: bool, by: str | None = None, why: str = "") -> str:
    """Where a sheet's scale came from and who confirmed it, in one clause the reply repeats as is (UI run 2026-12-03:
    "set now at 1/4\" and confirmed" never said it was the scale printed on A-101, nor that the Assistant confirmed it):
    '1/4" = 1'-0", printed on A-101, confirmed by the Assistant (29 of 50 dimension lines agree)'."""
    dims = ""
    m = re.search(r"(\d+ of \d+ dimension lines agree)", why or "")
    if m:
        dims = f" ({m.group(1)})"
    who = {"person": "a person", "agent": "the Assistant", "assistant": "the Assistant"}.get(by or "", "the Assistant")
    if printed and confirmed:
        return f"{label}, printed on {sheet}, confirmed by {who}{dims}"
    if printed:
        return f"{label}, printed on {sheet}, set by the Assistant and not yet confirmed (confirm it on the canvas)"
    if confirmed:
        return f"{label} on {sheet}, confirmed by {who}"
    return (f"{label} on {sheet}, set by the Assistant without a printed scale to check it against, not confirmed "
            "(check one dimension and confirm it on the canvas)")
