"""Clip an immutable run by source-bound areas without losing path multiplicity."""
import copy
import time

from fastapi import HTTPException
from shapely import affinity
from shapely.errors import GEOSException
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from agent_runtime import candidates
from agent_runtime.geometry_diagnostics import area_records, bound_records, location, page_coordinates, measurement_frame, MAX_VERTICES
from agent_runtime.linear_diagnostics import MAX_LINEAR_VERTICES, parts
from agent_runtime.receipts import digest


def _clip_path(line, area, op, deadline):
    """GEOS set operations node/deduplicate whole lines; clip each ordered segment instead."""
    kept, removed = [], []
    can_extend = False
    for start, end in zip(line.coords, list(line.coords)[1:]):
        if time.monotonic() > deadline:
            raise HTTPException(422, "Linear repair time budget exceeded; use a shorter run")
        segment = LineString([start, end])
        result = segment.intersection(area) if op == "intersection" else segment.difference(area)
        intervals = []
        for part in parts(result, "LineString"):
            if part.length <= 0:
                continue
            coords = list(part.coords)
            first, last = segment.project(Point(coords[0])), segment.project(Point(coords[-1]))
            if last < first:
                coords.reverse()
                first, last = last, first
            intervals.append((first, last, coords))
        intervals.sort(key=lambda item: item[0])
        for first, last, coords in intervals:
            # Exact shared endpoints only. Removed travel always breaks a run,
            # even if the original path later returns to that same location.
            if can_extend and first == 0 and kept[-1][-1] == coords[0]:
                kept[-1].extend(coords[1:])
            else:
                kept.append(coords)
            can_extend = last == segment.length
        if not intervals or intervals[-1][1] != segment.length:
            can_extend = False
        # Preserve traversal multiplicity in the removed quantities as well.
        removed.extend(p for p in parts(segment.difference(result), "LineString") if p.length > 0)
        if len(kept) > 50:
            raise HTTPException(422, "Linear repair creates more than 50 runs; refine the selection")
    return kept, removed


def _removed_summary(lines, fx, fy):
    if not lines:
        return None
    ordered = sorted(lines, key=lambda line: (-line.length, line.bounds))
    return {"length_ft": round(sum(line.length for line in lines), 6), "segment_count": len(lines),
        "segments": [{"length_ft": round(line.length, 6), **location(line, fx, fy)} for line in ordered[:3]],
        "omitted_segment_count": max(0, len(lines)-3),
        "omitted_length_ft": round(sum(line.length for line in ordered[3:]), 6)}


def _scope_length(runs, scope, inside):
    # Whole-LineString set operations erase repeated travel. Quantities here
    # follow the saved path, including multiple passes over the same segment.
    return sum((segment.intersection(scope) if inside else segment.difference(scope)).length
        for run in runs for segment in (LineString([a,b]) for a,b in zip(run.coords, list(run.coords)[1:])))


def _straight_legs(line):
    legs = []
    for a,b in zip(line.coords, list(line.coords)[1:]):
        if legs:
            p,q=legs[-1]
            ux,uy=q[0]-p[0],q[1]-p[1]
            vx,vy=b[0]-a[0],b[1]-a[1]
            if ux*vy-uy*vx == 0 and ux*vx+uy*vy > 0:
                legs[-1][1]=b
                continue
        legs.append([a,b])
    if len(legs)>50:
        raise HTTPException(422, "Split creates more than 50 straight legs; trace a shorter source run")
    return legs


