"""Local evidence for HVAC review. Only calibrated labeled edge pairs can replace rigid runs."""

import itertools
import json
import logging
import os
import re
from collections import Counter, defaultdict
from hashlib import sha256
from math import isfinite

from hvac_review import _box, _key, _sources, mark_for_review


def _page(project, sheet, before):
    import store
    from canvas_export import _parse_key

    name, index = _parse_key(sheet)
    files = (store.get_project(project.name) or {}).get("source_files") or []
    entry = next((f for f in files if f.get("name") == name), {})
    digest = (entry.get("cad") or {}).get("blocks_sha256")
    original = entry.get("orig_sha256")
    if (entry.get("cad") or {}).get("blocks_omitted"):
        raise ValueError("CAD metadata exceeds limit")
    if not digest:
        return {}
    if (
        before.get("source_hash") != entry.get("sha256")
        or before.get("page") != index
        or before.get("rotation")
        or not all(re.fullmatch("[a-f0-9]{64}", str(h)) for h in (original, digest))
    ):
        raise ValueError("CAD source has changed")
    path = project / ".cad" / f"{original}-{digest}.json"
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("CAD metadata exceeds limit")
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError("CAD metadata has changed")
    payload = json.loads(data)
    if payload["version"] != 1:
        raise ValueError("Unknown CAD metadata")
    return payload["pages"][index]


def _issue(review, box, label, reason, **detail):
    review["issues"].append({"kind": "cad", "box": box, "mark": label, "reason": reason, **detail})


def _hold(row, reason):
    checks = row.setdefault("estimate_checks", [])
    if "cad_conflict" not in checks:
        checks.append("cad_conflict")
    mark_for_review(row, reason)


def _cfm(value):
    match = re.fullmatch(r"([0-9]+(?:\.\d+)?)\s*(?:CFM)?", str(value).strip(), re.IGNORECASE)
    if match and 0 < (n := float(match[1])) < 1e7:
        return n


def _fields(block):
    aliases = {
        "tag": {"TAG", "DEVICETAG", "EQUIPMENTTAG", "MARK", "UNITNO", "EQUIPTAG"},
        "cfm": {"CFM", "SCHEDULECFM", "AIRFLOWCFM"},
        "symbol": {"SYMBOL", "LEGENDCODE"},
    }
    values = defaultdict(set)
    for attr in block["attributes"]:
        for name, keys in aliases.items():
            if _key(attr["key"]) in keys:
                value = attr["value"].strip()
                if name == "cfm":
                    value = _cfm(value)
                if value and (name == "cfm" or re.fullmatch(r"[\w .:/#-]{1,60}", value)):
                    values[name].add(value)
    return {k: next(iter(v)) for k, v in values.items() if len(v) == 1}, any(len(v) > 1 for v in values.values())


def _compare(row, cad, schedules, legends):
    problems = []
    tag = _key(cad.get("tag"))
    if tag:
        if row.get("tag") and tag != _key(row["tag"]):
            problems.append("model tag")
        if row.get("schedule") and tag != _key(row["schedule"]["mark"]):
            problems.append("schedule mark")
        choices = schedules.get((row["condition"], tag), [])
        if len(choices) == 1 and not choices[0]["disputed"]:
            cad["schedule_id"] = choices[0]["row_id"]
            flows = {_cfm(v) for k, v in choices[0]["specs"].items() if _key(k) in ("CFM", "AIRFLOWCFM")}
            flows.discard(None)
            if flows and cad.get("cfm") and flows != {cad["cfm"]}:
                problems.append("schedule CFM")
        elif choices:
            problems.append("ambiguous schedule")
    if cad.get("cfm") and row.get("cfm") and row["cfm"] != cad["cfm"]:
        problems.append("model CFM")
    symbol = cad.get("symbol", "").upper()
    choices = legends.get(symbol, [])
    if len(choices) == 1:
        legend = choices[0]
        cad["legend_id"] = legend["id"]
        cad["description"] = str(legend["facts"]["description"])[:120]
        if row.get("legend") and row["legend"]["id"] != legend["id"]:
            problems.append("legend code")
    elif choices:
        problems.append("ambiguous legend")
    return problems


def _devices(built):
    return [r for r in built["markers"] if r["condition"] in ("grille", "equipment")]


def _locations(devices, boxes):
    grid = defaultdict(list)
    for i, row in enumerate(devices):
        x, y = row["center_norm"]
        grid[int(x * 50), int(y * 50)].append(i)
    for x, y, r, b in boxes:
        yield [
            i
            for u in range(int(x * 50), int(r * 50) + 1)
            for v in range(int(y * 50), int(b * 50) + 1)
            for i in grid.get((u, v), ())
            if x <= devices[i]["center_norm"][0] <= r and y <= devices[i]["center_norm"][1] <= b
        ]


