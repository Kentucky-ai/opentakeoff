"""Authored wall inputs and publication through the existing shared Node ruler.

No source interpretation, automatic framing counts or second pricing engine.
Saved methods can be inspected/recomputed with core measurements when a suite is
off; new specialist input authoring requires an available project suite and selected package.
"""
from fastapi import HTTPException
from pydantic import ValidationError

from measurement_metadata import DrywallSpec, WallOpening, WallMeasurement, MethodRef, SourceRef


def condition_inputs(condition):
    """One validation of authored method inputs for previews and publication."""
    from measurement_metadata import ParameterMetadata, usable_parameter
    spec = DrywallSpec.model_validate(condition["drywall"])
    for key in ("sides", "layers", "sheet_width_ft", "sheet_length_ft", "insulation_layers"):
        metadata = (condition.get("parameter_metadata") or {}).get(key)
        if (condition.get("params") or {}).get(key) != getattr(spec, key) or metadata is None:
            raise ValueError("assembly parameters and authored method inputs must agree")
        typed = ParameterMetadata.model_validate(metadata)
        expected = ("length", "ft") if key.endswith("_ft") else ("scalar", "1")
        if (typed.dimension, typed.unit) != expected:
            raise ValueError("assembly parameter units must match the authored method")
        usable_parameter(key, typed)
    return spec


def proposal_inputs(condition):
    from agent_runtime.receipts import digest
    return digest({key: condition.get(key) for key in ("drywall", "height_ft", "params", "parameter_metadata", "trade", "work_package_id")})


def input_citations(project_id, condition):
    from agent_runtime import candidates
    citations = {}
    metadata = condition.get("parameter_metadata") or {}
    if not isinstance(metadata, dict):
        raise HTTPException(422, "Wall input metadata must be a parameter mapping")
    for key in ("height_ft", "sides", "layers", "sheet_width_ft", "sheet_length_ft", "insulation_layers"):
        entry = metadata.get(key) or {}
        if not isinstance(entry, dict):
            raise HTTPException(422, "Wall input citations need valid parameter metadata")
        references = entry.get("source_refs") or []
        if not isinstance(references, list) or len(references) > 100:
            raise HTTPException(422, "Wall input citations must be a bounded reference list")
        for raw in references:
            try:
                ref = SourceRef.model_validate(raw)
            except (ValidationError, ValueError, TypeError) as error:
                raise HTTPException(422, "Wall input citation is invalid") from error
            sheet = ref.sheet_id or (f"{ref.file}#{ref.page}" if ref.file and ref.page else ref.file)
            if not sheet or not ref.sha256:
                raise HTTPException(422, "Cited wall inputs need a source sheet and its content hash")
            dependency = candidates.snapshot(project_id, sheet, {"sheets": [{"sheet_id": sheet}]})
            if dependency["source_hash"] != ref.sha256:
                raise HTTPException(409, "A cited wall input belongs to another source revision; review it before proposing runs")
            from canvas_export import _parse_key
            filename, page = _parse_key(sheet)
            if (ref.file and ref.file != filename) or (ref.page is not None and ref.page != page + 1):
                raise HTTPException(422, "Wall input citation file/page does not match its source sheet")
            citations.setdefault(key, []).append(SourceRef(ref=ref.ref, file=filename, sheet_id=sheet,
                page=page + 1, sha256=dependency["source_hash"]).model_dump(mode="json"))
    return citations


def proposal(project_id, condition, record):
    """Project one immutable straight run onto existing human-authored wall inputs."""
    import math
    import suites
    import store
    from project_scope import active_package
    from measurement_metadata import require_surface_parameter
    suites.require_available("drywall", project_id)
    if condition.get("measure_kind") != "area":
        raise HTTPException(422, "Authored Drywall proposals require an area condition")
    package = active_package(store.get_project(project_id) or {}) or {}
    if condition.get("work_package_id") != package.get("id") or package.get("phase") != "installation" or package.get("scope_ownership") != "contractor":
        raise HTTPException(409, "Wall proposals require the selected contractor installation Drywall package")
    try:
        spec = condition_inputs(condition)
        require_surface_parameter({}, condition, new_proposal=True)
        height = condition.get("height_ft") or (condition.get("params") or {}).get("height_ft")
        if isinstance(height, bool) or not isinstance(height, (int, float)) or not math.isfinite(height) or height <= 0:
            raise ValueError("a positive authored height in feet is required")
    except (ValidationError, ValueError, TypeError, KeyError) as error:
        raise HTTPException(422, "Configure complete human-authored wall inputs and height before proposing Drywall runs") from error
    if record["measure_role"] != "linear" or len(record["geometry"]) != 2:
        raise HTTPException(422, "This Drywall workflow supports one straight traced run at a time; review bends, curves and other topology separately")
    citations = input_citations(project_id, condition)
    return {"workflow": "drywall.authored_run_proposal.v1", "inputs_hash": proposal_inputs(condition),
            "wall_type": spec.wall_type, "height_ft": height, "sides": spec.sides, "layers": spec.layers,
            "input_citations": citations,
            "semantic_verification": "not_graded",
            "required_reviews": ["wall type placement", "run extent", "openings", "height changes", "scope exclusions", "assembly completeness"]}


