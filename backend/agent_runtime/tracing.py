"""Deterministic routing of existing tracers from observed PDF ink; no model inference."""
import math
from fastapi import HTTPException

from agent_runtime.calibration import require_supported
from agent_runtime.receipts import digest


def recommend(ink, dependencies, tool, *, seed=None, region=None, excludes=None):
    require_supported(dependencies, "floor_area")
    flags = ink.get("flags") or []
    value = dependencies.get("upp")
    upp = value if not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value > 0 else 0
    evidence = {"segments": len(flags), "wall_fill_count": 0,
                "calibrated": bool(upp), "source_hash": dependencies["source_hash"],
                "dependency_hash": digest(dependencies)}
    # Keep classification bounded; the existing crop-based tracer handles dense sheets.
    if not flags or not upp or len(flags) > 100000:
        reason = "no_vector_ink" if not flags else "no_physical_scale" if not upp else "routing_segment_budget"
        return {"engine": "flood", "reason": reason, "evidence": evidence}
    import wall_fills
    from shapely.geometry import box
    w, h = ink["page_pt"]
    if seed:
        w, h = ink["page_pt"]
        x, y = seed[0] * w, seed[1] * h
        radius = 50 / (2 * upp)
        window = box(x - radius, y - radius, x + radius, y + radius)
    elif region:
        w, h = ink["page_pt"]
        window = box(region[0] * w, region[1] * h, region[2] * w, region[3] * h)
    else:
        window = None
    # The fill tracer flattens a PDF compound path into one ring. Disconnected
    # wall loops can therefore turn the rooms between them into solid fill.
    # Use the established mask tracer until fill-rule topology is retained.
    segments = ink["segs"]
    ambiguous = 0
    for path in ink.get("subpaths") or []:
        # White compound knockouts also require PDF paint-order compositing.
        # They are not wall evidence, but the polygon tracer cannot safely
        # flatten them or ignore the underlying ink they erase.
        if not (path.get("filled") or path.get("flags", 0) & wall_fills.SEG_FILLONLY):
            continue
        bounds = box(path["x0"] * w, path["y0"] * h, path["x1"] * w, path["y1"] * h)
        if window is not None and not bounds.intersects(window):
            continue
        if min((path["x1"] - path["x0"]) * w, (path["y1"] - path["y0"]) * h) * 2 * upp < 4:
            continue
        if any(abs(segments[i*4] - segments[(i-1)*4+2]) +
               abs(segments[i*4+1] - segments[(i-1)*4+3]) > 2e-6
               for i in range(path["i0"] + 1, path["i1"])):
            ambiguous += 1
    if ambiguous:
        evidence["ambiguous_filled_paths"] = ambiguous
        evidence["wall_fill_count"] = None  # classification was intentionally skipped
        return {"engine": "flood",
                "reason": "compound_fill_topology_requires_mask_tracer", "evidence": evidence}
    polygons, _dropped = wall_fills.wall_polygons(ink, 2 * upp, excludes)
    count = sum(1 for polygon in polygons if window is None or polygon.intersects(window))
    evidence["wall_fill_count"] = count
    # This is an engine choice, not a claim that these figures enclose a room.
    if count >= 4:
        return {"engine": "fills", "reason": "painted_wall_candidates", "evidence": evidence}
    return {"engine": "net" if tool == "trace_room" else "cells",
            "reason": "calibrated_vector_linework", "evidence": evidence}


def select(project_id, tool, body, before):
    import sheet_image
    import store
    from canvas_export import _parse_key

    dep = next((d for d in before.values() if _parse_key(d["sheet_id"]) == _parse_key(body.sheet_id)), None)
    if dep is None:
        return {"engine": "flood", "reason": "sheet_not_registered", "candidate_precision_allowed": False}
    support = dep.get("calibration",{}).get("support")
    if support in ("contained_regions","orthogonal_axes"):
        # Scalar wall classifiers cannot interpret multiple physical axes or
        # scales across a page. Mask tracing supplies boundaries; registration
        # then resolves each complete shape against its confirmed frame.
        return {"engine":"flood","reason":"complete_geometry_calibration_required",
            "evidence":{"source_hash":dep["source_hash"],"dependency_hash":digest(dep),
                        "calibration_support":support},
            "candidate_precision_allowed":True}
    try:
        require_supported(dep, "floor_area")
    except HTTPException as error:
        if error.status_code != 422:
            raise
        # Preserve the analysis contract: existing readers can still disclose
        # what was found, but register() withholds all measured candidate IDs.
        # Do not classify ink using an unsupported physical calibration.
        return {"engine": "flood", "reason": "calibration_requires_review",
                "evidence": {"source_hash": dep["source_hash"], "dependency_hash": digest(dep)},
                "candidate_precision_allowed": False}
    ink = sheet_image.extract_sheet_ink(store.PROJECTS_DIR / project_id / "source", body.sheet_id)
    return recommend(ink, dep, tool, seed=getattr(body, "seed_norm", None),
                     region=getattr(body, "region", None), excludes=body.excludes)
