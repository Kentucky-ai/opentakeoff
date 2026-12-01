"""Neutral views preserve saved engine values and do not invent provenance."""
import json
import math

import pytest

from modules.estimator_guide.model import BuildupComponent, Measure, ScopeItem, SourceInput, SpecLine, WorksheetModel
from modules.estimator_guide.scope_adapter import Measurement, project_view


def model(*items, **kwargs):
    return WorksheetModel(project_id="fictional", scope_items=list(items), **kwargs)


def view(value, record=None):
    return project_view(value.project_id, value, record or {}).model_dump()


def test_trade_identity_and_saved_dimensions_are_preserved_without_engine_math():
    value = model(
        ScopeItem(id="paint", trade="paint", finish_tag="P-1", surface="wall", measure=Measure(wall_sf=123.456)),
        ScopeItem(id="concrete", trade="concrete", finish_tag="P-1", measure=Measure(area_sf=90, volume_cy=4.5, params={"depth_ft": 1.35})),
        ScopeItem(id="electrical", trade="electrical", finish_tag="D-1", measure=Measure(count=12)),
        ScopeItem(id="legacy", finish_tag="CPT-1", measure=Measure(area_sf=0, perimeter_lf=31.125)),
    )
    original = value.model_dump()
    neutral = view(value)
    assert value.model_dump() == original
    by_id = {s["id"]: s for s in neutral["scopes"]}
    assert by_id["paint"]["trade"] == "paint" and by_id["concrete"]["trade"] == "concrete"
    assert by_id["paint"]["tag"] == by_id["concrete"]["tag"]
    assert by_id["legacy"]["trade_source"] == "legacy_default" and by_id["legacy"]["trade"] == "flooring"
    quantity = by_id["paint"]["measurements"][0]
    assert quantity["value"] == 123.456 and quantity["dimension"] == "area" and quantity["unit"] == "ft2"
    assert quantity["method"] is None and quantity["verification"] == "not_graded"
    volume = next(q for q in by_id["concrete"]["measurements"] if q["field"] == "volume_cy")
    assert volume["value"] == 4.5 and volume["unit"] == "yd3"
    assert by_id["concrete"]["parameters"] == {"depth_ft": 1.35}
    assert by_id["legacy"]["measurements"][0]["value"] == 0
    assert "count" in by_id["legacy"]["missing_measurements"]
    assert all(s["work_phase"] == "unspecified" for s in neutral["scopes"])


def test_order_net_and_current_plan_state_stay_separate():
    value = model(ScopeItem(id="roll", measure=Measure(area_sf=80, roll_net_sf=80, roll_order_sf=97.5,
                  roll_order_lf=8.125, roll_plan="stale", tile_order_sf=100, tile_plan="figured")))
    values = {m["field"]: m for m in view(value)["scopes"][0]["measurements"]}
    assert values["area_sf"]["value"] == values["roll_net_sf"]["value"] == 80
    assert values["roll_order_sf"]["value"] == 97.5 and not values["roll_order_sf"]["usable"]
    assert values["tile_order_sf"]["value"] == 100 and values["tile_order_sf"]["usable"]


@pytest.mark.parametrize("bad", (-1, math.inf, math.nan))
def test_invalid_legacy_measure_is_disclosed_without_mutating_the_original(bad):
    value = model(ScopeItem(id="bad", measure=Measure(area_sf=bad)))
    quantity = view(value)["scopes"][0]["measurements"][0]
    assert quantity["state"] == "invalid" and quantity["value"] is None and quantity["usable"] is False
    assert quantity["reason"]
    if math.isnan(bad):
        assert math.isnan(value.scope_items[0].measure.area_sf)
    else:
        assert value.scope_items[0].measure.area_sf == bad
    json.dumps(view(value), allow_nan=False)


def test_typed_unit_contract_rejects_a_length_with_an_area_unit():
    with pytest.raises(ValueError, match="dimension"):
        Measurement(field="perimeter_lf", dimension="length", unit="ft2", value=12, basis="perimeter", source="manual")


@pytest.mark.parametrize("current,lineage", (("a" * 64, "recorded"), ("b" * 64, "changed"), ("", "missing")))
def test_source_hashes_bind_to_recorded_inputs_but_never_claim_current_byte_verification(current, lineage):
    value = model(ScopeItem(id="scope", source_file="plan.pdf", source_sheet="A-1", source_page=3,
                            spec_line_refs=["spec", "unresolved"]),
                  source_inputs=[SourceInput(path="/fictional/source/plan.pdf", sha256="a" * 64)],
                  spec_lines=[SpecLine(id="spec", source_path="plan.pdf", page=3, text="Recorded specification text")])
    neutral = view(value, {"source_files": [{"name": "plan.pdf", "sha256": current}]})
    refs = neutral["scopes"][0]["evidence"]
    assert refs[0]["lineage"] == lineage and refs[0]["recorded_sha256"] == "a" * 64
    assert refs[1]["text"] == "Recorded specification text" and refs[1]["page"] == 3
    assert refs[2]["ref"] == "unresolved" and refs[2]["lineage"] == "missing"
    assert all(r["verified"] is False for r in refs)


