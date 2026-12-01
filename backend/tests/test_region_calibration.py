"""Regional guard policy; physical arithmetic remains in the shared Node ruler."""
import copy
import pytest
from fastapi import HTTPException
from agent_runtime.calibration import context, require_supported, regions_supported
from test_quantity_evidence import project, files, check
from fastapi.testclient import TestClient
import main
from modules.estimator_guide import pipeline


def regions():
    return [{"schema_version": "opentakeoff.calibration_region.v1", "id": "plan",
        "bounds_norm": [0,0,.45,1], "units_per_px": .1, "confirmed": True},
        {"schema_version": "opentakeoff.calibration_region.v1", "id": "detail",
        "bounds_norm": [.55,0,1,1], "units_per_px": .2, "confirmed": True}]


def test_regions_require_geometry_and_never_authorize_whole_sheet_scalar_analysis():
    dependencies = {"upp": 99, "calibration": context({"calibration_regions": regions()})}
    assert dependencies["calibration"]["support"] == "contained_regions"
    with pytest.raises(HTTPException, match="whole-sheet analysis"):
        require_supported(dependencies, "floor_area")
    left = {"verts_norm": [[.1,.1],[.3,.1],[.3,.3],[.1,.3]]}
    assert require_supported(dependencies,"floor_area",shape=left)["upp"] == .1
    right = {"verts_norm": [[.6,.1],[.8,.1],[.8,.3],[.6,.3]]}
    assert require_supported(dependencies,"floor_area",shape=right)["upp"] == .2
    for shape in [{"verts_norm": [[.3,.2],[.7,.2]]}, {**left,"curved":True}]:
        with pytest.raises(HTTPException):
            require_supported(dependencies,"linear",shape=shape)
    assert require_supported(dependencies,"count") is None


@pytest.mark.parametrize("patch", [{"confirmed":1},{"confirmed":False},{"units_per_px":True},
    {"units_per_px":float("nan")},{"bounds_norm":[0,0,2,1]},{"bounds_norm":[.4,0,.1,1]},
    {"extra":1},{"schema_version":"unknown"}])
def test_invalid_regional_metadata_keeps_existing_refusal(patch):
    values = regions()
    values[0].update(patch)
    assert not regions_supported(values)
    assert context({"calibration_regions": values})["support"] == "unsupported_regions_or_axes"


def test_overlap_and_duplicate_identity_refuse_without_a_global_fallback():
    values = regions()
    duplicate = copy.deepcopy(values[0])
    assert not regions_supported([*values,duplicate])
    overlap = {**values[0],"id":"overlap","bounds_norm":[.2,.2,.4,.4]}
    dependencies = {"calibration":context({"calibration_regions":[*values,overlap]})}
    with pytest.raises(HTTPException,match="overlaps"):
        require_supported(dependencies,"floor_area",shape={"verts_norm":[[.1,.1],[.3,.1],[.3,.3],[.1,.3]]})


def authored(project):
    pid, ann = project
    ann["sheets"][0].update(units_per_px=99, calibration_regions=regions())
    ann["conditions"][0].update(trade="paint", finish_tag="P1", label="Fictional paint", measure_kind="area", multiplier=1)
    shape = ann["shapes"][0]
    shape.update(verts_norm=[[.1,.1],[.3,.1],[.3,.3],[.1,.3]], computed={"area_sf":999}, origin={"reviewed":True})
    ann["shapes"].append({**copy.deepcopy(shape), "id":"detail-shape",
        "verts_norm":[[.6,.1],[.8,.1],[.8,.3],[.6,.3]], "computed":{"area_sf":999}})
    main._write_annotations(pid, ann, server_state=True)
    return pid, ann


def test_real_source_ruler_and_commit_replace_wrong_saved_quantities_without_using_global_scale(project):
    pid, ann = authored(project)
    first = check(pid)
    assert first["status"] == "failed"
    assert [row["quantities"]["area_sf"] for row in first["shape_checks"]] == [16,64]
    client = TestClient(main.app)
    saved_before = copy.deepcopy(main._read_annotations(pid))
    client.post(f"/api/projects/{pid}/canvas/commit",json={"dry_run":True}).raise_for_status()
    assert main._read_annotations(pid) == saved_before and pipeline.load_model(pid) is None
    client.post(f"/api/projects/{pid}/canvas/commit").raise_for_status()
    scope = pipeline.load_model(pid).scope_items[0]
    assert scope.measure.area_sf == 80 and scope.method.id == "geometry.contained_region"
    assert scope.measure.quantity_metadata["area_sf"].recorded_value == 80
    assert scope.measure.quantity_metadata["area_sf"].geometry_refs == ["s","detail-shape"]
    assert [row["computed"]["area_sf"] for row in main._read_annotations(pid)["shapes"]] == [16,64]
    after = check(pid)
    assert after["status"] == "passed" and after["completion_allowed"] is False
    assert all(row["calibration_binding"]["support"] == "contained_regions" for row in after["shape_checks"])
    assert client.get(f"/api/projects/{pid}/canvas/dxf?sheet=plan.pdf").status_code == 409


