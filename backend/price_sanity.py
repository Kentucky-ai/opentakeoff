"""The estimate's price checks, for a price read from a file.

The Estimate asks before a typed price lands (frontend/src/lib/estimateGrid.js): ten times (or a tenth of) the Library's
price (priceSanity), more per unit than anything bought by that unit costs (rateSanity), and a price per sf, lf or cf no
one bids, or a hundred times the other prices in the same unit (outlierLines). A price list dropped in the Library came
in without any of these (final walk 2026-12-15: $1,234.50 Schluter trim and stair tread went in without a word), so the
drop's review asks the same of each row. The bounds are the estimate's (backend/tests/test_price_sanity.py reads them
from estimateGrid.js, so the two stay in step).
"""
from __future__ import annotations

import re
import statistics

# estimateGrid.js, by name
RATIO = 10                    # priceSanity: more than 10x, or under a tenth of, the Library's price
PEER_TIMES = 100              # outlierLines: more than 100x the median price of the other lines in the same unit
# the price-list importer's own bar (costbook_review.outliers): 25x the median of the rest of the list, and $500 or more.
# A count has no ceiling, so without it a $1,234.50 each among $20-$60 trims would pass as just expensive.
LIST_TIMES, LIST_FLOOR = 25, 500
OUTLIER_CEILING = {'area': 500, 'length': 500, 'volume': 200}          # per sf, lf, cf
PLAUSIBLE_RATE = {'area': 10_000, 'length': 10_000, 'volume': 10_000, 'count': 10_000_000, 'other': 100_000_000}
UNIT_KIND = {'sf': ('area', 1), 'sq': ('area', 100), 'sy': ('area', 9), 'lf': ('length', 1), 'ft': ('length', 1),
             'cf': ('volume', 1), 'cy': ('volume', 27), 'ea': ('count', 1)}


UNIT_ALIAS = {'each': 'ea', 'pc': 'ea', 'pcs': 'ea', 'piece': 'ea'}

# What one of a common item costs at most, sold each (live test 2026-12-15: a $4,850 lockset went in without a word; a
# count has no ceiling of its own, and a file of a few hardware lines has no peers to weigh it against). Generous bounds:
# past them the price is a slip (an extra zero), a set or a total, never one of the item.
ITEM_CEILING = (
    (re.compile(r'\b(?:locksets?|latch ?sets?|passage sets?|privacy sets?|lever sets?|entry sets?|cylindrical locks?|mortise locks?)\b', re.I), 'a lockset', 2000),
    (re.compile(r'\b(?:door )?closers?\b', re.I), 'a door closer', 2500),
    (re.compile(r'\bhinges?\b', re.I), 'a hinge', 500),
    (re.compile(r'\b(?:door|wall|floor) stops?\b', re.I), 'a door stop', 300),
    (re.compile(r'\b(?:kick|push|pull) plates?\b', re.I), 'a door plate', 600),
    (re.compile(r'\b(?:receptacles?|duplex|outlets?|toggle switch(?:es)?|wall plates?|cover plates?)\b', re.I), 'a receptacle or switch', 300),
)


def unit_key(unit) -> str:
    """A unit as the checks read it: "EA", "each" and "pcs" are one unit."""
    u = str(unit or '').strip().lower()
    return UNIT_ALIAS.get(u, u)


def _kind(unit) -> tuple[str, float] | None:
    return UNIT_KIND.get(unit_key(unit))


def keyed(price) -> bool:
    """A price that is keys typed in a row, not a price: $1,234.50, $123.45, $12,345, $5,432.10 (live test 2026-12-15:
    $1,234.50 an each went in as a price). Five keys in a row, or four on a price of $1,000 or more ($12.34 is a price)."""
    try:
        v = float(price)
    except (TypeError, ValueError):
        return False
    if not v > 0:
        return False
    d = f'{v:.2f}'.replace('.', '').lstrip('0').rstrip('0')
    if len(d) < 4 or not (len(d) >= 5 or v >= 1000):
        return False
    steps = {int(b) - int(a) for a, b in zip(d, d[1:])}
    return steps in ({1}, {-1})


def item_ceiling(price, unit, name) -> dict | None:
    """{'kind': 'item', 'what', 'limit'} when one of a common item, sold each, is priced past what it ever costs."""
    try:
        v = float(price)
    except (TypeError, ValueError):
        return None
    if unit_key(unit) not in ('ea', '') or not name:
        return None
    for words, what, limit in ITEM_CEILING:
        if words.search(str(name)) and v > limit:
            return {'kind': 'item', 'what': what, 'limit': float(limit)}
    return None


def check(price, unit='', *, library=None, peers=()) -> dict | None:
    """The question one price raises, or None.

    {'kind': 'ratio', 'ref', 'ratio'}: far from the Library's price for the same item and unit.
    {'kind': 'rate', 'limit'}: more per unit than anything bought by the unit costs.
    {'kind': 'ceiling', 'limit'}: a price per sf, lf or cf no one bids.
    {'kind': 'peers', 'median', 'ratio'}: far above the file's other prices in the same unit (PEER_TIMES, or the
    importer's LIST_TIMES at LIST_FLOOR and over).
    Keys typed in a row and a common item's ceiling are check_alone's.
    """
    try:
        v = float(price)
    except (TypeError, ValueError):
        return None
    if not v > 0:
        return None                                  # a blank or a zero is asked about elsewhere
    try:
        ref = float(library) if library is not None else 0.0
    except (TypeError, ValueError):
        ref = 0.0
    kind, factor = _kind(unit) or ('other', 1)
    if v > PLAUSIBLE_RATE[kind] * factor:
        return {'kind': 'rate', 'limit': PLAUSIBLE_RATE[kind] * factor}
    if ref > 0:
        ratio = v / ref
        return {'kind': 'ratio', 'ref': ref, 'ratio': ratio} if ratio > RATIO or ratio < 1 / RATIO else None
    if kind in OUTLIER_CEILING and v / factor > OUTLIER_CEILING[kind]:
        return {'kind': 'ceiling', 'limit': OUTLIER_CEILING[kind] * factor}
    others = [float(p) for p in peers if isinstance(p, (int, float)) and p > 0]
    if others:
        mid = statistics.median(others)
        if mid > 0 and (v > PEER_TIMES * mid or (v >= LIST_FLOOR and v >= LIST_TIMES * mid)):
            return {'kind': 'peers', 'median': mid, 'ratio': v / mid}
    return None


def check_alone(price, unit='', name='') -> dict | None:
    """What no file or Library price makes right, asked of a price on its own: keys typed in a row ({'kind': 'keyed'}),
    or one of a common item past what it ever costs ({'kind': 'item', 'what', 'limit'}). None otherwise."""
    try:
        v = float(price)
    except (TypeError, ValueError):
        return None
    if not v > 0:
        return None
    if keyed(v):
        return {'kind': 'keyed'}
    return item_ceiling(v, unit, name)