def edit(project_id, prior, current, kind, user, conditions=None):
    field = "drywall" if kind == "condition" else "drywall_openings"
    value = current.get(field)
    if kind == "shape" and value and (prior or {}).get(field):
        # Offsets are measured from the first vertex. Keeping them through a
        # reverse, trim, move or split silently assigns them to another face.
        # Clear them first, edit the run, then author/review the new offsets.
        geometry = ("verts_norm", "verts_norm_holes", "sheet_id", "curved")
        if any((prior or {}).get(key) != current.get(key) for key in geometry):
            raise HTTPException(409, "Remove the wall openings before changing this run, then review and reapply their offsets on the edited geometry")
    if kind == "shape" and conditions is not None:
        condition = conditions.get(current.get("condition_id")) or {}
        authored = ((prior or {}).get("origin") or {}).get("drywall_proposal")
        if authored and ((prior or {}).get("origin") or {}).get("reviewed") is False and (current.get("origin") or {}).get("reviewed") is True:
            if authored.get("inputs_hash") != proposal_inputs(condition):
                raise HTTPException(409, "Wall inputs changed after this proposal. Withdraw it and propose the run again before accepting.")
            input_citations(project_id, condition)
        new_run = not prior or prior.get("condition_id") != current.get("condition_id")
        if condition.get("drywall") and new_run:
            import suites
            suites.require_available("drywall", project_id)
            from project_scope import active_package
            import store
            package = active_package(store.get_project(project_id) or {}) or {}
            if condition.get("work_package_id") != package.get("id"):
                raise HTTPException(422, "New assisted wall runs must belong to the selected Drywall package")
    if not value or value == (prior or {}).get(field):
        return  # Deletion and historical inspection stay available.
    import suites
    suites.require_available("drywall", project_id)
    if (user or {}).get("role") == "agent":
        raise HTTPException(403, "Assisted wall inputs need an attributed estimator decision; automatic Drywall interpretation is unavailable")
    try:
        if kind == "condition":
            DrywallSpec.model_validate(value)
            input_citations(project_id, current)
            from project_scope import active_package
            import store
            package = active_package(store.get_project(project_id) or {}) or {}
            if current.get("trade") != "drywall" or current.get("work_package_id") != package.get("id"):
                raise ValueError("assisted inputs must belong to the selected Drywall package")
        else:
            if not isinstance(value, list) or len(value) > 100:
                raise ValueError("use at most 100 explicit openings")
            for row in value:
                WallOpening.model_validate(row)
            if conditions is not None:
                condition = conditions.get(current.get("condition_id")) or {}
                from project_scope import active_package
                import store
                package = active_package(store.get_project(project_id) or {}) or {}
                if not condition.get("drywall") or condition.get("trade") != "drywall" or condition.get("work_package_id") != package.get("id"):
                    raise ValueError("openings require a condition owned by the selected assisted Drywall package")
    except (ValidationError, ValueError, TypeError) as error:
        raise HTTPException(422, "Invalid assisted wall inputs; choose a supported wall type, explicit units and opening dimensions") from error


def document_edit(project_id, prior, current, user):
    conditions = {row.get("id"): row for row in current.get("conditions", [])}
    for key, kind in (("conditions", "condition"), ("shapes", "shape")):
        old = {row.get("id"): row for row in prior.get(key, [])}
        for row in current.get(key, []):
            edit(project_id, old.get(row.get("id")), row, kind, user, conditions)


def quantity_metadata(records, values, all_authored=True):
    from measurement_metadata import QuantityMetadata
    from agent_runtime.receipts import digest
    if not records:
        return {}
    method = MethodRef(id="drywall.authored_wall" if all_authored else "canvas.mixed_measurements", version="1")
    sources = list({(ref.sheet_id, ref.sha256): ref for record in records for ref in record.source_refs}.values())
    return {field: QuantityMetadata(dimension="length" if field == "perimeter_lf" else "area",
        unit="ft" if field == "perimeter_lf" else "ft2", state="saved", recorded_value=value,
        method=method, source_refs=sources, geometry_refs=[record.shape_id for record in records],
        dependency_fingerprint=digest([record.dependency_fingerprint for record in records]))
        for field, value in values.items() if value is not None}


