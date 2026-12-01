"""Bounded observations about selected, source-bound area candidates, never scope approval."""
from __future__ import annotations

import math
import time

from fastapi import HTTPException
from shapely import affinity
from shapely.errors import GEOSException
from shapely.geometry import Polygon
from shapely.ops import unary_union

from agent_runtime import candidates
from agent_runtime.receipts import digest

MAX_CANDIDATES = 50
MAX_VERTICES = 20000
MAX_FINDINGS = 20
MAX_COMPARISONS = 8
MAX_REGIONS = 3
MAX_COMPARISON_REGIONS = 8
FINDING_KINDS = ("uncovered", "outside_scope", "possible_wall_overlap", "suspected_sliver", "overlap")


def bound_records(project_id, ann, ids, owner, role):
    if not 1 <= len(ids) <= MAX_CANDIDATES or len(set(ids)) != len(ids):
        raise HTTPException(422, "Select 1-50 distinct candidate IDs")
    rows = [candidates.fetch(project_id, ann, cid, owner) for cid in ids]
    dep = rows[0]["dependencies"]
    if any(r["measure_role"] != role or r["dependencies"] != dep for r in rows):
        raise HTTPException(422, f"Select {role} candidates from the same sheet, source and calibration")
    frames = [measurement_frame(row) for row in rows]
    if any(frame != frames[0] for frame in frames):
        raise HTTPException(422, "Select candidates within one confirmed calibration frame/region")
    if sum(len(r["geometry"]) + sum(map(len, r.get("holes") or [])) for r in rows) > MAX_VERTICES:
        raise HTTPException(422, "Geometry exceeds the diagnostic vertex budget; select fewer candidates")
    fx, fy = dep["dims"]["w"] * frames[0]["units_per_px_x"], dep["dims"]["h"] * frames[0]["units_per_px_y"]
    return rows, fx, fy


def measurement_frame(row):
    from agent_runtime.calibration import frame
    return frame(row["dependencies"], {"measure_role":row["measure_role"], "verts_norm":row["geometry"],
        **({"verts_norm_holes":row["holes"]} if row.get("holes") else {})})


def area_records(project_id, ann, ids, owner):
    rows, fx, fy = bound_records(project_id, ann, ids, owner, "floor_area")
    polygons = []
    for r in rows:
        candidates._geometry(r["geometry"], "floor_area")
        if r.get("holes"):
            candidates._holes(r["geometry"], r["holes"])
        polygons.append(affinity.scale(Polygon(r["geometry"], r.get("holes")), fx, fy, origin=(0, 0)))
    return rows, polygons, fx, fy


def location(geometry, fx, fy):
    x0, y0, x1, y1 = geometry.bounds
    p = geometry.representative_point()
    return {"bbox_norm": [x0 / fx, y0 / fy, x1 / fx, y1 / fy], "at_norm": [p.x / fx, p.y / fy]}


def page_coordinates(rows, fx, fy):
    """Convert derived feet to page fractions, preserving unchanged source vertices exactly.

    Multiplying by a scale and dividing by it can shift a double by one ULP.
    Preserve exact source matches so a no-op repair cannot evade duplicate
    checks. New intersections retain their full computed precision; no snapping.
    """
    originals = {(x * fx, y * fy): (x, y) for row in rows
        for ring in [row["geometry"], *(row.get("holes") or [])] for x, y in ring}
    return lambda coords: [list(originals.get((x, y), (x / fx, y / fy))) for x, y in coords]


def region_summary(geometry, fx, fy, limit=MAX_REGIONS):
    """Locate separate positive-area regions without returning their vertices."""
    if geometry.area <= 1e-9:
        return None
    parts, pending = [], [geometry]
    while pending:
        part = pending.pop()
        if part.geom_type == "Polygon" and part.area > 1e-9:
            parts.append(part)
        elif hasattr(part, "geoms"):
            pending.extend(part.geoms)
    parts.sort(key=lambda part: (-part.area, part.bounds))
    selected = parts[:limit]
    return {"area_sf": round(geometry.area, 6), **location(geometry, fx, fy),
            "region_count": len(parts),
            "regions": [{"area_sf": round(part.area, 6), **location(part, fx, fy)} for part in selected],
            "omitted_region_count": len(parts) - len(selected),
            "omitted_area_sf": round(sum(part.area for part in parts[limit:]), 6)}


