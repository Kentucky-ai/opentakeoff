"""Unpriced lines left out of the client copy as work by others (time-to-value round 4, item 1).

Six schedule lines with no price (CT, GWB and four door lines) held the bid gate red: only the Internal draft could be
downloaded. The gate now offers one click (never applied by itself): leave those lines out of the bid as work by others.
Pricing carries them as by_others, the client copy passes the gate for that reason and lists them under Exclusions,
the Internal draft still names every one in its review notes, and putting them back (Undo) returns the block.
Fictional projects and items only."""
import json
import re

import pytest
from fastapi.testclient import TestClient

import bid_gate
import main
import pricing as pricing_mod
import proposal_export as px
import store
from estimating_edits import apply, validate
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import takeoff
from modules.estimator_guide.model import EstimateLine, FlooringType, Measure, ScopeItem, WorksheetModel

PRICING = {"source": "test-feed", "stub": False, "currency": "USD", "flat": None, "items": {}, "by_role": {}, "note": ""}
RECORD = {"name": "Fictional Clinic", "gc": "Fictional Builders"}


def _model(project_id="p"):
    """SV-1 priced; CT, GWB and two door types with no price; CT's labor priced (a condition half priced)."""
    m = WorksheetModel(project_id=project_id)
    m.scope_items = [
        ScopeItem(id="s1", finish_tag="SV-1", flooring_type=FlooringType.sheet_vinyl, measure=Measure(area_sf=500.0)),
        ScopeItem(id="s2", finish_tag="CT", flooring_type=FlooringType.ceramic, measure=Measure(area_sf=200.0)),
        ScopeItem(id="s3", finish_tag="GWB", trade="drywall", measure=Measure(area_sf=900.0)),
        ScopeItem(id="s4", finish_tag="D1", trade="doors", measure=Measure(count=4.0)),
        ScopeItem(id="s5", finish_tag="D2", trade="doors", measure=Measure(count=2.0)),
    ]
    m.estimate_lines = [
        EstimateLine(id="EL1", item="SV-1 Field Material", role="finish", unit="sq ft", qty=500.0, finish_tag="SV-1", scope_item_ref="s1"),
        EstimateLine(id="EL2", item="Fictional ceramic tile", role="finish", unit="sq ft", qty=200.0, finish_tag="CT", scope_item_ref="s2"),
        EstimateLine(id="EL3", item="CT install labor", role="labor", unit="sq ft", qty=200.0, finish_tag="CT", scope_item_ref="s2"),
        EstimateLine(id="EL4", item="Gypsum board", role="finish", unit="sq ft", qty=900.0, finish_tag="GWB", scope_item_ref="s3"),
        EstimateLine(id="EL5", item="Hollow metal door", role="finish", unit="ea", qty=4.0, finish_tag="D1", scope_item_ref="s4"),
        EstimateLine(id="EL6", item="Door hardware set", role="finish", unit="ea", qty=2.0, finish_tag="D2", scope_item_ref="s5"),
    ]
    m.finish_price_overrides = {"sv-1 field material": 2.5}
    m.labor_rate_overrides = {"ct install labor": 4.0}
    return m


def _priced(model):
    return pricing_mod.price_model(model, PRICING)


def _ctx(model):
    return px.build_context(model, dict(RECORD), {}, _priced(model))


def _unpriced(ctx):
    return next((i for i in ctx["issues"] if i["key"] == "unpriced"), None)


def test_the_gate_offers_to_leave_the_unpriced_lines_out_and_never_does_it_by_itself():
    m = _model()
    ctx = _ctx(m)
    issue = _unpriced(ctx)
    assert issue and issue["severity"] == "block" and ctx["mode"] == "internal"
    action = issue["action"]
    assert action["kind"] == "leave_out_unpriced" and action["count"] == 4 == len(action["keys"])
    keys = {ln["line_key"] for ln in _priced(m)["lines"] if ln["extended"] is None}
    assert set(action["keys"]) == keys
    assert not m.line_overrides and ctx["left_out"] == {"keys": [], "items": []}   # offered, nothing written


