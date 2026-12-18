"""Recover straight duct suggestions from paired CAD edges and explicit size / service text."""

import itertools
import re
from collections import Counter, defaultdict

from hvac_model import condition_name

_SERVICES = {"SA": "supply_duct", "RA": "return_duct", "EA": "exhaust_duct", "OA": "outside_air_duct"}
_DIM = re.compile(r'([1-9]\d{0,2})(?:[xX×]([1-9]\d{0,2})|"?[Øø])')


def _size(value):
    match = _DIM.fullmatch(str(value).strip().replace(" ", ""))
    if match:
        width, depth = match.groups()
        return (int(width), f"{width}x{depth}" if depth else f'{width}"Ø')


def _label_sizes(pairs, labels, feet):
    # Use the printed size, including depth. Spacing alone cannot determine a size.
    found = defaultdict(set)
    for label in labels:
        parts = label["text"].upper().rsplit(None, 1)
        if len(parts) != 2 or not (size := _size(parts[0])):
            continue
        nearby = []
        for j, (_, system, axis, lo, hi, a, b, width) in enumerate(pairs):
            x, y = label["point"][axis], label["point"][1 - axis]
            if lo < x < hi and max(a - y, y - b) * feet[1 - axis] <= 1.0:
                nearby.append(j)
        for j in nearby:
            _, system, _, _, _, _, _, width = pairs[j]
            good = (
                len(nearby) == 1
                and _SERVICES.get(parts[1]) == system
                and abs(width - size[0]) <= max(0.6, size[0] * 0.05)
            )
            found[j].add(size[1] if good else None)
    return {j: next(iter(options)) for j, options in found.items() if len(options) == 1 and None not in options}


def _fragments(pairs, runs, feet):
    """Require exclusive assignment of each fragment. Reject crossing endpoints or partial overlap."""
    hits = defaultdict(list)
    blocked = set()
    for j, (_, system, axis, lo, hi, a, b, _) in enumerate(pairs):
        margin = 0.1 / feet[axis]
        for k, (_, _, other, start, end, c, d, _) in enumerate(pairs):
            if j != k and axis == other and min(hi, end) > max(lo, start) and min(b, d) > max(a, c):
                blocked.add(j)
        for i, row in enumerate(runs):
            if row["condition"] not in {*_SERVICES.values(), "duct", "flex_duct"}:
                continue
            pts = row["points_norm"]
            for p, q in itertools.pairwise(pts):
                start, end = sorted((p[axis], q[axis]))
                if min(end, hi) <= max(start, lo) or not a <= (p[1 - axis] + q[1 - axis]) / 2 <= b:
                    continue
                if abs(p[1 - axis] - q[1 - axis]) * feet[1 - axis] > (end - start) * feet[axis] * 0.25:
                    continue
                if (
                    len(pts) != 2
                    or min(p[1 - axis], q[1 - axis]) < a
                    or max(p[1 - axis], q[1 - axis]) > b
                    or start < lo - margin
                    or end > hi + margin
                    or row["condition"] not in (system, "duct")
                    or row.get("estimate_checks")
                ):
                    blocked.add(j)
                hits[j].append(i)
    usage = Counter(i for ids in hits.values() for i in ids)
    blocked.update(j for j, ids in hits.items() if any(usage[i] != 1 for i in ids))
    return hits, blocked


def recover(pairs, page, feet, built, stats):
    """Replace a cluster in one operation. No fragment length factors, outlines or material totals survive."""
    labels = page.get("duct_labels", [])
    runs = built["runs"]
    if not pairs or not labels or page.get("truncated"):
        return
    if len(pairs) * (len(pairs) + len(labels) + sum(len(r["points_norm"]) for r in runs)) > 2_000_000:
        stats["truncated"] = True
        return
    sizes = _label_sizes(pairs, labels, feet)
    if not sizes:
        return
    hits, blocked = _fragments(pairs, runs, feet)
    replaced, traces = set(), []
    for j, size in sizes.items():
        layer, system, axis, lo, hi, a, b, width = pairs[j]
        ids = hits[j]
        if j in blocked or any(_size(runs[i].get("size")) != _size(size) for i in ids):
            continue
        mid = (a + b) / 2
        points = [[u, mid] if axis == 0 else [mid, u] for u in (lo, hi)]
        length = round((hi - lo) * feet[axis], 4)
        traces.append(
            {
                "condition": system,
                "condition_name": condition_name(system, size),
                "measure_kind": "linear",
                "points_norm": points,
                "size": size,
                "line_ft": length,
                "label": size + " (check)",
                "review": True,
                "estimate_checks": ["cad_trace"],
                "review_note": f"CAD edge pair · {layer} · {size} · {length:g} ft · verify both ends",
                "cad": {
                    "layer": layer,
                    "system": system,
                    "spacing_in": round(width, 2),
                    "basis": "paired_edges_and_label",
                    "model_fragments": len(ids),
                },
            }
        )
        replaced.update(ids)
    if traces:
        built["runs"] = [row for i, row in enumerate(runs) if i not in replaced] + traces
        stats.update(
            traced=len(traces), replaced=len(replaced), trace_ft=round(sum(r["line_ft"] for r in traces), 2)
        )