def prepare(project_id, ann):
    """Recompute from current authored geometry/source, before any model write."""
    import main
    from agent_runtime import candidates
    from agent_runtime.receipts import digest
    conditions = {row["id"]: row for row in ann.get("conditions", [])}
    import store
    from project_scope import projection
    packages = {row["id"]: row for row in projection(store.get_project(project_id) or {})["work_packages"]}
    records = {}
    grouped = {}
    board_bindings = {}
    for shape in ann.get("shapes", []):
        condition = conditions.get(shape.get("condition_id")) or {}
        if not condition.get("drywall"):
            continue
        if condition.get("trade") != "drywall" or shape.get("measure_role") != "surface_area":
            raise HTTPException(422, "Assisted Drywall supports authored Surface runs; split other geometry into a general condition")
        package = packages.get(condition.get("work_package_id")) or {}
        if package.get("phase") != "installation" or package.get("scope_ownership") != "contractor":
            raise HTTPException(409, "This assisted method supports contractor-authored installation walls. Preserve other responsibilities/phases as general scope until their method is supported.")
        try:
            spec = condition_inputs(condition)
            for row in condition.get("buildup", []):
                reference = row.get("cost_item_ref")
                if not reference or row.get("qty_formula") != "wall_sf * sides * layers / (sheet_width_ft * sheet_length_ft)":
                    continue
                dimensions = tuple(sorted((spec.sheet_width_ft, spec.sheet_length_ft)))
                if reference in board_bindings and board_bindings[reference] != dimensions:
                    raise HTTPException(409, "Different board sizes need distinct company cost items before their sheet quantities can be combined")
                board_bindings[reference] = dimensions
            openings = [WallOpening.model_validate(row) for row in shape.get("drywall_openings", [])]
            dependencies = candidates.snapshot(project_id, shape["sheet_id"], ann)
            recorded = (shape.get("origin") or {}).get("source_hash")
            if recorded and recorded != dependencies["source_hash"]:
                raise HTTPException(409, "Wall geometry belongs to another source revision; review it before publication")
            if (shape.get("origin") or {}).get("reviewed") is False:
                raise HTTPException(409, "Accept or withdraw the proposed wall before publishing its quantities")
            citations = input_citations(project_id, condition)
            grouped.setdefault(condition["id"], []).append((shape, dependencies, spec, openings, citations))
        except (ValidationError, ValueError, KeyError, TypeError) as error:
            raise HTTPException(422, "Assisted wall quantities require complete, coherent explicit inputs and a supported shared ruler") from error
    for condition_id, rows in grouped.items():
        condition = conditions[condition_id]
        quantities = main._candidate_metrics([{"shape": row[0], "dependencies": row[1]} for row in rows], condition)
        for (shape, dependencies, spec, openings, citations), quantity in zip(rows, quantities):
            shape["computed"] = quantity
            try:
                records[shape["id"]] = WallMeasurement(shape_id=shape["id"], condition_id=condition["id"],
                method=MethodRef(id="drywall.authored_wall", version="1"), inputs=spec, openings=openings,
                source_refs=list({(ref.sheet_id, ref.page, ref.sha256): ref for ref in [
                    SourceRef(sheet_id=shape["sheet_id"], sha256=dependencies["source_hash"]),
                    *(SourceRef.model_validate(ref) for refs in citations.values() for ref in refs)]}.values()),
                dependency_fingerprint=digest({"shape": shape, "condition": condition, "source": dependencies}),
                multiplier=float(condition.get("multiplier", 1)), gross_sf=quantity["drywall_gross_sf"],
                deduction_sf=quantity["drywall_deduction_sf"], net_sf=quantity["area_sf"],
                installed_board_sf=quantity["drywall_board_sf"], insulation_sf=quantity["drywall_insulation_sf"],
                framing_run_lf=quantity["drywall_framing_lf"], fractional_sheets=quantity["drywall_fractional_sheets"])
            except (ValidationError, ValueError, KeyError, TypeError) as error:
                raise HTTPException(422, "Authored wall quantities exceed the supported range") from error
    return records


def persist_quantities(project_id, ann, records):
    if not records:
        return
    import main
    from agent_runtime import candidates
    for record in records.values():
        for ref in record.source_refs:
            current = candidates.snapshot(project_id, ref.sheet_id, {"sheets": [{"sheet_id": ref.sheet_id}]})
            if current["source_hash"] != ref.sha256:
                raise HTTPException(409, "Wall source or cited requirements changed during calculation; no updated scope was published")
    current = main._read_annotations(project_id)
    quantities = {row["id"]: row["computed"] for row in ann.get("shapes", []) if row.get("id") in records}
    changed = False
    for shape in current.get("shapes", []):
        value = quantities.get(shape.get("id"))
        if value is not None and value != shape.get("computed"):
            shape["computed"] = value
            changed = True
    if changed:
        main._write_annotations(project_id, current)
