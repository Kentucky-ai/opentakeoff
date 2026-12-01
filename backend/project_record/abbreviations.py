"""The project's printed abbreviation lists, read from the sheets' text, and the terms schedules and notes use from them.

Two printed forms are read:
  * a list of columns, each abbreviation printed left of its expansion on one baseline (G-sheet "ABBREVIATIONS",
    "AFF  ABOVE FINISHED FLOOR"), accepted only as a column of at least six such pairs whose abbreviations are spelled
    by their expansions (the letters of AFF in order in ABOVE FINISHED FLOOR);
  * one definition per line ("A. NIC (N.I.C.) - NOT IN CONTRACT", "OFCI = OWNER FURNISHED CONTRACTOR INSTALLED"),
    spelled by its expansion the same way.

Nothing is guessed: a term a set does not print stays without its expansion, and a small standard table (STANDARD) is
used only for a set that prints no abbreviation list at all, labelled as such.
"""
from __future__ import annotations

import re
from collections import defaultdict

from .schema import canonical

_ABBR = re.compile(r"^[A-Z][A-Z./&#-]{1,7}$")    # letters only: "M501A", "D09" are sheet and keynote numbers
_EXPANSION = re.compile(r"^[A-Z][A-Z0-9 ,./&'()#-]{2,60}$")
_INLINE = re.compile(r"^\s*(?:[A-Z0-9]{1,2}[.)]\s+)?([A-Z][A-Z./&-]{1,7})\.?\s*(?:\(([A-Z. ]{2,14})\))?\s*(?:=|-|–|—|:)\s*"
                     r"([A-Z][A-Z ,/&'-]{4,60}?)\s*(?:[.;]|$)")
_HEADING = re.compile(r"\bAB+RE?V(?:IATIONS?|\.)?\b|\bABBREVIATION", re.I)
# common words a set may print in a list ("IN  INCH", "AT  ...") that are words in every note, never linked as terms
ENGLISH = {"A", "AN", "AND", "ARE", "AS", "AT", "BE", "BY", "DO", "FOR", "FROM", "IF", "IN", "IS", "IT", "NO", "NOT", "OF",
           "ON", "OR", "SO", "THE", "TO", "UP", "US", "WE", "ALL", "ANY", "CAN", "MAY", "ONE", "TWO", "PER", "SEE", "USE",
           "NEW", "OUT", "OFF", "END", "TOP", "EACH", "WITH", "HOLD", "BACK", "SIDE", "OPEN", "LONG", "LOW", "HIGH", "SET"}
COLUMN_MIN = 6          # pairs a printed column needs
COLUMN_FIT = 0.7        # of which this share must be spelled by their expansions
PAIR_GAP = 0.06         # an expansion starts at most this far (page widths) right of its abbreviation

# A set that prints no abbreviation list: the few construction terms whose meaning is standard, labelled as such.
STANDARD = {
    "AFF": "ABOVE FINISHED FLOOR", "BOD": "BASIS OF DESIGN", "CFCI": "CONTRACTOR FURNISHED, CONTRACTOR INSTALLED",
    "CFOI": "CONTRACTOR FURNISHED, OWNER INSTALLED", "OFCI": "OWNER FURNISHED, CONTRACTOR INSTALLED",
    "OFOI": "OWNER FURNISHED, OWNER INSTALLED", "NIC": "NOT IN CONTRACT", "TYP": "TYPICAL", "UON": "UNLESS OTHERWISE NOTED",
    "UNO": "UNLESS NOTED OTHERWISE", "VIF": "VERIFY IN FIELD", "NTS": "NOT TO SCALE", "EQ": "EQUAL", "SIM": "SIMILAR",
    "ETR": "EXISTING TO REMAIN", "GC": "GENERAL CONTRACTOR", "OC": "ON CENTER", "AFG": "ABOVE FINISHED GRADE",
    "OFE": "OWNER FURNISHED EQUIPMENT", "BFF": "BELOW FINISHED FLOOR", "NIS": "NOT IN SCOPE",
}


