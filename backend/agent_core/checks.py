"""Before a reply goes out: figures it states that no tool returned and the person did not write.

Weaker models fill gaps with plausible numbers and dates (live eval 2026-11-20, gpt-oss-120b: "the bid is due
09/14/2026" when no tool had returned a date). Every number of two or more digits, every date, every amount and every
hyphenated code (CPT-2, HW-4) in the reply is looked for in the turn's tool results and the person's words; what is in neither is unbacked. A figure the
model computed is backed when it is exactly a price-times-quantity, a sum or a difference of two numbers that are in
the results or the person's words (3.75 typed by the person times 949 SF from the estimate is 3,558.75): a computed
amount to the cent is the answer, not a guess. Any other figure is unbacked, so the correction round asks the model to
show how it got it, or drop it.
"""
from __future__ import annotations

import re

_FIG = re.compile(r"\d{1,4}[/-]\d{1,2}[/-]\d{1,4}|\d[\d,]*\.\d+|\d[\d,]{1,}")
_DASH = re.compile(r"[‐-―−]")


def _norm(text: str) -> str:
    return _DASH.sub("-", text or "")


def figures(text: str) -> list[str]:
    out = []
    for m in _FIG.finditer(_norm(text)):
        f = m.group(0).rstrip(".,")
        digits = re.sub(r"\D", "", f)
        if len(digits) >= 2:
            out.append(f)
    return list(dict.fromkeys(out))


def _variants(f: str) -> set[str]:
    plain = f.replace(",", "")
    out = {f, plain}
    if re.fullmatch(r"\d+\.\d+", plain):
        out.add(plain.rstrip("0").rstrip("."))          # 3.60 -> 3.6, 720.00 -> 720
        out.add(f"{float(plain):.2f}")
    return out


_CODE = re.compile(r"\b[A-Z]{1,4}-\d{1,3}[A-Z]?\b")


def codes(text: str) -> list[str]:
    """Finish, hardware and fixture codes as printed with a hyphen (CPT-2, HW-4, P-1)."""
    return list(dict.fromkeys(_CODE.findall(_norm(text))))


_POOL_MAX = 400


def _derived(f: str, pool: list[float]) -> bool:
    """A decimal amount, or a whole number of 1,000 or more, that is a product (decimals: also a sum or difference) of two pool numbers."""
    plain = f.replace(",", "")
    try:
        target = float(plain)
    except ValueError:
        return False
    whole = "." not in plain
    if whole and target < 1000:
        return False                                      # small counts match some sum by chance: never derived
    if len(pool) > _POOL_MAX:
        return False
    tol = 0.0051 if not whole else 0.5
    for i, a in enumerate(pool):
        for b in pool[i:]:
            if abs(a * b - target) < tol:
                return True
            if not whole and (abs(a + b - target) < tol or abs(abs(a - b) - target) < tol):
                return True
    return False


def unbacked(reply: str, evidence: list[str], message: str = "") -> list[str]:
    raw = _norm(" ".join(evidence + [message]))
    flat = re.sub(r"[^A-Z0-9]", "", raw.upper())
    missing_codes = [c for c in codes(reply) if c not in raw and c.replace("-", "") not in flat]
    hay = raw.replace(",", "")
    # whole numbers in the evidence, dates taken out first (the 15 of 2026-12-15 is not a count of 15)
    hay_nums = set(re.findall(r"\d+(?:\.\d+)?", re.sub(r"\d{1,4}[/-]\d{1,2}[/-]\d{1,4}", " ", hay)))
    hay_nums |= {n.rstrip("0").rstrip(".") for n in hay_nums if "." in n}
    pool = sorted({float(n) for n in hay_nums if float(n) > 0})
    missing = []
    for f in figures(reply):
        vs = _variants(f)
        if re.fullmatch(r"[\d,]+(\.\d+)?", f):
            if any(v in hay_nums for v in vs):          # a number matches a whole number in the evidence, never part of one
                continue
            if _derived(f, pool):
                pool.append(float(f.replace(",", "")))      # a total of two computed amounts is backed too
                continue
        elif any(v in hay for v in vs):                 # a date or a compound figure as written
            continue
        missing.append(f)
    return missing_codes + missing