def test_duplicate_document_basenames_do_not_pick_an_arbitrary_hash():
    value = model(ScopeItem(id="scope", source_file="plan.pdf"),
                  source_inputs=[SourceInput(path="plan.pdf", sha256="a" * 64)])
    refs = view(value, {"source_files": [{"name": "first/plan.pdf", "sha256": "a" * 64},
                                       {"name": "second/plan.pdf", "sha256": "b" * 64}]})["scopes"][0]["evidence"]
    assert refs[0]["lineage"] == "ambiguous" and refs[0]["current_manifest_sha256"] is None


def test_component_citation_details_are_preserved_and_detached_from_the_model():
    source = {"kind": "schedule", "ref": "row-1", "sheet_id": "plan.pdf#3", "sheet_label": "A-3",
              "bbox_norm": [0.1, 0.2, 0.3, 0.4], "highlights": [[0.1, 0.2, 0.3, 0.4]], "paragraph": "2", "text": "Source row"}
    value = model(ScopeItem(id="scope", buildup=[BuildupComponent(item="Fictional component", source=source)]))
    ref = view(value)["scopes"][0]["evidence"][0]
    assert ref["source_details"] == source
    ref["source_details"]["highlights"][0][0] = 0.9
    assert value.scope_items[0].buildup[0].source["highlights"][0][0] == 0.1


def test_native_sources_without_a_model_are_not_reported_as_a_missing_project():
    neutral = project_view("fictional", None, {"source_files": [{"name": "plan.pdf"}]}).model_dump()
    assert neutral["model_available"] is False and neutral["source_count"] == 1
    assert neutral["scopes"] == [] and neutral["verification"] == "not_graded"


def test_authenticated_read_keeps_legacy_cross_reference_and_saved_model_bytes(files):
    from fastapi.testclient import TestClient
    import main
    import store
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.engines.crossref import build_cross_reference
    pid = store.create_project("Fictional neutral adapter check")["id"]
    value = WorksheetModel(project_id=pid, scope_items=[ScopeItem(id="concrete", trade="concrete",
        finish_tag="SLAB-1", measure=Measure(volume_cy=4.5), buildup=[])])
    pipeline.save_model(pid, value, "Pat Manager")
    value.finish_price_overrides={'fictional fixture':100}
    pipeline.save_model(pid,value,'Pat Manager')
    before = pipeline.model_path(pid).read_bytes()
    expected = build_cross_reference(pipeline.load_model(pid))
    response = TestClient(main.app).get(f"/api/projects/{pid}/cross-reference")
    assert response.status_code == 200
    result = response.json()
    assert result['project_price_overrides']=={'material':{'fictional fixture':100},'labor':{},'installed':{}}
    assert {key: result[key] for key in expected} == expected
    quantity = result["neutral_scope"]["scopes"][0]["measurements"][0]
    assert quantity["value"] == 4.5 and quantity["dimension"] == "volume"
    assert pipeline.model_path(pid).read_bytes() == before


def _concrete_model(pid):
    from modules.estimator_guide import pipeline
    value = WorksheetModel(project_id=pid, scope_items=[ScopeItem(id="concrete", trade="concrete",
        finish_tag="SLAB-1", measure=Measure(volume_cy=4.5, source="manual"), buildup=[])])
    pipeline.save_model(pid, value, "Pat Manager")
    return pipeline.model_path(pid)


def test_neutral_view_leaks_no_flooring_vocabulary_for_explicit_generic_scope():
    value = model(ScopeItem(id="p", trade="paint", finish_tag="P-1", surface="wall", measure=Measure(wall_sf=10)),
                  ScopeItem(id="c", trade="concrete", finish_tag="S-1", measure=Measure(volume_cy=2)))
    out = view(value)
    # the legacy enum is retained only as lineage and stays "unknown" for explicit trades
    assert [r["legacy_flooring_type"] for r in out["scopes"]] == ["unknown", "unknown"]
    text = json.dumps(out).replace("legacy_flooring_type", "").lower()
    for word in ("carpet", "tile", "vct", "lvt", "base", "transition", "flooring"):
        assert word not in text, word


@pytest.fixture
def world(tmp_path, monkeypatch):
    from test_assistant_fake_transport import World
    return lambda script: World(tmp_path, monkeypatch, script)


from test_agent_runs import files
