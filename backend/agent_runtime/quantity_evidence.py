"""Read-only current geometry arithmetic; never a semantic completion grade."""
import copy
import hashlib
import json
import math
from pathlib import Path
import subprocess

from fastapi import HTTPException

from agent_runtime import candidates
from agent_runtime.receipts import digest


def engine_version():
    root = Path(__file__).resolve().parents[2]
    names = ("frontend/src/lib/quantityPreview.js", "frontend/src/lib/shapeMetrics.js",
             "frontend/src/lib/totals.js", "frontend/src/lib/geometry.js", "frontend/src/lib/curve.js",
             "frontend/src/lib/genericConditions.js", "frontend/src/lib/calibration.js",
             "frontend/src/lib/wallGeometry.js", "backend/agent_runtime/quantity_evidence.py",
             "frontend/src/suites/flooring/lib/stairs.js", "backend/agent_runtime/special_geometry.py",
             "frontend/src/lib/wallSurface.js", "frontend/src/suites/drywall/measurement.js", "backend/assisted_walls.py",
             "backend/agent_runtime/calibration.py", "backend/regional_quantities.py", "backend/agent_runtime/candidates.py",
             "backend/agent_runtime/verification_artifacts.py", "backend/measurement_metadata.py",
             "mcp/scripts/engine_cli.mjs")
    return digest({name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names})