def _native(page, built, record, sheet, review, stats):
    blocks = page["blocks"]
    stats.update(blocks=len(blocks), truncated=page["truncated"])
    schedules, _ = _sources(record, sheet)
    conflicts = {c.get("about") for c in record.get("conflicts") or []}
    legends = defaultdict(list)
    for item in (record.get("entities") or {}).values():
        facts = item.get("facts") or {}
        if (
            item.get("kind") == "legend"
            and item.get("status") != "conflict"
            and item["id"] not in conflicts
            and facts.get("code")
            and facts.get("description")
        ):
            legends[str(facts["code"]).strip().upper()].append(item)
    devices = _devices(built)
    candidates = []
    counts = Counter(b["name"] for b in blocks)
    for block in blocks:
        box = block.get("box")
        if not _box(box) or max(box[2] - box[0], box[3] - box[1]) > 0.15:
            continue
        fields, disputed = _fields(block)
        mechanical = re.search(
            r"(?:^|[^A-Z])(?:HVAC|DIFFUSER|GRILLE|AHU|RTU|VAV|FCU|GRD|MECH|EQUIPMENT)(?:[^A-Z]|$)",
            (block["name"] + " " + block["layer"]).upper(),
        )
        known = any((kind, _key(fields.get("tag"))) in schedules for kind in ("equipment", "grille"))
        device = re.search(r"DIFFUSER|GRILLE|AHU|RTU|VAV|FCU|GRD", block["name"], re.IGNORECASE)
        if (mechanical or known) and (fields or disputed or device):
            candidates.append((block, fields, disputed))
    hits = list(_locations(devices, [b["box"] for b, _, _ in candidates]))
    reverse = Counter(i for ids in hits for i in ids)
    for (block, fields, disputed), ids in zip(candidates, hits):
        label = fields.get("tag") or block["name"]
        if len(ids) != 1 or reverse[ids[0]] != 1 or disputed:
            for i in ids:
                _hold(devices[i], "Check overlapping CAD evidence for " + label)
            _issue(review, block["box"], label, "ambiguous_location" if ids else "no_device")
            stats["ambiguous" if ids else "unmatched"] += 1
            continue
        row = devices[ids[0]]
        cad = {k: block[k] for k in ("name", "instance", "handle", "layer", "rotation", "point")}
        cad.update(fields, occurrences=counts[block["name"]])
        row["cad"] = cad
        stats["paired"] += 1
        problems = _compare(row, cad, schedules, legends)
        stats["schedules"] += int("schedule_id" in cad)
        stats["legends"] += int("legend_id" in cad)
        note = "CAD " + label + (f" · {cad['cfm']:g} CFM" if cad.get("cfm") else "")
        if problems:
            _hold(row, note + " · Check " + ", ".join(problems))
            _issue(review, block["box"], note, "cad_conflict", checks=problems)
            stats["conflicts"] += 1
        else:
            row["review_note"] = " · ".join(filter(None, (row.get("review_note"), note)))


SYSTEMS = {
    "SA": "supply_duct",
    "SUPPLY": "supply_duct",
    "RETURN": "return_duct",
    "RA": "return_duct",
    "EA": "exhaust_duct",
    "EXHAUST": "exhaust_duct",
    "OA": "outside_air_duct",
}


def _system(layer):
    tokens = re.findall("[A-Z0-9]+", layer.upper())
    names = {SYSTEMS[t] for t in tokens if t in SYSTEMS}
    if (
        len(names) == 1
        and set(tokens) & {"M", "MECH", "HVAC", "DUCT"}
        and not set(tokens) & {"TEXT", "ANNO", "DIMS", "SYMBOLS", "PIPE", "PIPING", "DEMO"}
    ):
        return names.pop()