def source_wall_strips(project_id, dep, region, fx, fy):
    """Conservative painted-strip evidence, not a complete or semantic wall model."""
    import sheet_image
    import store
    from wall_fills import has_visible_fill
    try:
        ink = sheet_image.extract_sheet_ink(store.PROJECTS_DIR / project_id / "source", dep["sheet_id"])
    except (OSError, ValueError, IndexError) as error:
        raise HTTPException(409, "Candidate source unavailable during diagnostics; reanalyze") from error
    if len(ink.get("flags") or []) > 100000:
        return None, {"status": "segment_budget", "strip_count": 0}
    segments = ink["segs"]
    x0, y0, x1, y1 = region.bounds
    strips, vertices = [], 0
    deadline = time.monotonic() + 1
    for path in ink.get("subpaths") or []:
        if time.monotonic() > deadline:
            return None, {"status": "time_budget", "strip_count": 0}
        if not has_visible_fill(path):
            continue
        px0, py0, px1, py1 = path["x0"]*fx, path["y0"]*fy, path["x1"]*fx, path["y1"]*fy
        if px1 < x0 or px0 > x1 or py1 < y0 or py0 > y1:
            continue
        width, length = sorted((px1-px0, py1-py0))
        if not (.15 <= width <= 2 and length >= max(3, 4*width)):
            continue
        start, end = path["i0"], path["i1"]
        vertices += end-start
        if vertices > MAX_VERTICES:
            return None, {"status": "vertex_budget", "strip_count": 0}
        # Compound paths need their actual PDF fill rule; never flatten them.
        if any(abs(segments[i*4]-segments[(i-1)*4+2]) +
               abs(segments[i*4+1]-segments[(i-1)*4+3]) > 2e-6 for i in range(start+1,end)):
            continue
        points = [(segments[i*4]*fx, segments[i*4+1]*fy) for i in range(start,end)]
        if len(points) < 3:
            continue
        polygon = Polygon(points)
        if polygon.is_valid and polygon.area >= .8*width*length:
            strips.append(polygon)
    return unary_union(strips), {"status": "checked", "strip_count": len(strips)}