def check(project_id, ann, shape_ids=None, condition_id="", offset=0, limit=200):
    import main
    by_id = {s["id"]: s for s in ann.get("shapes", [])}
    if len(by_id) != len(ann.get("shapes", [])):
        raise HTTPException(409, "Duplicate saved shape IDs require inspection")
    if shape_ids and any(key not in by_id for key in shape_ids):
        raise HTTPException(404, "Saved shape ID not found")
    all_shapes = [s for s in ann.get("shapes", []) if (not shape_ids or s["id"] in shape_ids)
                  and (not condition_id or s.get("condition_id") == condition_id)]
    selected = all_shapes[offset:offset + limit]
    from agent_runtime import verification_artifacts
    artifact_dependencies = verification_artifacts.context(project_id, ann, [row["id"] for row in selected])
    conditions = {c["id"]: c for c in ann.get("conditions", [])}
    if len(conditions) != len(ann.get("conditions", [])):
        raise HTTPException(409, "Duplicate condition IDs require inspection")
    rows, inputs, indexes = [], [], []
    before = digest({"sheets": ann.get("sheets", []), "conditions": ann.get("conditions", []), "shapes": selected})
    algorithm = engine_version()
    for shape in selected:
        origin = shape.get("origin") or {}
        row = {"shape_id": shape["id"], "condition_id": shape.get("condition_id"), "sheet_id": shape.get("sheet_id"),
               "status": "failed", "pending_review": (shape.get("origin") or {}).get("reviewed") is False,
               "saved_review": {"reviewed": origin.get("reviewed"), "accepted_ts": origin.get("accepted_ts"),
                                "proposer": {key: origin.get(key) for key in ("actor", "user", "tool")}},
               "semantic_verification": "not_graded"}
        rows.append(row)
        try:
            condition = conditions.get(shape.get("condition_id"))
            if condition and condition.get("drywall"):
                from assisted_walls import input_citations
                input_citations(project_id, condition)
            if not condition:
                raise HTTPException(422, "Condition is missing")
            if condition.get("params"):
                row["saved_condition_parameters"] = {"values": copy.deepcopy(condition["params"]),
                    "metadata": copy.deepcopy(condition.get("parameter_metadata") or {}),
                    "note": "Saved authoring inputs, not independently verified source requirements."}
            role = shape.get("measure_role") or "floor_area"
            if role not in ("count", "floor_area", "deduct", "linear", "surface_area"):
                raise HTTPException(422, "Unsupported measure role")
            allowed = {"area": {"floor_area", "deduct", "surface_area"}, "volume": {"floor_area", "deduct"},
                       "linear": {"linear"}, "count": {"count"}, "each": {"count"}}.get(condition.get("measure_kind")) if condition.get("trade") else {
                           "base": {"linear"}, "transition": {"linear"}, "lvt": {"floor_area", "deduct"}}.get(condition.get("flooring_type"))
            if (condition.get("trade") and allowed is None) or (allowed is not None and role not in allowed):
                raise HTTPException(422, "Geometry role is incompatible with the condition dimension")
            mult = condition.get("multiplier", 1)
            if isinstance(mult, bool) or not isinstance(mult, (int, float)) or not math.isfinite(mult) or mult < 1:
                raise HTTPException(422, "Condition multiplier is invalid")
            if role == "surface_area":
                from measurement_metadata import require_surface_parameter
                require_surface_parameter(shape, condition)
            if role == "surface_area" and not (shape.get("height_override") is True and shape.get("height_ft") == 0):
                height = shape.get("height_ft") or condition.get("height_ft")
                if isinstance(height, bool) or not isinstance(height, (int, float)) or not math.isfinite(height) or height <= 0:
                    raise HTTPException(422, "Wall height is missing; no zero was inferred")

            candidates._geometry(shape.get("verts_norm"), "linear" if role == "surface_area" else "floor_area" if role == "deduct" else role)
            holes = shape.get("verts_norm_holes") or []
            if holes:
                if role not in ("floor_area", "deduct") or not isinstance(holes, list) or len(holes) > 200:
                    raise HTTPException(422, "Cutout rings require bounded area geometry")
                if sum(len(ring) if isinstance(ring, list) else 10001 for ring in holes) > 10000:
                    raise HTTPException(422, "Cutout geometry exceeds the checker allowance")
                for ring in holes:
                    candidates._geometry(ring, "floor_area")
                from shapely.geometry import Polygon
                net = Polygon(shape["verts_norm"], holes)
                if not net.is_valid or net.area <= 0:
                    raise HTTPException(422, "Cutouts must be nonoverlapping rings inside the area")
            if role in ("linear", "surface_area"):
                from shapely.geometry import LineString
                if LineString(shape["verts_norm"]).length <= 0:
                    raise HTTPException(422, "Linear geometry has zero length")
            dependencies = candidates.snapshot(project_id, shape["sheet_id"], ann)
            from agent_runtime.calibration import require_supported
            row["calibration_binding"] = dependencies["calibration"]
            resolved = require_supported(dependencies, role, shape=shape)
            upp = resolved["upp"] if resolved else dependencies["upp"]
            if role != "count" and (isinstance(upp, bool) or not isinstance(upp, (float, int)) or not math.isfinite(upp) or upp <= 0):
                raise HTTPException(422, "Physical calibration is missing")
            from agent_runtime.special_geometry import validate
            method=validate(shape,role,dependencies)
            if method: row["measurement_method"]=method
            recorded = (shape.get("origin") or {}).get("source_hash")
            row["source_binding"] = "current" if recorded == dependencies["source_hash"] else "unrecorded" if not recorded else "changed"
            if row["source_binding"] == "changed":
                raise HTTPException(409, "Recorded geometry belongs to another source revision")
            row["dependencies"] = dependencies
            indexes.append(len(rows) - 1)
            inputs.append({"shape": copy.deepcopy({**shape, "measure_role": role}), "dependencies": dependencies})
        except HTTPException as error:
            row["reason"] = str(error.detail)
    totals = []
    if inputs:
        node = main._node_bin()
        if not node:
            raise HTTPException(503, "Quantity checking requires the shared Node ruler")
        try:
            proc = subprocess.run([node, str(main._ENGINE_CLI), "quantity-preview"],
                input=json.dumps({"items": inputs, "conditions": list(conditions.values())}, allow_nan=False),
                capture_output=True, text=True, timeout=8)
            result = json.loads(proc.stdout)
            if proc.returncode or not result.get("ok") or len(result["quantities"]) != len(inputs):
                raise ValueError("Incomplete quantity check")
            from agent_runtime.validation import _validate
            _validate({"type": "object"}, result, "quantity check")
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
            raise HTTPException(503, "Shared quantity checking did not complete; no project changes were made") from error
        # One re-read after the engine ran, shared by every row: the document is parsed once, not once per shape (a
        # 2 MB annotations file re-parsed 200 times made a 200-shape check take 3 s).
        after = main._read_annotations(project_id)
        for index, item, quantity in zip(indexes, inputs, result["quantities"]):
            row = rows[index]
            if candidates.snapshot(project_id, row["sheet_id"], after) != row["dependencies"]:
                row["reason"] = "Source or calibration changed during checking"
                continue
            stored = item["shape"].get("computed") or {}
            from agent_runtime.special_geometry import compare
            compared,mismatch=compare(stored,quantity)
            row.update(quantities=quantity, stored_quantities_match=not mismatch if compared else None,
                       stored_quantities_compared=compared, status="failed" if mismatch else "passed")
            if mismatch:
                row["reason"] = "Saved quantities disagree with the current shared ruler"
            warnings=(quantity.get('stair') or {}).get('warnings') or []
            if warnings:
                row.update(status='failed',reason='Stair geometry/inputs need review: '+', '.join(warnings),measurement_warnings=warnings)

        good = {row["condition_id"] for row in rows if row["status"] == "passed"}
        bad = {row["condition_id"] for row in rows if row["status"] != "passed"}
        totals = [row for row in result["condition_totals"] if row["condition_id"] in good - bad]
        for total in totals:
            if total.get("missing"):
                for row in rows:
                    if row["condition_id"] == total["condition_id"]:
                        row.update(status="failed", reason="Volume depth is missing; no zero was inferred")
        bad = {row["condition_id"] for row in rows if row["status"] != "passed"}
        totals = [row for row in totals if row["condition_id"] not in bad]
    current = main._read_annotations(project_id)
    current_selected = [s for s in current.get("shapes", []) if s.get("id") in {s["id"] for s in selected}]
    if before != digest({"sheets": current.get("sheets", []), "conditions": current.get("conditions", []), "shapes": current_selected}) or engine_version() != algorithm:
        for row in rows:
            row.update(status="failed", reason="Saved geometry, conditions or algorithm changed during checking")
        totals = []
    has_more = offset + len(selected) < len(all_shapes)
    status = "failed" if any(r["status"] != "passed" for r in rows) else "partial" if has_more else "passed" if rows else "empty"
    result = {"project_id": project_id, "status": status, "verification_scope": "current_geometry_arithmetic",
              "workflow_verification": "not_graded", "completion_allowed": False,
              "algorithm": algorithm, "shape_checks": rows, "condition_totals": totals,
              "coverage": {"total": len(all_shapes), "checked": len(selected), "offset": offset, "has_more": has_more,
                           "next_offset": offset + len(selected) if has_more else None,
                           "scope": "selected_saved_shapes" if shape_ids or condition_id else "saved_shapes_page"},
              "pending_review": any(r["pending_review"] for r in rows)}
    result["artifact_id"] = "quantity_" + digest({"result": result, "dependencies": artifact_dependencies})
    verification_artifacts.save(project_id, result, artifact_dependencies)
    return result