def _vectors(vectors, feet, stats, *, angled=None):
    """Index small connected figures by translation and parallel edges by layer."""
    layers = vectors["layer_names"]
    stats["layers"] = len(layers)
    systems = [_system(name) for name in layers]
    segments = vectors["segs"]
    walls, graph = defaultdict(list), defaultdict(set)
    for i, lid in enumerate(vectors["seg_layers"]):
        x, y, r, b = segments[i * 4 : i * 4 + 4]
        if not (0 <= min(x, y, r, b) and max(x, y, r, b) <= 1):
            continue
        if lid >= 0 and systems[lid] and feet:
            if angled is not None and min(abs(x - r), abs(y - b)) >= 0.00001:
                p, q = complex(x * feet[0], y * feet[1]), complex(r * feet[0], b * feet[1])
                if abs(p - q) >= 2:
                    angled[layers[lid], systems[lid]].append((p, q))
            for axis, start, end, a, z in ((0, x, r, y, b), (1, y, b, x, r)):
                if abs(a - z) < 0.00001 and abs(end - start) * feet[axis] >= 2:
                    walls[lid, axis, round(min(start, end), 5), round(max(start, end), 5)].append(
                        (a, min(start, end), max(start, end))
                    )
        if max(abs(x - r), abs(y - b)) <= 0.08 and len(graph) < 100000:
            a = (lid, round(x * 100000), round(y * 100000))
            z = (lid, round(r * 100000), round(b * 100000))
            if a != z:
                graph[a].add(z)
                graph[z].add(a)
    stats["vector_limit"] = len(graph) >= 100000
    if stats["vector_limit"]:
        graph.clear()  # never infer repeats from a truncated graph
    figures = defaultdict(list)
    while graph:
        start = next(iter(graph))
        stack, edges = [start], []
        while stack:
            a = stack.pop()
            for z in graph.pop(a, ()):
                if z in graph:
                    stack.append(z)
                    if len(edges) <= 48:
                        edges.append(tuple(sorted((a[1:], z[1:]))))
        if not 6 <= len(edges) <= 48:
            continue
        xs, ys = zip(*(pt for edge in edges for pt in edge))
        x, y, r, b = min(xs), min(ys), max(xs), max(ys)
        if min(r - x, b - y) < 150 or max(r - x, b - y) > 8000:
            continue
        # Absolute size, handedness and layer remain part of the key.
        signature = tuple(
            sorted(tuple((round((u - x) / 10), round((v - y) / 10)) for u, v in edge) for edge in edges)
        )
        figures[start[0], signature].append([p / 100000 for p in (x, y, r, b)])
    pairs = []
    for (lid, axis, start, end), offsets in walls.items():
        # Several parallel branches may have identical extents. Accept only
        # isolated pairs, never choose between competing lines on this layer.
        edges = sorted(offsets)
        positions = [edge[0] for edge in edges]
        scale = feet[1 - axis] * 12
        for i, (a, z) in enumerate(itertools.pairwise(positions)):
            width = (z - a) * scale
            if not (3 <= width <= 96 and (end - start) * feet[axis] * 12 > 2 * width):
                continue
            if (i and (a - positions[i - 1]) * scale <= 96) or (
                i + 2 < len(positions) and (positions[i + 2] - z) * scale <= 96
            ):
                continue
            lo = (edges[i][1] + edges[i + 1][1]) / 2
            hi = (edges[i][2] + edges[i + 1][2]) / 2
            pairs.append((layers[lid], systems[lid], axis, lo, hi, a, z, width))
    return figures, pairs


def _symbols(figures, layers, built, review, stats):
    devices = _devices(built)
    for (lid, _), boxes in figures.items():
        if len(boxes) < 2:
            continue
        hits = list(_locations(devices, boxes))
        # Require independent detector support at two distinct locations.
        if len({ids[0] for ids in hits if len(ids) == 1}) < 2:
            continue
        stats["repeated_figures"] += len(boxes)
        label = layers[lid] if lid >= 0 else "PDF"
        for box, ids in zip(boxes, hits):
            if len(ids) == 1:
                devices[ids[0]].setdefault("cad", {})["vector"] = {"layer": label, "occurrences": len(boxes)}
            else:
                _issue(review, box, label, "ambiguous_location" if ids else "no_device")
                stats["ambiguous" if ids else "unmatched"] += 1
                for i in ids:
                    _hold(devices[i], "Several devices on one repeated PDF figure")


