"""Nominal steel weights from a member designation (lb per foot).

W, S, M, HP, C and MC designations carry the AISC nominal weight in the name (W14X30 is 30 lb/ft), so that number is
read, never looked up. HSS, angles, standard and extra-strong pipe come from a small table of common sizes (AISC Steel
Construction Manual nominal weights, to the printed digits). Plate is its width x thickness x 3.4 lb/in of width per
inch of thickness per foot (steel at 490 lb/ft3). Anything else, and any designation that prints no weight
(W14X(NWD): "nominal weight by the design-builder"), gives NO weight and a reason: the field is left empty and the line
says it needs a weight. A weight is never guessed.
"""
from __future__ import annotations

import re
from fractions import Fraction

LB_PER_TON = 2000.0
STEEL_LB_PER_IN3 = 490.0 / 1728.0     # 0.28356 lb/in3

# rectangular / square HSS: (B + H in inches, design-wall nominal thickness in) -> lb/ft. Weight depends on the
# perimeter and the wall only, so HSS6X4X1/4 and HSS5X5X1/4 share a row (both B+H = 10)
_HSS = {(8.0, 0.25): 12.21, (8.0, 0.375): 17.27, (8.0, 0.5): 21.63,
        (6.0, 0.25): 8.81,
        (10.0, 0.25): 15.62,
        (12.0, 0.25): 19.02, (12.0, 0.375): 27.48, (12.0, 0.5): 35.24,
        (16.0, 0.25): 25.82, (16.0, 0.375): 37.69, (16.0, 0.5): 48.85, (16.0, 0.625): 59.32}
# equal and unequal angles: (leg, leg, thickness in) -> lb/ft, the larger leg first
_ANGLE = {(2.0, 2.0, 0.25): 3.19, (3.0, 3.0, 0.25): 4.9, (3.0, 3.0, 0.375): 7.2,
          (4.0, 4.0, 0.25): 6.6, (4.0, 4.0, 0.375): 9.8, (4.0, 4.0, 0.5): 12.8,
          (5.0, 5.0, 0.375): 12.3, (6.0, 6.0, 0.375): 14.9, (6.0, 6.0, 0.5): 19.6}
# pipe by nominal size in inches: (standard, extra strong) lb/ft
_PIPE_STD = {1.0: 1.68, 1.25: 2.27, 1.5: 2.72, 2.0: 3.65, 2.5: 5.79, 3.0: 7.58, 4.0: 10.79, 6.0: 18.97, 8.0: 28.55}
_PIPE_XS = {1.5: 3.63, 2.0: 5.02, 3.0: 10.25, 4.0: 14.98}

_NUM = r"\d+(?:\.\d+)?"
_DIM = rf"(?:\d+-\d+/\d+|\d+/\d+|{_NUM})"      # 4, 3.5, 3-1/2, 1/4


def _dim(text: str) -> float:
    if "-" in text:
        whole, frac = text.split("-", 1)
        return float(whole) + float(Fraction(frac))
    return float(Fraction(text)) if "/" in text else float(text)


def normalize(designation: str) -> str:
    text = str(designation or "").upper().replace("×", "X").replace("*", "X")
    return re.sub(r"\s+", "", text)


def _result(norm, shape, weight, source, reason=""):
    return {"designation": norm, "shape": shape, "weight_lb_per_ft": weight, "source": source, "reason": reason}


def parse_designation(designation: str) -> dict:
    """{designation, shape, weight_lb_per_ft (or None), source, reason}. `source` is "designation", "table" or "formula"."""
    norm = normalize(designation)
    if not norm:
        return _result("", "", None, "", "enter a designation or the weight")
    named = re.fullmatch(rf"(W|S|M|HP|MC|C)({_NUM})X\(?({_NUM}|NWD)\)?(?:\(?NW\w*\)?)?", norm)
    if named:
        shape, depth, weight = named.groups()
        if weight == "NWD":
            return _result(norm, shape, None, "", "the designation prints no weight (NWD: set by the design-builder): enter the weight")
        w = float(weight)
        if w <= 0:
            return _result(norm, shape, None, "", "enter the weight")
        return _result(norm, shape, w, "designation")
    if re.fullmatch(r"(W|S|M|HP|MC|C)\d+X\(?N[A-Z]*\)?", norm):
        return _result(norm, norm.split("X")[0], None, "", "the designation prints no weight: enter the weight")
    hss = re.fullmatch(rf"HSS({_DIM})X({_DIM})X({_DIM})", norm)
    if hss:
        b, h, t = (_dim(x) for x in hss.groups())
        w = _HSS.get((round(b + h, 4), round(t, 4)))
        return _result(norm, "HSS", w, "table", "" if w else "not in the built-in table of common sizes: enter the weight")
    angle = re.fullmatch(rf"L({_DIM})X({_DIM})X({_DIM})", norm)
    if angle:
        a, b, t = (_dim(x) for x in angle.groups())
        w = _ANGLE.get((max(a, b), min(a, b), round(t, 4)))
        return _result(norm, "L", w, "table", "" if w else "not in the built-in table of common sizes: enter the weight")
    pipe = re.fullmatch(rf"(?:PIPE|PIPE\.)({_DIM})(STD|XS)", norm)
    if pipe:
        size, kind = _dim(pipe.group(1)), pipe.group(2)
        w = (_PIPE_STD if kind == "STD" else _PIPE_XS).get(size)
        return _result(norm, "PIPE", w, "table", "" if w else "not in the built-in table of common sizes: enter the weight")
    plate = re.fullmatch(rf"(?:PL|FB|BAR)({_DIM})X({_NUM})", norm)
    if plate:
        t, width = _dim(plate.group(1)), float(plate.group(2))
        if t <= 0 or width <= 0:
            return _result(norm, "PL", None, "", "enter the weight")
        return _result(norm, "PL", round(t * width * STEEL_LB_PER_IN3 * 12.0, 2), "formula")
    return _result(norm, "", None, "", "unknown shape: enter the weight")


def pounds(quantity: float, lb_each: float) -> float:
    return float(quantity) * float(lb_each)


def tons(lb: float) -> float:
    return float(lb) / LB_PER_TON