def combine(project_id, ann, ids, op, owner, metrics, gap_ft, scope_id):
    if op == "union" or gap_ft:
        raise HTTPException(422, "Linear repair supports intersection or difference with area candidates; no gap closure")
    if len(ids) + bool(scope_id) > 50:
        raise HTTPException(422, "Select at most 50 candidates including the separate scope")
    rows, fx, fy = bound_records(project_id, ann, ids[:1], owner, "linear")
    area_ids = [*ids[1:], *([scope_id] if scope_id else [])]
    area_rows, polygons = [], []
    if area_ids:
        area_rows, polygons, _, _ = area_records(project_id, ann, area_ids, owner)
    dep = rows[0]["dependencies"]
    if area_rows and (area_rows[0]["dependencies"] != dep or measurement_frame(area_rows[0]) != measurement_frame(rows[0])):
        raise HTTPException(422, "Clipping areas must have the same sheet, source and calibration as the run")
    if len(rows[0]["geometry"]) > MAX_LINEAR_VERTICES or sum(
            len(row["geometry"]) + sum(map(len, row.get("holes") or [])) for row in [*rows, *area_rows]) > MAX_VERTICES:
        raise HTTPException(422, "Linear repair exceeds the 1000-run/20000-total vertex budget")
    line = affinity.scale(LineString(candidates._geometry(rows[0]["geometry"], "linear")), fx, fy, origin=(0, 0))
    scope_area = polygons.pop() if scope_id else None
    deadline = time.monotonic() + 3
    try:
        if op == "split":
            paths, removed = _straight_legs(line), []
        else:
            area = unary_union(polygons) if op == "difference" else polygons[0]
            if op == "intersection":
                for polygon in polygons[1:]:
                    if time.monotonic() > deadline:
                        raise HTTPException(422, "Linear repair time budget exceeded; select fewer areas")
                    area = area.intersection(polygon)
            paths, removed = _clip_path(line, area, op, deadline)
    except GEOSException as error:
        raise HTTPException(422, "Linear clipping failed; refine the source-backed selection") from error
    # Preserve unchanged source vertices exactly and new intersections at full
    # precision. Rounding short cut segments can move or collapse them.
    normalized = page_coordinates([*rows, *area_rows], fx, fy)
    runs = [{"points_norm": normalized(path), "label": f"Leg {i+1}" if op == "split" else "",
             "raster_traced": bool(rows[0].get("raster_traced"))} for i,path in enumerate(paths)]
    staged = copy.deepcopy(ann)
    out = candidates.register(project_id, staged, {"sheet": dep["sheet_id"], "runs": runs, "engine": f"combine:{op}"},
        "combine_candidates", owner, {dep["sheet_id"]: dep}, metrics)
    if out["candidate_count"] != len(paths):
        raise HTTPException(422, "Not every clipped run could be registered; no repair saved")
    if candidates.snapshot(project_id, dep["sheet_id"], staged) != dep:
        raise HTTPException(409, "Source or calibration changed during linear repair; reanalyze")
    results = [row for row in staged[candidates.KEY].values() if row["analysis_id"] == out["analysis_id"]]
    after = [affinity.scale(LineString(row["geometry"]), fx, fy, origin=(0, 0)) for row in results]
    after_length = sum(run.length for run in after)
    effect = {"op": op, "source_candidate_ids": ids, "result_candidate_ids": [row["candidate_id"] for row in results],
        "source_hash": dep["source_hash"], "dependency_hash": digest(dep),
        "before_length_ft": round(line.length, 6), "after_length_ft": round(after_length, 6),
        "delta_length_ft": round(after_length-line.length, 6), "removed_length_ft": round(max(0, line.length-after_length), 6),
        "removed": _removed_summary(removed, fx, fy),
        "location": location(unary_union(removed) if removed else line, fx, fy),
        "path_order_preserved": True, "semantic_verification": "not_graded", "completion_allowed": False}
    if scope_area is not None:
        effect["scope_after"] = {"scope_candidate_id": scope_id,
            "within_scope_length_ft": round(_scope_length(after, scope_area, True), 6),
            "outside_scope_length_ft": round(_scope_length(after, scope_area, False), 6),
            "semantic_verification": "not_graded", "completion_allowed": False}
    out.update(op=op, sources=ids, pieces=len(paths), linear_repair=effect,
        note="Lengths follow the original path, including retracing. All positive-length fragments are retained. Area boundaries are included by intersection and removed by difference. Point-only contacts produce no run.")
    out["next"] += " Inspect the new run IDs and source images before proposing. Prior line diagnostics are stale for these results; line clipping does not establish complete construction scope."
    for row in results:
        row["linear_repair"] = copy.deepcopy(effect)
    ann[candidates.KEY] = staged[candidates.KEY]
    return out
