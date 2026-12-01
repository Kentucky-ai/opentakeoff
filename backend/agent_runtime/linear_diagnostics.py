"""Bounded planar observations about source-bound runs; never construction connections."""
import math
import time

from fastapi import HTTPException
from shapely import affinity
from shapely.errors import GEOSException
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from agent_runtime import candidates
from agent_runtime.geometry_diagnostics import area_records, bound_records, location, measurement_frame, MAX_FINDINGS, MAX_VERTICES
from agent_runtime.receipts import digest

MAX_LINEAR_VERTICES = 1000
KINDS = ("parallel_faces", "opening_candidate", "shared_length", "self_intersection", "outside_scope", "endpoint_gap", "crossing", "junction", "short_run")


def parts(geometry, kind):
    pending = [geometry]
    while pending:
        part = pending.pop()
        if part.geom_type == kind:
            yield part
        elif hasattr(part, "geoms"):
            pending.extend(reversed(part.geoms))


def inspect(project_id, ann, candidate_id, owner, compare_ids=(), scope_id=None, near_distance_ft=0, parallel_distance_ft=0, opening_evidence=False, measurement_basis="unspecified"):
    ids = [candidate_id, *compare_ids]
    if len(ids) > 49 or scope_id in ids:
        raise HTTPException(422, "Select at most 49 runs and a separate area scope")
    if isinstance(near_distance_ft, bool) or not math.isfinite(near_distance_ft) or not 0 <= near_distance_ft <= 2:
        raise HTTPException(422, "near_distance_ft must be 0-2 feet")
    if isinstance(parallel_distance_ft,bool) or not math.isfinite(parallel_distance_ft) or not 0<=parallel_distance_ft<=2:
        raise HTTPException(422,'parallel_distance_ft must be 0-2 feet')
    if measurement_basis not in ('unspecified','wall_face','centerline','separate_runs'):
        raise HTTPException(422,'Choose an explicit supported measurement_basis')
    if (parallel_distance_ft or opening_evidence or measurement_basis!='unspecified') and len(ids)>16:
        raise HTTPException(422,'Wall-face/opening diagnostics support at most 16 runs; narrow the selection')
    rows, fx, fy = bound_records(project_id, ann, ids, owner, "linear")
    if sum(len(row["geometry"]) for row in rows) > MAX_LINEAR_VERTICES:
        raise HTTPException(422, "Linear diagnostics exceed 1000 vertices; select fewer or shorter runs")
    dep = rows[0]["dependencies"]
    scope = None
    if scope_id:
        scope_rows, polygons, _, _ = area_records(project_id, ann, [scope_id], owner)
        if scope_rows[0]["dependencies"] != dep or measurement_frame(scope_rows[0]) != measurement_frame(rows[0]):
            raise HTTPException(422, "Area scope must have the same source and calibration as the runs")
        if sum(len(r["geometry"]) for r in rows) + len(scope_rows[0]["geometry"]) + sum(map(len,scope_rows[0].get("holes") or [])) > MAX_VERTICES:
            raise HTTPException(422, "Combined scope geometry exceeds the diagnostic vertex budget")
        scope = polygons[0]
    lines = [affinity.scale(LineString(candidates._geometry(row["geometry"], "linear")), fx, fy, origin=(0, 0)) for row in rows]
    walls,doors,source_evidence=None,[],None
    if parallel_distance_ft or opening_evidence:
        from agent_runtime.wall_diagnostics import source_context
        walls,doors,source_evidence=source_context(project_id,dep,lines,fx,fy,opening_evidence)
    buckets = {kind: [] for kind in KINDS}
    counts = dict.fromkeys(KINDS, 0)
    summaries = []
    deadline = time.monotonic() + 3

    def check_time():
        if time.monotonic() > deadline:
            raise HTTPException(422, "Linear diagnostic time budget exceeded; select fewer runs")

    def add(kind, geometry, refs, **quantities):
        counts[kind] += 1
        key = (-quantities.get("length_ft", 0), tuple(refs), geometry.bounds)
        bucket = buckets[kind]
        if len(bucket) < MAX_FINDINGS or key < bucket[-1][0]:
            bucket.append((key, {"kind": kind, "candidate_ids": refs, **location(geometry, fx, fy), **quantities}))
            bucket.sort(key=lambda item: item[0])
            del bucket[MAX_FINDINGS:]

    try:
        for i, line in enumerate(lines):
            check_time()
            unique = unary_union([line])
            repeated = max(0, line.length - unique.length)
            summaries.append({"candidate_id": ids[i], "length_ft": round(line.length, 6),
                "unique_length_ft": round(unique.length, 6), "repeated_length_ft": round(repeated, 6),
                "segment_count": len(line.coords)-1, "is_simple": bool(line.is_simple), "is_closed": bool(line.is_closed),
                "start_norm": rows[i]["geometry"][0], "end_norm": rows[i]["geometry"][-1],
                "within_scope_length_ft": round(unique.intersection(scope).length, 6) if scope is not None else None,
                "outside_scope_length_ft": round(unique.difference(scope).length, 6) if scope is not None else None})
            if not line.is_simple:
                add("self_intersection", line, [ids[i]], length_ft=round(line.length, 6))
            if line.length < .25:
                add("short_run", line, [ids[i]], length_ft=round(line.length, 6))
            if scope is not None:
                for part in parts(line.difference(scope), "LineString"):
                    if part.length > 1e-9:
                        add("outside_scope", part, [ids[i], scope_id], length_ft=round(part.length, 6))
            for door in doors:
                axis=LineString(door['axis_ft'])
                distance=line.distance(axis)
                if distance<=5:
                    add('opening_candidate',axis,[ids[i]],length_ft=door['width_ft'],distance_ft=round(distance,6),
                        deduction_authorized=False,crosses_run=distance<=1e-9)
            for j in range(i+1, len(lines)):
                check_time()
                other = lines[j]
                if parallel_distance_ft:
                    from agent_runtime.wall_diagnostics import parallel_parts
                    for geometry,band,length,low,high in parallel_parts(line,other,parallel_distance_ft):
                        check_time()
                        add('parallel_faces',geometry,[ids[i],ids[j]],length_ft=round(length,6),
                            distance_ft=round((low+high)/2,6),gap_min_ft=round(low,6),gap_max_ft=round(high,6),
                            painted_between_area_sf=round(band.intersection(walls).area,6) if walls is not None else None,
                            deduction_authorized=False)
                intersection = line.intersection(other)
                for part in parts(intersection, "LineString"):
                    if part.length > 1e-9:
                        add("shared_length", part, [ids[i], ids[j]], length_ft=round(part.length, 6))
                for point in parts(intersection, "Point"):
                    ends = ([] if line.is_closed else [line.coords[0], line.coords[-1]]) + (
                        [] if other.is_closed else [other.coords[0], other.coords[-1]])
                    endpoint = any(point.distance(Point(coords)) < 1e-9 for coords in ends)
                    add("junction" if endpoint else "crossing", point, [ids[i], ids[j]])
                if near_distance_ft and intersection.is_empty and not line.is_closed and not other.is_closed:
                    ends = [(Point(a).distance(Point(b)), a, b) for a in (line.coords[0],line.coords[-1])
                            for b in (other.coords[0],other.coords[-1])]
                    distance, a, b = min(ends)
                    if 1e-9 < distance <= near_distance_ft:
                        add("endpoint_gap", LineString([a,b]), [ids[i],ids[j]], distance_ft=round(distance, 6),
                            endpoints_norm=[[a[0]/fx,a[1]/fy],[b[0]/fx,b[1]/fy]])
        merged = unary_union(lines)
        check_time()
    except GEOSException as error:
        raise HTTPException(422, "Run geometry could not be compared; no geometry changed") from error
    findings = []
    for i in range(MAX_FINDINGS):
        for kind in KINDS:
            if i < len(buckets[kind]) and len(findings) < MAX_FINDINGS:
                findings.append(buckets[kind][i][1])
    selected_length = sum(line.length for line in lines)
    return {"version": 1, "measure_role":"linear", "sheet_id":dep["sheet_id"], "source_hash":dep["source_hash"],
        "dependency_hash":digest(dep), "candidate_ids":ids, "scope_candidate_id":scope_id,
        "candidate_summaries":summaries, "selected_length_ft":round(selected_length, 6),
        "unique_length_ft":round(merged.length, 6), "repeated_length_ft":round(max(0,selected_length-merged.length), 6),
        "within_scope_length_ft":round(merged.intersection(scope).length, 6) if scope is not None else None,
        "outside_scope_length_ft":round(merged.difference(scope).length, 6) if scope is not None else None,
        "near_distance_ft":near_distance_ft,
        **({"parallel_distance_ft":parallel_distance_ft,"measurement_basis":measurement_basis,"basis_verified":False,"source_evidence":source_evidence} if parallel_distance_ft or opening_evidence or measurement_basis!="unspecified" else {}),"findings":findings, "finding_count":sum(counts.values()),
        "finding_counts":counts, "omitted_finding_counts":{kind:counts[kind]-sum(f["kind"]==kind for f in findings) for kind in KINDS},
        "truncated":sum(counts.values())>len(findings), "semantic_verification":"not_graded", "completion_allowed":False,
        "note":"Planar quantities do not establish construction scope or physical connections. Parallel faces and source openings require basis/exclusion review; no automatic joining, centerline conversion or deduction. Scope totals measure unique linework; repair receipts measure path length."}