# ── a figure of another sheet's row (Pass 2 assistant lane; plumbing trade check 2026-11-21) ──────────────────────────
# The assistant quoted P102 as "11 / 10 / 11 / 3 / 3": P103's numbers from the same result. Every one of those figures is
# in the tool results, so `unbacked` passes them, and a single digit is never looked at. Here a sentence that names ONE
# sheet is held to that sheet's own records: a number that is in another sheet's record of the same result and in none of
# this sheet's is a swapped figure. Only a sheet whose record the result has is judged; arithmetic on the record's
# numbers (a sum, a difference, a product) is not a swap.
_SHEET_LABEL = re.compile(r"(?<![A-Za-z0-9.-])([A-Z]{1,3}-?\d{2,4}(?:\.\d{1,2})?[A-Z]?)(?![A-Za-z0-9-])")
_NUM = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w])")


def _label_key(text: str) -> str:
    return re.sub(r"[^A-Z0-9.]", "", str(text).upper())


def _nums_of(node) -> set[str]:
    out: set[str] = set()
    if isinstance(node, dict):
        for v in node.values():
            out |= _nums_of(v)
    elif isinstance(node, (list, tuple)):
        for v in node:
            out |= _nums_of(v)
    elif isinstance(node, bool) or node is None:
        pass
    elif isinstance(node, (int, float)):
        out |= {f"{node:g}"} if isinstance(node, float) else {str(node)}
    elif isinstance(node, str):
        out |= {n.rstrip("0").rstrip(".") if "." in n else n for n in _NUM.findall(node)}
    return out


def _records(node, out: dict) -> None:
    """label key -> [numbers of each dict that names the label as a whole value (sheet_no, sheet, label, key, room ...)]."""
    if isinstance(node, dict):
        names = {_label_key(v) for v in node.values() if isinstance(v, str) and _SHEET_LABEL.fullmatch(v.strip())}
        if names:
            own = {k: v for k, v in node.items() if not (isinstance(v, str) and _SHEET_LABEL.fullmatch(v.strip()))}
            for n in names:
                out.setdefault(n, []).append((_nums_of(own), id(node)))
        for v in node.values():
            _records(v, out)
    elif isinstance(node, (list, tuple)):
        for v in node:
            _records(v, out)


def misattributed(reply: str, results: list) -> list[str]:
    """Figures a sentence of the reply gives for one sheet that belong to another sheet's record in the results:
    ["P102: 11, 10 (the numbers of P103)"]. Empty when nothing is swapped."""
    recs: dict = {}
    for r in results:
        _records(r, recs)
    if len(recs) < 2:
        return []
    out = []
    for line in re.split(r"(?<=[.!?])\s+|\n+", _norm(reply)):
        labels = {_label_key(m.group(1)) for m in _SHEET_LABEL.finditer(line)}
        known = labels & recs.keys()
        if len(labels) != 1 or len(known) != 1:
            continue
        label = next(iter(known))
        mine = set().union(*(n for n, _ in recs[label]))
        others: dict[str, set] = {}
        for k, rows in recs.items():
            if k != label:
                others[k] = set().union(*(n for n, _ in rows))
        stated = [n.rstrip("0").rstrip(".") if "." in n else n for n in _NUM.findall(_SHEET_LABEL.sub(" ", line))]
        swapped = [n for n in dict.fromkeys(stated) if n not in mine and any(n in o for o in others.values())
                   and not _derived_from(n, mine)]
        if swapped:
            owner = next(k for k, o in others.items() if swapped[0] in o)
            out.append(f"{label}: {', '.join(swapped)} (in the record of {owner}, not {label})")
    return out


def _derived_from(n: str, mine: set) -> bool:
    try:
        target = float(n)
        vals = [float(x) for x in mine]
    except ValueError:
        return False
    return any(abs(a + b - target) < 0.005 or abs(a - b) == target or abs(a * b - target) < 0.005
               for i, a in enumerate(vals) for b in vals[i + 1:])