@pytest.mark.parametrize("fault", ["crossing", "overlap", "source", "unreviewed", "curve"])
def test_regional_commit_refusal_keeps_annotations_and_model_atomic(project, fault):
    pid, ann = authored(project)
    shape = ann["shapes"][0]
    if fault == "crossing": shape["verts_norm"] = [[.3,.1],[.7,.1],[.7,.3],[.3,.3]]
    if fault == "overlap": ann["sheets"][0]["calibration_regions"].append({**regions()[0],"id":"overlap","bounds_norm":[.2,.2,.4,.4]})
    if fault == "source": shape["origin"]["source_hash"] = "0" * 64
    if fault == "unreviewed": shape["origin"]["reviewed"] = False
    if fault == "curve": shape["curved"] = True
    main._write_annotations(pid,ann,server_state=True)
    before = copy.deepcopy(main._read_annotations(pid))
    response = TestClient(main.app).post(f"/api/projects/{pid}/canvas/commit")
    assert response.status_code in (409,422), response.text
    assert main._read_annotations(pid) == before and pipeline.load_model(pid) is None


def test_annotation_route_validates_human_region_records_before_writing(project):
    pid, ann = project
    current = main._read_annotations(pid)
    body = {**copy.deepcopy(current),"base_rev":current.get("rev",0)}
    body["sheets"][0]["calibration_regions"] = regions()
    body["sheets"][0]["calibration_regions"][0]["confirmed"] = 1
    response = TestClient(main.app).put(f"/api/projects/{pid}/canvas/annotations",json=body)
    assert response.status_code == 422, response.text
    assert main._read_annotations(pid) == current


def test_agent_cannot_mint_confirmed_region_on_a_new_sheet():
    from agent_runtime.calibration import validate_edit
    with pytest.raises(HTTPException) as error:
        validate_edit({"calibration_regions":regions()},None,{"role":"agent"})
    assert error.value.status_code == 403


def test_portable_archive_retains_regions_and_refuses_malformed_supported_records():
    from project_archive import takeoff_for_import, ArchiveError
    values = regions()
    document, notes = takeoff_for_import({"sheets":[{"sheet_id":"plan.pdf","calibration_regions":values}]},{"plan.pdf"})
    assert document["sheets"][0]["calibration_regions"] == values and notes == []
    values[0]["confirmed"] = 1
    with pytest.raises(ArchiveError):
        takeoff_for_import({"sheets":[{"sheet_id":"plan.pdf","calibration_regions":values}]},{"plan.pdf"})


def test_regional_alternate_keeps_its_own_quantity_and_source_metadata(project):
    from modules.estimator_guide.model import WorksheetModel, BidAlternate
    pid, ann = authored(project)
    ann["shapes"][1]["alternate"] = "extra"
    main._write_annotations(pid,ann,server_state=True)
    pipeline.save_model(pid,WorksheetModel(project_id=pid,alternates=[BidAlternate(id="extra",label="Extra detail",kind="add")]))
    TestClient(main.app).post(f"/api/projects/{pid}/canvas/commit").raise_for_status()
    scope = pipeline.load_model(pid).scope_items[0]
    assert scope.measure.area_sf == 16
    alternate = scope.alternate_measures[0]
    assert alternate.area_sf == 80
    assert alternate.quantity_metadata["area_sf"].recorded_value == 80
    assert alternate.quantity_metadata["area_sf"].geometry_refs == ["s","detail-shape"]
    assert alternate.quantity_metadata["area_sf"].source_refs[0].page == 1


@pytest.mark.parametrize("rotation", [0,90,180,270])
def test_fractional_rotated_source_frames_share_independent_physical_area(project, rotation):
    import pdfdoc
    import store
    pid, ann = authored(project)
    source = store.PROJECTS_DIR / pid / "source" / "fractional.pdf"
    with pdfdoc.open() as document:
        page = document.new_page(width=320.25,height=220.75)
        page.set_rotation(rotation)
        document.save(source)
    ann["sheets"][0]["sheet_id"] = "fractional.pdf"
    for shape in ann["shapes"]:
        shape["sheet_id"] = "fractional.pdf"
    main._write_annotations(pid,ann,server_state=True)
    first = check(pid)
    assert [row["quantities"]["area_sf"] for row in first["shape_checks"]] == [113.1123, 452.4492]
    # 20% of each physical baseline edge, .1/.2 feet per pixel, independent
    # of rotation and deliberately unrelated sheet-global scale 99.
    TestClient(main.app).post(f"/api/projects/{pid}/canvas/commit").raise_for_status()
    # the committed measure is the measured total itself (113.1123 + 452.4492); lines round once, at the quantity
    assert pipeline.load_model(pid).scope_items[0].measure.area_sf == 565.5615
    assert check(pid)["status"] == "passed"
