"""Sheet-number order for the agent's sheet lists (get_plan_index, name_sheets).

A drawing set's PDF page order is the binder's order, not the estimator's: an addendum appended at the back puts A203
before A200, and cover sheets, details without a number and inserted narratives sit between numbered sheets. An agent
reading the list in page order reports it that way. This sorts by discipline (the sheet number's letter prefix, in the
usual drawing-set order: general, civil, landscape, architectural, interiors, structural, then the MEP and specialty
disciplines), then by the rest of the number in natural order (G001 < G020 < G102; A106A < A106B < A110A < A200), with
sheets that carry no number last in page order. Each row keeps ``page_index`` (its 1-based place in the set's page
order) beside its sheet_id ("file.pdf#page"), so page navigation still works. The app's own sheet lists are unchanged.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Iterable

ORDERS = ("sheet_number", "page")

# discipline designators in drawing-set order; a prefix not listed sorts after these by its first letter's place, then
# alphabetically
_DISCIPLINES = ["G", "T", "H", "V", "B", "C", "L", "A", "I", "Q", "S", "F", "P", "D", "M", "E", "W", "R", "X", "Z", "O"]
# multi-letter prefixes that belong to a one-letter discipline (CS = cover sheet, FP = fire protection, ID = interiors)
_ALIASES = {"CS": "G", "GI": "G", "TS": "G", "AD": "A", "AS": "A", "ID": "I", "FP": "F", "FA": "F", "PL": "P",
            "MP": "M", "ME": "M", "EL": "E", "EP": "E", "LS": "E", "SD": "S"}
_PREFIX = re.compile(r"^([A-Z]+)[\s\-_.]*(.*)$")
_TOKENS = re.compile(r"\d+|[A-Z]+")


def _discipline_rank(prefix: str) -> tuple:
    if not prefix:
        return (len(_DISCIPLINES) + 1, "")          # a bare number ("101") after every lettered discipline
    letter = _ALIASES.get(prefix, prefix[0])
    if letter in _DISCIPLINES:
        return (_DISCIPLINES.index(letter), prefix)
    return (len(_DISCIPLINES), prefix)


def sheet_number_key(number: Any) -> tuple | None:
    """The sort key of one printed sheet number, or None when there is none to sort by."""
    text = re.sub(r"\s+", " ", str(number or "")).strip().upper()
    if not text or not re.search(r"[A-Z0-9]", text):
        return None
    m = _PREFIX.match(text)
    prefix, rest = (m.group(1), m.group(2)) if m else ("", text)   # "A-106A" → A, 106A; "CS" → CS; "101" → no prefix
    # digit runs compare as numbers and come before letters at the same place: A106 < A106A < A106B < A110
    tokens = tuple((0, int(t), "") if t.isdigit() else (1, 0, t) for t in _TOKENS.findall(rest))
    return (_discipline_rank(prefix), tokens, text)


def order_rows(rows: Iterable[dict], number: Callable[[dict], Any], order: str = "sheet_number") -> list[dict]:
    """Copies of ``rows`` (given in page order) with ``page_index``, in ``order`` ("sheet_number" or "page")."""
    out = [{**row, "page_index": i + 1} for i, row in enumerate(rows)]
    if order == "page":
        return out
    numbered = [(sheet_number_key(number(r)), r) for r in out]
    keyed = sorted((x for x in numbered if x[0] is not None), key=lambda x: (x[0], x[1]["page_index"]))
    return [r for _, r in keyed] + [r for k, r in numbered if k is None]
