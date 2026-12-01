"""Publish authored region/axis geometry through the shared ruler, under the project lock."""
from fastapi import HTTPException


def prepare(project_id, ann):
    import main
    from agent_runtime import candidates
    from agent_runtime.calibration import context
    sheets = {row["sheet_id"]: row for row in ann.get("sheets", [])}
    conditions = {row["id"]: row for row in ann.get("conditions", [])}
    grouped, records = {}, {}
    for shape in ann.get("shapes", []):
        if shape.get("measure_role") == "count":
            continue
        sheet = sheets.get(shape.get("sheet_id")) or {}
        support = context(sheet)["support"]
        if support not in ("contained_regions", "orthogonal_axes"):
            continue
        condition = conditions.get(shape.get("condition_id")) or {}
        if support == "orthogonal_axes" and condition.get("trade") == "flooring":
            raise HTTPException(422, "Flooring workflows need separate acceptance for axis calibration")
        if support == "orthogonal_axes" and condition.get("drywall"):
            raise HTTPException(422, "Assisted Drywall needs separate acceptance for axis-calibrated walls")
        if not condition.get("trade"):
            raise HTTPException(422, "Regional publication supports general trade conditions; Flooring layout workflows require their own regional method")
        role = shape.get("measure_role") or "floor_area"
        if role not in ("floor_area", "linear", "surface_area", "deduct"):
            raise HTTPException(422, "Regional publication requires supported area or linear geometry")
        candidates._geometry(shape.get("verts_norm"), "linear" if role == "surface_area" else "floor_area" if role == "deduct" else role)
        if shape.get("verts_norm_holes"):
            if role not in ("floor_area","deduct"):
                raise HTTPException(422,"Cutouts require area geometry")
            candidates._holes(shape["verts_norm"],shape["verts_norm_holes"])
        dependencies = candidates.snapshot(project_id, shape["sheet_id"], ann)
        origin = shape.get("origin") or {}
        if origin.get("reviewed") is False:
            raise HTTPException(409, "Review proposed geometry before publishing regional quantities")
        if origin.get("source_hash") and origin["source_hash"] != dependencies["source_hash"]:
            raise HTTPException(409, "Regional geometry belongs to another source revision")
        grouped.setdefault(condition["id"], []).append({"shape": shape, "dependencies": dependencies})
    for condition_id, items in grouped.items():
        values = main._candidate_metrics(items, conditions[condition_id])
        if len(values) != len(items):
            raise HTTPException(503, "Incomplete regional quantity calculation")
        for item, value in zip(items, values):
            shape, dependencies = item["shape"], item["dependencies"]
            if candidates.snapshot(project_id, shape["sheet_id"], ann) != dependencies:
                raise HTTPException(409, "Regional source or calibration changed during calculation")
            shape["computed"] = value
            records[shape["id"]] = dependencies
    return records


def persist(project_id, ann, records):
    if not records:
        return
    import main
    from agent_runtime import candidates
    current = main._read_annotations(project_id)
    for dependencies in records.values():
        if candidates.snapshot(project_id, dependencies["sheet_id"], current) != dependencies:
            raise HTTPException(409, "Regional source or calibration changed; no updated scope was published")
    quantities = {row["id"]: row["computed"] for row in ann.get("shapes", []) if row["id"] in records}
    changed = False
    for shape in current.get("shapes", []):
        if shape.get("id") in quantities and shape.get("computed") != quantities[shape["id"]]:
            shape["computed"] = quantities[shape["id"]]
            changed = True
    if changed:
        main._write_annotations(project_id, current)


def metadata(project_id, ann, records, shape_ids, measure):
    """Bind the aggregate's physical quantities to its complete current inputs."""
    from agent_runtime import candidates
    from agent_runtime.receipts import digest
    from measurement_metadata import MethodRef, QuantityMetadata, SourceRef
    selected = [row for row in ann.get("shapes", []) if row["id"] in shape_ids]
    if not selected or not any(row["id"] in records for row in selected):
        return None, {}
    if len(selected) > 1000 or len({row["sheet_id"] for row in selected}) > 100:
        raise HTTPException(422, "Split regional scope into conditions with at most 1000 shapes and 100 source sheets")
    dependencies = {row["sheet_id"]: candidates.snapshot(project_id, row["sheet_id"], ann) for row in selected}
    supports = {value["calibration"]["support"] for value in dependencies.values()}
    single = {"contained_regions": "geometry.contained_region", "orthogonal_axes": "geometry.orthogonal_axes"}
    method = MethodRef(id=single[next(iter(supports))] if len(supports) == 1 and next(iter(supports)) in single
                       and all(row["id"] in records for row in selected) else "canvas.mixed_measurements", version="1")
    condition_ids = {row.get("condition_id") for row in selected}
    fingerprint = digest({"geometry": selected, "dependencies": dependencies,
        "conditions": [row for row in ann.get("conditions", []) if row["id"] in condition_ids]})
    references = [SourceRef(sheet_id=key, sha256=value["source_hash"], page=value["page"] + 1) for key,value in dependencies.items()]
    units = {"area_sf":("area","ft2"), "wall_sf":("area","ft2"), "perimeter_lf":("length","ft"), "volume_cy":("volume","yd3")}
    return method, {field: QuantityMetadata(dimension=dimension, unit=unit, state="saved", method=method,
        recorded_value=getattr(measure,field), source_refs=references, geometry_refs=[row["id"] for row in selected],
        dependency_fingerprint=fingerprint) for field,(dimension,unit) in units.items() if getattr(measure,field) is not None}
