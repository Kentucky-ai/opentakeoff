"""Which addenda a sub's or vendor's quote says it includes, read from the quote's own words (regex only, free).

"Addenda 1-3 included", "Addenda 1 thru 3", "Add. #1, #2, #3", "Addendum No. 2 acknowledged", "including addenda 1
through 3", "no addenda" — the numbers a quote states it covers. A quote that covers fewer addenda than the project has
recorded is flagged ("Addendum 3 not confirmed"), as bidding platforms do (research plan 3.6). Nothing here reads mail
with AI: it is a plain pattern over the text the user already has. The frontend twin is
frontend/src/lib/addendaIncluded.js (the same vectors are tested on both sides).
"""
from __future__ import annotations

import re

_WORD = r"(?:addend(?:um|a|ums)\b|add\.|add(?=\s*(?:#|no\.?\s*\d)))"
_NUM = r"#?\s*(?:no\.?\s*)?(\d{1,3})"
_JOIN = r"(?:\s*(?:,|&|and|y|und|et)\s*|\s+)"
_RANGE = r"\s*(?:-|–|—|to|thru|through|hasta|bis|à|a)\s*"
_HEAD = re.compile(r"\b" + _WORD + r"\s*(?:nos?\.?\s*)?" + _NUM, re.IGNORECASE)
_NONE = re.compile(r"\bno\s+addend(?:um|a)\b|\baddend(?:um|a)\s*:\s*none\b|\bnone\s+issued\b", re.IGNORECASE)


def parse(text: str | None) -> dict:
    """{numbers: [int], none: bool, found: bool}. ``found`` false = the quote says nothing about addenda."""
    s = str(text or "")
    nums: set[int] = set()
    found = False
    for m in _HEAD.finditer(s):
        found = True
        nums.add(int(m.group(1)))
        pos = m.end()
        while True:
            rng = re.match(_RANGE + r"#?\s*(?:no\.?\s*)?" + r"(\d{1,3})\b", s[pos:], re.IGNORECASE)
            if rng:
                lo, hi = _last(s, m, pos), int(rng.group(1))
                if 0 < lo <= hi <= lo + 50:
                    nums.update(range(lo, hi + 1))
                pos += rng.end()
                continue
            nxt = re.match(_JOIN + r"(?:" + _WORD + r"\s*)?#?\s*(?:no\.?\s*)?(\d{1,3})\b(?!\s*(?:%|sf|lf|ea|days?|\$))", s[pos:], re.IGNORECASE)
            if nxt:
                nums.add(int(nxt.group(1)))
                pos += nxt.end()
                continue
            break
    none = bool(_NONE.search(s)) and not nums
    return {"numbers": sorted(n for n in nums if n > 0), "none": none, "found": found or none}


def _last(s: str, m, pos: int) -> int:
    """The number just before ``pos`` (the start of a range)."""
    tail = re.findall(r"(\d{1,3})", s[m.start():pos])
    return int(tail[-1]) if tail else 0


def missing(text: str | None, recorded: list) -> dict:
    """Compare a quote's stated addenda with the project's recorded addendum numbers.
    {included: [int], recorded: [int], missing: [int], stated: bool}."""
    got = parse(text)
    rec = sorted({int(str(n)) for n in recorded if str(n).strip().isdigit()})
    return {"included": got["numbers"], "recorded": rec, "missing": [n for n in rec if n not in got["numbers"]],
            "stated": got["found"]}


def recorded_numbers(project: dict) -> list[int]:
    import addenda
    return sorted({int(a["number"]) for a in addenda.records(project or {})
                   if (a.get("kind") or "addendum") == "addendum" and str(a.get("number") or "").isdigit()})
