"""Independent orthogonal references through actual-source shared measurement APIs."""
import copy
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from agent_runtime.calibration import axes_supported, context, require_supported, validate_edit
from test_quantity_evidence import project, files, check
from modules.estimator_guide import pipeline
import main


def axes():
    return {"schema_version":"opentakeoff.calibration_axes.v1","units_per_px_x":.1,"units_per_px_y":.2,"confirmed":True}


@pytest.mark.parametrize("patch", [{"confirmed":1},{"confirmed":False},{"units_per_px_x":True},
    {"units_per_px_y":0},{"units_per_px_y":float("nan")},{"units_per_px_x":"0.1"},
    {"schema_version":"unknown"},{"extra":1}])
def test_bad_axes_keep_refusal_and_cannot_use_global_scale(patch):
    row = {**axes(),**patch}
    assert not axes_supported(row)
    assert context({"calibration_axes":row})["support"] == "unsupported_regions_or_axes"


def test_human_axis_confirmation_is_strict_and_cannot_be_minted_by_agent():
    with pytest.raises(HTTPException) as error:
        validate_edit({"calibration_axes":axes()},None,{"role":"agent"})
    assert error.value.status_code == 403
    validate_edit({"calibration_axes":axes()},None,{"role":"estimator"})
    with pytest.raises(HTTPException):
        validate_edit({"calibration_axes":axes(),"calibration_regions":[{}]},None,{"role":"estimator"})


def authored(project):
    pid, ann = project
    ann["sheets"][0].update(units_per_px=99,calibration_axes=axes())
    ann["conditions"][0].update(trade="paint",finish_tag="P1",label="Fictional axis coating",measure_kind="area",params={},multiplier=1)
    ann["shapes"][0].update(verts_norm=[[.1,.1],[.3,.1],[.3,.3],[.1,.3]],computed={"area_sf":999},origin={"reviewed":True})
    main._write_annotations(pid,ann,server_state=True)
    return pid, ann


def test_actual_source_axis_area_checker_commit_and_cited_metadata(project):
    pid, ann = authored(project)
    result = check(pid)
    assert result["status"] == "failed" and result["shape_checks"][0]["quantities"] == {"area_sf":32,"perimeter_lf":24}
    client = TestClient(main.app)
    client.post(f"/api/projects/{pid}/canvas/commit",json={"dry_run":True}).raise_for_status()
    assert main._read_annotations(pid) == ann and pipeline.load_model(pid) is None
    client.post(f"/api/projects/{pid}/canvas/commit").raise_for_status()
    scope = pipeline.load_model(pid).scope_items[0]
    assert scope.measure.area_sf == 32 and scope.method.id == "geometry.orthogonal_axes"
    quantity = scope.measure.quantity_metadata["area_sf"]
    assert quantity.recorded_value == 32 and quantity.source_refs[0].page == 1
    assert quantity.geometry_refs == ["s"]
    assert check(pid)["status"] == "passed" and check(pid)["completion_allowed"] is False
    assert client.get(f"/api/projects/{pid}/canvas/dxf?sheet=plan.pdf").status_code == 409


def test_switch_to_uniform_ruler_clears_prior_axis_method_and_quantity_evidence(project):
    pid, _ = authored(project)
    client = TestClient(main.app)
    client.post(f"/api/projects/{pid}/canvas/commit").raise_for_status()
    scope = pipeline.load_model(pid).scope_items[0]
    assert scope.measure.area_sf == 32
    assert scope.measure.quantity_metadata["area_sf"].method.id == "geometry.orthogonal_axes"
    ann = main._read_annotations(pid)
    ann["sheets"][0].update(calibration_axes=None, units_per_px=.1, scale_origin={"confirmed": True})
    # The normal canvas edit sends its newly measured uniform quantities:
    # a 40-pixel square at 0.1 ft/pixel is 16 SF with a 16-foot perimeter.
    ann["shapes"][0]["computed"] = {"area_sf": 16, "perimeter_lf": 16}
    main._write_annotations(pid, ann, server_state=True)
    client.post(f"/api/projects/{pid}/canvas/commit").raise_for_status()
    scope = pipeline.load_model(pid).scope_items[0]
    assert scope.measure.area_sf == 16
    assert scope.method is None
    assert "area_sf" not in scope.measure.quantity_metadata
    assert "perimeter_lf" not in scope.measure.quantity_metadata
    assert check(pid)["status"] == "passed"


@pytest.mark.parametrize("fault", ["curve","stair","mixed","unknown","source","pending","flooring","assisted"])
def test_unsupported_axis_publication_refuses_atomically(project,fault):
    pid, ann = authored(project)
    shape, condition = ann["shapes"][0], ann["conditions"][0]
    if fault == "curve": shape["curved"] = True
    if fault == "stair": shape["stair"] = {"kind":"flight"}
    if fault == "holes": shape["verts_norm_holes"] = [[[.15,.15],[.2,.15],[.2,.2]]]
    if fault == "mixed": ann["sheets"][0]["calibration_regions"] = [{}]
    if fault == "unknown": ann["sheets"][0]["calibration_axes"]["schema_version"] = "unknown"
    if fault == "source": shape["origin"]["source_hash"] = "0" * 64
    if fault == "pending": shape["origin"]["reviewed"] = False
    if fault == "flooring": condition["trade"] = "flooring"
    if fault == "assisted": condition["drywall"] = {"unsupported":True}
    main._write_annotations(pid,ann,server_state=True)
    response = TestClient(main.app).post(f"/api/projects/{pid}/canvas/commit")
    assert response.status_code in (409,422), response.text
    assert main._read_annotations(pid) == ann and pipeline.load_model(pid) is None