def test_left_out_lines_pass_the_gate_print_as_exclusions_and_stay_in_the_internal_draft():
    m = _model()
    before = _priced(m)["totals"]["bid_total"]
    keys = _unpriced(_ctx(m))["action"]["keys"]
    validate("lines_by_others", None, {"keys": {k: True for k in keys}}, m)
    apply(m, "lines_by_others", None, {"keys": {k: True for k in keys}})
    priced = _priced(m)
    out = [ln for ln in priced["lines"] if ln.get("left_out")]
    assert len(out) == 4 and all(ln["by_others"] and ln["matched_by"] == "by_others" and ln["extended"] is None for ln in out)
    assert priced["totals"]["bid_total"] == before                       # nothing priced moved
    ctx = _ctx(m)
    assert _unpriced(ctx) is None and ctx["mode"] == "client"
    assert not [i for i in ctx["issues"] if i["severity"] == "block"]
    # plain names, never the condition's tag (tester 2026-12-15: "GWB — by others", "CT — by others")
    assert "Fictional ceramic tile — by others, not included" in ctx["exclusions"]
    assert "Gypsum board — by others, not included" in ctx["exclusions"]
    assert "Hollow metal door — by others, not included" in ctx["exclusions"]
    assert not any(re.search(r"\b(?:CT|GWB|D1|D2)\b", x) for x in ctx["exclusions"])
    assert sorted(ctx["left_out"]["keys"]) == sorted(keys)
    # CT's labor still prices: the condition stays in the bid, only its tile is excluded; GWB and the doors are by others
    by_tag = {c["tag"]: c for c in ctx["conditions"]}
    assert by_tag["CT"]["carried"] and by_tag["CT"]["allowance"] is None
    assert by_tag["GWB"]["allowance"] == px._BY_OTHERS and not by_tag["GWB"]["carried"]
    assert not any(i["key"] == "included_at_zero" for i in ctx["issues"])
    client = px.render_html(ctx)
    assert "Gypsum board — by others, not included" in client and "INTERNAL DRAFT" not in client
    assert "left out of the bid" not in client                            # the review note is the team's, not the GC's
    internal = px.render_html(px.as_internal(ctx))
    assert "INTERNAL DRAFT" in internal and "left out of the bid as work by others" in internal
    for name in ("CT: Fictional ceramic tile", "GWB: Gypsum board", "D1: Hollow metal door", "D2: Door hardware set"):
        assert name in internal


def test_putting_them_back_returns_the_block_as_it_was():
    m = _model()
    keys = _unpriced(_ctx(m))["action"]["keys"]
    apply(m, "lines_by_others", None, {"keys": {k: True for k in keys}})
    m.line_overrides[keys[0]]["qty"] = 7.0                                # another edit on the same line is kept
    apply(m, "lines_by_others", None, {"keys": {k: False for k in keys}})
    assert m.line_overrides == {keys[0]: {"qty": 7.0}}
    ctx = _ctx(m)
    assert _unpriced(ctx)["action"]["count"] == 4 and ctx["mode"] == "internal"
    assert not any("by others" in x for x in ctx["exclusions"])


def test_the_edit_refuses_a_malformed_request():
    import company_library
    m = _model()
    for fields in ({}, {"keys": {}}, {"keys": ["a"]}, {"keys": {"a": "yes"}}, {"keys": {"": True}}):
        with pytest.raises(company_library.LibraryError):
            validate("lines_by_others", None, fields, m)


@pytest.fixture
def client(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "projects/p1").mkdir(parents=True)
    (tmp_path / "projects/p1/project.json").write_text(json.dumps({"id": "p1", **RECORD}))
    m = _model("p1")
    takeoff.run_takeoff(m)            # the estimate as the app keeps it: the engine's own lines (labor rows included)
    pipeline.save_model("p1", m)
    return TestClient(main.app)