def inspect(project_id, ann, candidate_id, owner, compare_ids=(), scope_id=None):
    ids = [candidate_id, *compare_ids]
    if scope_id and scope_id in ids:
        raise HTTPException(422, "Scope candidate must be separate from the candidates being checked")
    all_ids = [*ids, *([scope_id] if scope_id else [])]
    rows, polygons, fx, fy = area_records(project_id, ann, all_ids, owner)
    dep = rows[0]["dependencies"]
    scope = polygons.pop() if scope_id else None
    comparisons, summaries = [], []
    buckets = {kind: [] for kind in FINDING_KINDS}
    counts = dict.fromkeys(FINDING_KINDS, 0)
    remaining_regions = MAX_COMPARISON_REGIONS
    deadline = time.monotonic() + 3

    def add(kind, geom, refs, **extra):
        counts[kind] += 1
        # Retain only the largest findings in each category. A dense set of
        # alternative-room overlaps must not hide every scope or wall finding.
        bucket = buckets[kind]
        key = (-geom.area, tuple(refs), geom.bounds)
        if len(bucket) < MAX_FINDINGS or key < bucket[-1][0]:
            bucket.append((key, {"kind": kind, "candidate_ids": refs,
                                 "area_sf": round(geom.area, 6), **location(geom, fx, fy), **extra}))
            bucket.sort(key=lambda item: item[0])
            del bucket[MAX_FINDINGS:]

    def difference_summary(geometry):
        nonlocal remaining_regions
        summary = region_summary(geometry, fx, fy, min(MAX_REGIONS, remaining_regions))
        if summary:
            remaining_regions -= len(summary["regions"])
        return summary

    try:
        for i, a in enumerate(polygons):
            if time.monotonic() > deadline:
                raise HTTPException(422, "Diagnostic time budget exceeded; select fewer candidates")
            width = 2 * a.area / a.length
            summaries.append({"candidate_id": ids[i], "area_sf": round(a.area, 6),
                              "perimeter_ft": round(a.length, 6), "hole_count": len(a.interiors),
                              "possible_wall_overlap_sf": None})
            if a.area < 1 or width < .25:
                add("suspected_sliver", a, [ids[i]], effective_width_ft=round(width, 6))
            for j in range(i + 1, len(polygons)):
                overlap = a.intersection(polygons[j])
                if overlap.area > 1e-9:
                    add("overlap", overlap, [ids[i], ids[j]])
                if i == 0 and j <= MAX_COMPARISONS:
                    other = polygons[j]
                    comparisons.append({"candidate_id": ids[j], "shared_area_sf": round(overlap.area, 6),
                        "intersection_over_union": round(overlap.area / (a.area + other.area - overlap.area), 6),
                        "target_only": difference_summary(a.difference(other)),
                        "compared_only": difference_summary(other.difference(a))})
        covered = unary_union(polygons)
        uncovered = scope.difference(covered) if scope is not None else None
        outside = covered.difference(scope) if scope is not None else None
        for kind, geometry in (("uncovered", uncovered), ("outside_scope", outside)):
            if geometry is not None and not geometry.is_empty and geometry.area > 1e-9:
                parts = list(geometry.geoms) if hasattr(geometry, "geoms") else [geometry]
                for part in parts:
                    if part.area > 1e-9:
                        # The full selected set is already listed once at the top.
                        # Repeating it on every gap can swamp the model's result budget.
                        add(kind, part, [scope_id])
        walls, wall_check = source_wall_strips(project_id, dep, covered, fx, fy)
        if walls is not None:
            for summary, cid, polygon in zip(summaries, ids, polygons):
                overlap = polygon.intersection(walls)
                summary["possible_wall_overlap_sf"] = round(overlap.area, 6)
                parts = list(overlap.geoms) if hasattr(overlap, "geoms") else [overlap]
                for part in parts:
                    if part.area > .25:
                        add("possible_wall_overlap", part, [cid])
    except GEOSException as error:
        raise HTTPException(422, "Geometry could not be compared; no geometry was repaired") from error
    findings = []
    for i in range(MAX_FINDINGS):
        for kind in FINDING_KINDS:
            if i < len(buckets[kind]) and len(findings) < MAX_FINDINGS:
                findings.append(buckets[kind][i][1])
    omitted = {kind: count - sum(f["kind"] == kind for f in findings) for kind, count in counts.items()}
    total = sum(counts.values())
    return {"version": 1, "sheet_id": dep["sheet_id"], "source_hash": dep["source_hash"],
            "dependency_hash": digest(dep), "candidate_ids": ids, "scope_candidate_id": scope_id,
            "candidate_summaries": summaries, "comparisons": comparisons,
            "comparison_count": len(compare_ids), "comparisons_truncated": len(compare_ids) > MAX_COMPARISONS,
            "findings": findings, "finding_count": total, "truncated": total > len(findings),
            "finding_counts": counts, "omitted_finding_counts": omitted,
            "covered_area_sf": round(scope.intersection(covered).area if scope is not None else covered.area, 6),
            "uncovered_area_sf": round(uncovered.area, 6) if uncovered is not None else None,
            "outside_scope_area_sf": round(outside.area, 6) if outside is not None else None,
            "scope_area_sf": round(scope.area, 6) if scope is not None else None,
            "coverage": "explicit_scope_candidate" if scope_id else "selected_candidates_only",
            "source_wall_check": {**wall_check, "note": "Only simple, solid, elongated painted strips are checked; observed white masks and transparent fills are excluded. These may be walls or other ink; inspect the source. Missing findings do not establish wall clearance."},
            "semantic_verification": "not_graded", "completion_allowed": False,
            "note": "Comparisons describe the target versus the first eight comparison IDs, not preferred candidates. Region details share a budget of eight across comparisons; omitted counts and SF remain explicit. Overall bboxes may include unchanged space between separate regions. Findings alternate categories, largest first within each; inspect fewer candidates to recover omitted findings. No repair is automatic. Uncovered area is only within the explicit scope candidate and this selected set; recompute after repairs."}