def _ducts(pairs, built, feet, review, stats):
    from bisect import bisect_left, bisect_right

    centers = [[], []]
    for i, row in enumerate(built["runs"]):
        if row["condition"] not in {*SYSTEMS.values(), "duct"}:
            continue
        if (row.get("cad") or {}).get("basis") == "paired_edges_and_label":
            p, q = row["points_norm"]
            if p[0] != q[0] and p[1] != q[1]:
                continue
        pts = row["points_norm"]
        if len(pts) != 2:
            continue
        for axis in (0, 1):
            p, q = pts
            if abs(p[1 - axis] - q[1 - axis]) * feet[1 - axis] < 0.25 and abs(p[axis] - q[axis]) * feet[axis] > 1:
                centers[axis].append(((p[1 - axis] + q[1 - axis]) / 2, i))
    for group in centers:
        group.sort()
    nearby = defaultdict(list)
    for layer, system, axis, start, end, a, z, width in pairs:
        mid = (a + z) / 2
        band = (z - a) * 0.25
        group = centers[axis]
        lo = bisect_left(group, (mid - band,))
        hi = bisect_right(group, (mid + band, len(built["runs"])))
        spans = []
        for _, i in group[lo:hi]:
            l, r = sorted(pt[axis] for pt in built["runs"][i]["points_norm"])
            overlap = min(end, r) - max(start, l)
            if overlap >= 0.8 * (r - l):
                nearby[i].append((layer, system, width))
                spans.append((max(start, l), min(end, r)))
        # Show long uncovered portions as locations only. These can include
        # fittings, gaps or non-duct linework. Never sum these into the BOM.
        cursor = start
        for l, r in sorted(spans) + [(end, end)]:
            if (l - cursor) * feet[axis] >= 5:
                box = [cursor, a, l, z] if axis == 0 else [a, cursor, z, l]
                _issue(
                    review,
                    box,
                    layer,
                    "cad_gap",
                    spacing_in=round(width, 1),
                    span_ft=round((l - cursor) * feet[axis], 1),
                )
                stats["duct_gaps"] += 1
            cursor = max(cursor, r)
    for i, matches in nearby.items():
        if len(matches) != 1:
            stats["competing_pairs"] += 1
            continue
        row = built["runs"][i]
        layer, system, width = matches[0]
        if (row.get("cad") or {}).get("basis") == "paired_edges_and_label":
            stats["ducts"] += 1
            continue
        row["cad"] = {"layer": layer, "system": system, "spacing_in": round(width, 2)}
        stats["ducts"] += 1
        size = re.match(r'^(\d+(?:\.\d+)?)(?:\s*["ØøxX×]|$)', row.get("size") or "")
        note = f"CAD {layer} · {width:.1f} in between lines"
        if row["condition"] not in (system, "duct") or (
            size and abs(float(size[1]) - width) > max(1, width * 0.1)
        ):
            _hold(row, "Check duct system or width · " + note)
            p, q = row["points_norm"]
            box = [max(0, min(p[k], q[k]) - 0.002) for k in (0, 1)]
            box += [min(1, max(p[k], q[k]) + 0.002) for k in (0, 1)]
            _issue(review, box, note, "cad_duct")
            stats["conflicts"] += 1
        else:
            row["review_note"] = " · ".join(filter(None, (row.get("review_note"), note)))


def enrich(project, sheet, before, built, review, record):
    """Called after the job snapshot check. The index may be absent or out of date."""
    import sheet_image

    stats = Counter()
    try:
        page = _page(project, sheet, before)
    except (OSError, IndexError, KeyError, TypeError, ValueError):
        stats["native_unavailable"] = True
        page = {}
    if page:
        _native(page, built, record, sheet, review, stats)
    dims = before.get("dims") or {}
    feet = [float(dims.get(k) or 0) * (before.get("upp") or 0) for k in ("w", "h")]
    if not all(isfinite(n) and n > 0 for n in feet):
        feet = None
    try:
        vectors = sheet_image._page_vectors(project / "source", sheet, image_frac=False)
        angled = defaultdict(list) if page.get("duct_labels") else None
        figures, pairs = _vectors(vectors, feet, stats, angled=angled)
        if not (stats["paired"] or stats["unmatched"] or stats["ambiguous"]):
            _symbols(figures, vectors["layer_names"], built, review, stats)
        if feet:
            scale = before.get("calibration") or {}
            # the end-to-end CAD trace (hvac_trace.recover) is off for release: it drops common duct labels, mitered
            # elbows and taps, and can add a run the model never returned. OTP_HVAC_TRACE_RECOVER=1 turns it back on.
            if (os.environ.get("OTP_HVAC_TRACE_RECOVER") == "1" and scale.get("support") == "uniform_sheet"
                    and scale.get("confirmation") == "confirmed"):
                import hvac_trace

                oblique = hvac_trace.oblique(angled, stats) if angled else []
                hvac_trace.recover(pairs, page, feet, built, stats, angled=oblique)
                stats["ducts"] += stats["diagonal"]
            _ducts(pairs, built, feet, review, stats)
    except Exception:
        logging.getLogger(__name__).warning("HVAC vector evidence unavailable", exc_info=True)
        stats["vectors_unavailable"] = True
    review["cad"] = dict(stats)
