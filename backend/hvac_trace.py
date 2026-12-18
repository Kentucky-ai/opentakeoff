"""Recover straight duct suggestions from paired CAD edges and explicit size / service text."""

import itertools
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from hvac_model import condition_name

_SERVICES = {"SA": "supply_duct", "RA": "return_duct", "EA": "exhaust_duct", "OA": "outside_air_duct"}
_DIM = re.compile(r'([1-9]\d{0,2})(?:[xX×]([1-9]\d{0,2})|"?[Øø])')


def _size(value):
    match = _DIM.fullmatch(str(value).strip().replace(" ", ""))
    if match:
        width, depth = match.groups()
        return (int(width), f"{width}x{depth}" if depth else f'{width}"Ø')


@dataclass(frozen=True)
class _Span:
    """A calibrated centerline in feet. The local x-axis runs from start to end."""

    layer: str
    system: str
    start: complex
    end: complex
    width: float  # inches

    @property
    def length(self):
        return abs(self.end - self.start)

    def project(self, point):
        return (point - self.start) * self.length / (self.end - self.start)

    def overlaps(self, other):
        a, b = self.project(other.start), self.project(other.end)
        return (
            abs(a.imag - b.imag) <= 0.02
            and abs(a.imag) < (self.width + other.width) / 24
            and min(self.length, max(a.real, b.real)) - max(0, min(a.real, b.real)) > 0.01
        )


def _point(pos, feet):
    return complex(pos[0] * feet[0], pos[1] * feet[1])


def _axis_span(pair, feet):
    layer, system, axis, lo, hi, a, b, width = pair
    mid = (a + b) / 2

    def position(t):
        return _point((t, mid) if axis == 0 else (mid, t), feet)

    return _Span(layer, system, position(lo), position(hi), width)


def oblique(edges, stats):
    """Find reciprocal parallel edges with matching ends in physical coordinates."""
    result = []
    # Abort the optional search on a dense layer rather than trusting a partial pairing.
    if sum(len(group) ** 2 for group in edges.values()) > 2_000_000:
        stats["truncated"] = True
        return []
    for (layer, system), group in edges.items():
        count = Counter()
        candidates = []
        for i, (a, b) in enumerate(group):
            length = abs(b - a)
            unit = (b - a) / length
            for j in range(i + 1, len(group)):
                c, d = group[j]
                if abs(c - a) > abs(d - a):
                    c, d = d, c
                # The two cross sections must be normal to the run and agree in width.
                left, right = (c - a) / unit, (d - b) / unit
                if max(abs(left.real), abs(right.real), abs(left.imag - right.imag)) > 0.01:
                    continue
                width = abs((left.imag + right.imag) * 6)
                if width > 96:
                    continue
                count.update((i, j))
                if width >= 3 and length * 12 > 2 * width:
                    candidates.append((i, j, _Span(layer, system, (a + c) / 2, (b + d) / 2, width)))
        result.extend(span for i, j, span in candidates if count[i] == count[j] == 1)
    return result


def _label_sizes(spans, labels, feet):
    found = defaultdict(set)
    for label in labels:
        parts = label["text"].upper().rsplit(None, 1)
        if len(parts) != 2 or not (size := _size(parts[0])):
            continue
        nearby = []
        for j, span in enumerate(spans):
            local = span.project(_point(label["point"], feet))
            if 0 < local.real < span.length and abs(local.imag) <= span.width / 24 + 1:
                nearby.append(j)
        for j in nearby:
            span = spans[j]
            good = (
                len(nearby) == 1
                and _SERVICES.get(parts[1]) == span.system
                and abs(span.width - size[0]) <= max(0.6, size[0] * 0.05)
            )
            found[j].add(size[1] if good else None)
    return {j: next(iter(options)) for j, options in found.items() if len(options) == 1 and None not in options}


def _fragments(spans, runs, feet):
    """Require exclusive assignment of each fragment. Reject crossing endpoints or partial overlap."""
    hits = defaultdict(list)
    blocked = set()
    for j, span in enumerate(spans):
        if any(k != j and span.overlaps(other) for k, other in enumerate(spans)):
            blocked.add(j)
        for i, row in enumerate(runs):
            if row["condition"] not in {*_SERVICES.values(), "duct", "flex_duct"}:
                continue
            pts = row["points_norm"]
            for p, q in itertools.pairwise(span.project(_point(pt, feet)) for pt in pts):
                start, end = sorted((p.real, q.real))
                if min(end, span.length) <= max(start, 0) or abs((p.imag + q.imag) / 2) > span.width / 24:
                    continue
                if abs(p.imag - q.imag) > (end - start) * 0.25:
                    continue
                if (
                    len(pts) != 2
                    or max(abs(p.imag), abs(q.imag)) > span.width / 24
                    or start < -0.1
                    or end > span.length + 0.1
                    or row["condition"] not in (span.system, "duct")
                    or row.get("estimate_checks")
                ):
                    blocked.add(j)
                hits[j].append(i)
    usage = Counter(i for ids in hits.values() for i in ids)
    blocked.update(j for j, ids in hits.items() if any(usage[i] != 1 for i in ids))
    return hits, blocked


def recover(pairs, page, feet, built, stats, *, angled=()):
    """Replace a cluster in one operation. No fragment length factors, outlines or material totals survive."""
    labels = page.get("duct_labels", [])
    runs = built["runs"]
    spans = [_axis_span(pair, feet) for pair in pairs] + list(angled)
    if not spans or not labels or page.get("truncated"):
        return
    if len(spans) * (len(spans) + len(labels) + sum(len(r["points_norm"]) for r in runs)) > 2_000_000:
        stats["truncated"] = True
        return
    sizes = _label_sizes(spans, labels, feet)
    if not sizes:
        return
    hits, blocked = _fragments(spans, runs, feet)
    replaced, traces = set(), []
    for j, size in sizes.items():
        span = spans[j]
        layer, system, width = span.layer, span.system, span.width
        ids = hits[j]
        if j in blocked or any(_size(runs[i].get("size")) != _size(size) for i in ids):
            continue
        points = [[p.real / feet[0], p.imag / feet[1]] for p in (span.start, span.end)]
        length = round(span.length, 4)
        if j >= len(pairs):
            stats["diagonal"] += 1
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