def spelled_by(abbr: str, expansion: str) -> bool:
    """The abbreviation's letters appear in order in its expansion, starting with its first letter (AFF / ABOVE
    FINISHED FLOOR, ACOUS / ACOUSTICAL, NIC / NOT IN CONTRACT)."""
    a = re.sub(r"[^A-Z]", "", abbr.upper())
    e = re.sub(r"[^A-Z]", "", expansion.upper())
    if not a or not e or a[0] != e[0] or len(e) <= len(a):
        return False
    it = iter(e)
    return all(ch in it for ch in a)


def read_page(page: dict) -> list[dict]:
    """[{abbr, expansion, bbox, form}] printed on one page."""
    items = [(str(it[0]).strip(), [float(v) for v in it[1:5]]) for it in (page or {}).get("items") or []
             if isinstance(it, (list, tuple)) and len(it) >= 5 and str(it[0]).strip()]
    out, seen = [], set()
    # one definition per line
    for text, box in items:
        m = _INLINE.match(text.upper())
        if not m:
            continue
        abbr, dotted, exp = m.group(1).strip(" ."), m.group(2), m.group(3).strip(" ,-")
        if abbr in ENGLISH or not spelled_by(abbr, exp) or (dotted and canonical(dotted) != canonical(abbr)):
            continue
        if (abbr, exp) not in seen:
            seen.add((abbr, exp))
            out.append({"abbr": abbr, "expansion": exp, "bbox": box, "form": "line"})
    # columns of abbreviation / expansion pairs
    has_heading = any(_HEADING.search(t) and len(t) < 40 for t, _ in items)
    cands = [(t, b) for t, b in items if _ABBR.match(t) and re.search(r"[A-Z]", t)]
    exps = [(t, b) for t, b in items if _EXPANSION.match(t) and len(re.sub(r"[^A-Z]", "", t)) >= 3]
    by_col = defaultdict(list)
    for t, b in cands:
        h = max(b[3] - b[1], 1e-4)
        right = [(e, eb) for e, eb in exps if eb[0] > b[2] and eb[0] - b[2] < PAIR_GAP and abs(eb[1] - b[1]) < 0.5 * h
                 and e != t]
        if not right:
            continue
        e, eb = min(right, key=lambda x: x[1][0])
        by_col[round(b[0] / 0.004)].append((t, e, b, eb))
    for col, pairs in by_col.items():
        fit = [p for p in pairs if spelled_by(p[0], p[1])]
        if len(fit) < COLUMN_MIN or len(fit) < COLUMN_FIT * len(pairs):
            continue
        if not has_heading and len(fit) < 2 * COLUMN_MIN:
            continue        # without a printed ABBREVIATIONS heading, only a long list counts
        xs = sorted(p[3][0] for p in fit)
        mid = xs[len(xs) // 2]
        for t, e, b, eb in fit:
            if abs(eb[0] - mid) > 0.01 or t in ENGLISH or (t, e) in seen:
                continue
            seen.add((t, e))
            out.append({"abbr": t, "expansion": e, "bbox": [min(b[0], eb[0]), min(b[1], eb[1]), max(b[2], eb[2]), max(b[3], eb[3])],
                        "form": "list"})
    return out


# a term as a word; one followed by a number ("TS 13", "EF 1") is a mark, not the abbreviation
_TERM = re.compile(r"(?<![A-Z0-9/.-])([A-Z][A-Z0-9./&-]{1,7}?)\.?(?![A-Z0-9/&-])(?!\s?\d)")


def terms_in(text: str, known) -> list[str]:
    """The abbreviations of `known` (printed forms) a text uses as words."""
    out = []
    t = str(text or "").upper()
    for m in _TERM.finditer(t):
        w = m.group(1).rstrip(".")
        if w in known and w not in ENGLISH and w not in out:
            out.append(w)
    return out