def test_axis_whole_sheet_analysis_refuses_and_counts_still_bypass():
    dependency = {"upp":99,"calibration":context({"calibration_axes":axes()})}
    with pytest.raises(HTTPException,match="whole-sheet"):
        require_supported(dependency,"floor_area")
    assert require_supported(dependency,"count") is None


def test_axis_edit_is_validated_before_saving_annotations(project):
    pid, ann = project
    bad = copy.deepcopy(ann)
    bad["sheets"][0]["calibration_axes"] = {**axes(),"confirmed":1}
    response = TestClient(main.app).put(f"/api/projects/{pid}/canvas/annotations",json={**bad,"base_rev":ann.get("rev",0)})
    assert response.status_code == 422
    assert main._read_annotations(pid) == ann


def test_archive_recognizes_axis_schema_and_rejects_bad_confirmations():
    from project_archive import ArchiveError, takeoff_for_import
    document = {"sheets":[{"sheet_id":"plan.pdf","calibration_axes":axes()}]}
    restored, _ = takeoff_for_import(document,{"plan.pdf"})
    assert restored["sheets"][0]["calibration_axes"] == axes()
    document["sheets"][0]["calibration_axes"]["confirmed"] = 1
    with pytest.raises(ArchiveError): takeoff_for_import(document,{"plan.pdf"})


@pytest.mark.parametrize("rotation",[0,90,180,270])
def test_fractional_rotated_source_uses_both_confirmed_axes(project,rotation):
    import pdfdoc
    import store
    import hashlib
    pid, ann = authored(project)
    path = store.PROJECTS_DIR / pid / "source/plan.pdf"
    with pdfdoc.open() as pdf:
        page = pdf.new_page(width=320.25,height=220.75)
        page.set_rotation(rotation)
        pdf.save(path)
    store.update_project(pid,source_files=[{"name":"plan.pdf","sha256":hashlib.sha256(path.read_bytes()).hexdigest()}])
    result = check(pid)["shape_checks"][0]
    assert result["quantities"]["area_sf"] == 226.2246       # full precision; shown as 226.22
    assert result["quantities"]["perimeter_lf"] == (68.9 if rotation in (90,270) else 60.94)
    TestClient(main.app).post(f"/api/projects/{pid}/canvas/commit").raise_for_status()
    assert pipeline.load_model(pid).scope_items[0].measure.area_sf == 226.2246   # the measured value; lines round once


def test_axis_alternate_keeps_base_and_scenario_method_lineage_separate(project):
    from modules.estimator_guide.model import BidAlternate
    pid, ann = authored(project)
    client = TestClient(main.app)
    client.post(f"/api/projects/{pid}/canvas/commit").raise_for_status()
    model = pipeline.load_model(pid)
    model.alternates = [BidAlternate(id="extra",label="Authored extra area")]
    pipeline.save_model(pid,model)
    ann = main._read_annotations(pid)
    ann["shapes"].append({**copy.deepcopy(ann["shapes"][0]),"id":"extra-shape","alternate":"extra"})
    main._write_annotations(pid,ann,server_state=True)
    client.post(f"/api/projects/{pid}/canvas/commit").raise_for_status()
    scope = pipeline.load_model(pid).scope_items[0]
    assert scope.measure.area_sf == 32
    alternate = scope.alternate_measures[0]
    assert alternate.area_sf == 64
    assert alternate.quantity_metadata["area_sf"].method.id == "geometry.orthogonal_axes"
    assert alternate.quantity_metadata["area_sf"].geometry_refs == ["s","extra-shape"]


@pytest.mark.parametrize("role",["linear","surface_area"])
def test_actual_diagonal_run_uses_both_axis_scales_and_stated_height(project,role):
    pid, ann = authored(project)
    ann["conditions"][0]["measure_kind"] = "linear" if role == "linear" else "area"
    ann["conditions"][0]["height_ft"] = 8
    ann["shapes"][0].update(measure_role=role,verts_norm=[[.1,.1],[.3,.3]],height_ft=8)
    main._write_annotations(pid,ann,server_state=True)
    result = check(pid)["shape_checks"][0]
    assert result["quantities"]["perimeter_lf"] == 8.944272
    if role == "surface_area": assert result["quantities"]["area_sf"] == 71.554175
    TestClient(main.app).post(f"/api/projects/{pid}/canvas/commit").raise_for_status()
    measure = pipeline.load_model(pid).scope_items[0].measure
    if role == "linear": assert measure.perimeter_lf == 8.944272
    if role == "surface_area":
        assert measure.wall_sf == 71.554175
        assert measure.perimeter_lf is None  # A wall surface never creates base LF.


def test_axis_cutout_uses_both_confirmed_axes_through_publication(project):
    pid,ann=authored(project)
    ann['shapes'][0]['verts_norm_holes']=[[[.15,.15],[.2,.15],[.2,.2]]]
    main._write_annotations(pid,ann,server_state=True)
    client=TestClient(main.app)
    client.post(f'/api/projects/{pid}/canvas/commit').raise_for_status()
    assert pipeline.load_model(pid).scope_items[0].measure.area_sf == 31
    assert check(pid)['status']=='passed'