def test_the_click_and_its_undo_through_the_edit_route_and_the_gate(client):
    gate = client.get("/api/projects/p1/client-readiness").json()
    item = next(b for b in gate["blockers"] if b["key"] == "unpriced")
    keys = item["action"]["keys"]
    assert item["action"]["kind"] == "leave_out_unpriced" and len(keys) == item["action"]["count"] >= 4
    assert gate["left_out"]["keys"] == []
    r = client.post("/api/projects/p1/edit", json={"target": "lines_by_others", "fields": {"keys": {k: True for k in keys}}})
    assert r.status_code == 200, r.text
    gate = client.get("/api/projects/p1/client-readiness").json()
    assert not any(b["key"] == "unpriced" for b in gate["blockers"])
    assert sorted(gate["left_out"]["keys"]) == sorted(keys) and len(gate["left_out"]["items"]) == len(keys)
    lines = client.get("/api/projects/p1/priced-estimate").json()["lines"]
    assert sum(1 for ln in lines if ln.get("by_others")) == len(keys)
    r = client.post("/api/projects/p1/edit", json={"target": "lines_by_others", "fields": {"keys": {k: False for k in keys}}})
    assert r.status_code == 200, r.text
    gate = client.get("/api/projects/p1/client-readiness").json()
    assert any(b["key"] == "unpriced" for b in gate["blockers"]) and gate["left_out"]["keys"] == []
    bad = client.post("/api/projects/p1/edit", json={"target": "lines_by_others", "fields": {"keys": {"x": 1}}})
    assert bad.status_code == 400


def test_bid_gate_carries_the_left_out_lines():
    m = _model()
    keys = _unpriced(_ctx(m))["action"]["keys"]
    apply(m, "lines_by_others", None, {"keys": {keys[0]: True}})
    g = bid_gate.evaluate(readiness=None, ctx=_ctx(m))
    assert g["left_out"]["keys"] == [keys[0]]


def test_the_client_copy_reads_plain_names_and_leaves_the_left_out_work_off_its_inclusions():
    """Tester 2026-12-15 (proposal PDF): Inclusions saved by Fill from the scope still listed GWB and CT after they were left
    out as by others, a line named only by its tag printed as "GWB — by others", an unsized HVAC duct ("— Needs size") and
    the model's "(check)" marks printed, and the client copy carried the CONDITION and TAG columns."""
    m = _model()
    m.scope_items.append(ScopeItem(id="s6", finish_tag="Supply duct — Needs size", trade="mechanical",
                                   measure=Measure(perimeter_lf=40.0)))
    m.estimate_lines.append(EstimateLine(id="EL7", item="Supply duct (check)", role="material", unit="lf", qty=40.0,
                                         finish_tag="Supply duct — Needs size", scope_item_ref="s6"))
    m.estimate_lines[3] = m.estimate_lines[3].model_copy(update={"item": "GWB"})       # a line named only by its tag
    keys = _unpriced(_ctx(m))["action"]["keys"]
    apply(m, "lines_by_others", None, {"keys": {k: True for k in keys}})
    m.inclusions = ["Gypsum board", "Sheet vinyl: Lobby", "Supply duct", "Clean-up of our debris"]
    ctx = _ctx(m)
    assert "Gypsum board — by others, not included" in ctx["exclusions"]
    assert "GWB — by others, not included" not in ctx["exclusions"]
    assert ctx["inclusions"] == ["Sheet vinyl: Lobby", "Clean-up of our debris"]
    assert not any("needs size" in x.lower() or "(check)" in x for x in ctx["scope_by_tag"] + ctx["inclusions"])
    assert not any(x.split(":")[0] in ("GWB", "CT", "D1", "D2") for x in ctx["scope_by_tag"])
    client = px.render_html(ctx)
    assert ctx["mode"] == "client" and "<th>Condition</th>" not in client and "<th>Tag</th>" not in client
    internal = px.render_html(px.as_internal(ctx))
    assert "<th>Condition</th>" in internal and "<th>Tag</th>" in internal       # the estimator's draft keeps them


def test_a_scope_line_never_falls_back_to_the_tag():
    assert px.scope_text("GWB", "", "", "Office 101") == ""
    assert px.scope_text("R1", "Flex (check)", "", "") == "Flex"
    assert px.left_out_exclusions([{"left_out": True, "item": "CT", "finish_tag": "CT", "scope_item_ref": "s2"}],
                                  {"s2": "Fictional ceramic tile"}) == ["Fictional ceramic tile — by others, not included"]
