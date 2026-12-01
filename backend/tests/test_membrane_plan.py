"""A sheet membrane (KERDI / DITRA) row with a roll_profile prices its figured CUT PLAN — roll engine P7.

The canvas (lib/membranes.js figureMembranePlans) nests every drop the floor regions need at the
membrane's roll width and buys each physical roll as the shortest stock length that holds its cuts;
it sends that as top-level `membrane_plans`, exactly like `roll_plans`. The commit checks the plan
still matches the rows and floor area it is committed against and books it onto
Measure.membrane_plans (+ Measure.band_lf); the estimate prints ONE LINE PER STOCK SIZE with no
waste % on top, and a KERDI-BAND row on basis band_lf buys the figured band +10% then whole rolls.
A plan that no longer matches (profile changed, area changed, incomplete) or is missing leaves the
row on its coverage WITH A NOTE — never silently.

The numbers are a hotel KING shower pan (19.06 SF × 36 units) what-if
from scripts/membrane_plan_report.mjs: 3 × KERDI 3'3" × 66' + 1 × 3'3" × 33' = 753 SF.
"""
import json
import math

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from conftest import put_ann
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import FlooringType, Measure, ScopeItem, WorksheetModel

PROFILE = {"preset": "kerdi_200", "seam_treatment": "overlap", "overlap_in": 2, "band_at_walls": True, "edge_in": 0,
           "direction": "auto", "rolls": [
               {"code": "KERDI200/10M", "width_in": 39, "length_ft": 33, "sf": 108, "label": "3'3\" × 33'"},
               {"code": "KERDI200/20M", "width_in": 39, "length_ft": 66, "sf": 215, "label": "3'3\" × 66'"},
               {"code": "KERDI200", "width_in": 39, "length_ft": 98.4167, "sf": 323, "label": "3'3\" × 98'5\""}]}
KERDI = {"key": "k", "item": "Schluter KERDI 200 (323 SF roll)", "role": "membrane", "unit": "roll", "basis": "area_sf",
         "coverage": 323, "waste_pct": 0.10, "sundry": True, "roll_profile": PROFILE}
BAND = {"key": "b", "item": "Schluter KERDI-BAND 5\" (98'5\" roll)", "role": "membrane", "unit": "roll", "basis": "band_lf",
        "coverage": 98.417, "waste_pct": 0.10, "sundry": True}
LABOR = {"key": "l", "item": "Tile labor", "role": "labor", "unit": "sf", "basis": "area_sf"}
NET = 19.06 * 36
PLAN = {"key": "solo:pan|membrane|schluter kerdi 200 (323 sf roll)|…", "cond_ids": ["pan"],
        "role": "membrane", "item": "Schluter KERDI 200 (323 SF roll)", "profiles": {"pan": PROFILE},
        "seam_treatment": "overlap", "width_in": 39,
        "rolls": [{"code": "KERDI200/20M", "width_in": 39, "length_ft": 66, "sf": 215, "label": "3'3\" × 66'", "count": 3},
                  {"code": "KERDI200/10M", "width_in": 39, "length_ft": 33, "sf": 108, "label": "3'3\" × 33'", "count": 1}],
        "order_sf": 753, "order_lf": 231, "cut_lf": 385.44, "net_sf": round(NET, 2),
        "lap_seam_lf": 192.72, "butt_seam_lf": 0, "perimeter_lf": 641.83, "band_lf": 641.83,
        "band_lf_by_cond": {"pan": 641.83}, "cuts": 72, "rooms": 1, "room_copies": 36}


def _cond(rows, mult=36):
    return {"id": "pan", "finish_tag": "PAN-K", "flooring_type": "ceramic", "multiplier": mult, "buildup": rows}


def _doc(plan=PLAN, rows=None, area=19.06, **over):
    doc = {"conditions": [_cond([dict(r) for r in (rows or [LABOR, KERDI, BAND])])],
           "shapes": [{"id": "s1", "condition_id": "pan", "sheet_id": "A.pdf#9", "measure_role": "floor_area",
                       "computed": {"area_sf": area, "perimeter_lf": 17.83}}]}
    if plan is not None:
        doc["membrane_plans"] = [plan]
    doc.update(over)
    return doc


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Membrane plan fixture"}))
    pipeline.save_model("p1", WorksheetModel(project_id="p1", scope_items=[
        ScopeItem(id="SI-pan", finish_tag="PAN-K", flooring_type=FlooringType("ceramic"), measure=Measure())]))
    return TestClient(main.app)


def _commit(c, doc):
    assert put_ann(c, doc).status_code == 200
    r = c.post("/api/projects/p1/canvas/commit")
    assert r.status_code == 200, r.text
    m = c.get("/api/projects/p1/model").json()
    si = next(s for s in m["scope_items"] if s["finish_tag"] == "PAN-K")
    return si, [l for l in m["estimate_lines"] if l["scope_item_ref"] == si["id"]]


def test_membrane_row_prices_one_line_per_stock_size(client):
    si, lines = _commit(client, _doc())
    [entry] = si["measure"]["membrane_plans"]
    assert entry["state"] == "figured" and entry["order_sf"] == 753 and entry["net_sf"] == pytest.approx(NET, abs=0.01)
    kerdi = [l for l in lines if "KERDI 200" in l["item"]]
    assert [(l["item"], l["qty"], l["unit"]) for l in kerdi] == [
        ("Schluter KERDI 200 (323 SF roll) — 3'3\" × 66' roll (215 SF)", 3.0, "roll"),
        ("Schluter KERDI 200 (323 SF roll) — 3'3\" × 33' roll (108 SF)", 1.0, "roll"),
    ], "one line per stock size, whole-roll counts — never ceil(686 ÷ 323) = 3 × 323"
    for l in kerdi:
        assert l["waste_pct"] == 0.0 and not l["needs_qty"]
        assert "membrane cut plan" in l["qty_note"] and "753 SF ordered" in l["qty_note"]
        assert any("waste is not added" in n for n in l["notes"]), "the row's 10% is named, not stacked"
        assert l["product_key"] == ""
    # the plan's band LF feeds the KERDI-BAND row: +10% then whole 98'5" rolls (consumables rule)
    assert si["measure"]["band_lf"] == pytest.approx(641.83)
    band = next(l for l in lines if "KERDI-BAND" in l["item"])
    assert band["qty"] == math.ceil(641.83 * 1.10 / 98.417) == 8
    # labor still reads the installed net
    labor = next(l for l in lines if l["role"] == "labor")
    assert labor["qty"] == pytest.approx(NET, abs=0.01)


def test_a_size_the_row_already_names_keeps_its_label_and_spec(client):
    plan = dict(PLAN, rolls=[{"code": "KERDI200", "width_in": 39, "length_ft": 98.4167, "sf": 323, "label": "3'3\" × 98'5\"", "count": 2},
                             {"code": "KERDI200/10M", "width_in": 39, "length_ft": 33, "sf": 108, "label": "3'3\" × 33'", "count": 1}],
                order_sf=754)
    rows = [LABOR, dict(KERDI, product_key="acme/sheet_membrane_200"), BAND]
    _, lines = _commit(client, _doc(plan=plan, rows=rows))
    own = next(l for l in lines if l["item"] == "Schluter KERDI 200 (323 SF roll)")
    assert own["qty"] == 2.0 and own["product_key"] == "acme/sheet_membrane_200", "joins the rate card it always did"
    other = next(l for l in lines if "33' roll" in l["item"])
    assert other["product_key"] == "", "a spec'd product names one size; another size is not priced under it"


def test_profile_changed_after_the_plan_leaves_the_coverage_row_with_a_note(client):
    changed = dict(KERDI, roll_profile=dict(PROFILE, overlap_in=3))
    si, lines = _commit(client, _doc(rows=[LABOR, changed, BAND]))
    [entry] = si["measure"]["membrane_plans"]
    assert entry["state"] == "stale" and "changed" in entry["note"]
    [kerdi] = [l for l in lines if "KERDI 200" in l["item"]]
    assert kerdi["qty"] == math.ceil(NET * 1.10 / 323), "back on its coverage — as before the profile existed"
    assert any("membrane roll plan not applied (stale)" in n for n in kerdi["notes"])
    assert si["measure"]["band_lf"] is None
    band = next(l for l in lines if "KERDI-BAND" in l["item"])
    assert band["needs_qty"], "no figured band → the band row flags, never guesses"


def test_area_changed_after_the_plan_is_stale(client):
    si, _ = _commit(client, _doc(area=25.0))
    assert si["measure"]["membrane_plans"][0]["state"] == "stale"
    assert "covers" in si["measure"]["membrane_plans"][0]["note"]


def test_no_plan_sent_is_missing_and_says_so(client):
    si, lines = _commit(client, _doc(plan=None))
    [entry] = si["measure"]["membrane_plans"]
    assert entry["state"] == "missing" and "open the takeoff canvas" in entry["note"]
    [kerdi] = [l for l in lines if "KERDI 200" in l["item"]]
    assert kerdi["qty"] == math.ceil(NET * 1.10 / 323)


def test_incomplete_plan_is_not_trusted(client):
    si, _ = _commit(client, _doc(plan=dict(PLAN, incomplete=True)))
    assert si["measure"]["membrane_plans"][0]["state"] == "incomplete"


def test_a_row_without_a_profile_is_exactly_as_before(client):
    plain = {k: v for k, v in KERDI.items() if k != "roll_profile"}
    si, lines = _commit(client, _doc(plan=None, rows=[LABOR, plain]))
    assert si["measure"]["membrane_plans"] == [] and si["measure"]["band_lf"] is None
    [kerdi] = [l for l in lines if "KERDI 200" in l["item"]]
    assert kerdi["qty"] == math.ceil(NET * 1.10 / 323) and kerdi["qty_note"] == ""


def test_roll_profile_survives_the_commit_boundary(client):
    si, _ = _commit(client, _doc())
    row = next(b for b in si["buildup"] if b["role"] == "membrane" and "KERDI 200" in b["item"])
    assert row["roll_profile"] == PROFILE


def test_propose_condition_edit_validates_roll_profile(client, monkeypatch):
    monkeypatch.setattr(config, "AGENT_TOKEN", "test-agent-token")
    hdr = {"X-Spline-Agent-Token": "test-agent-token"}
    agent = TestClient(main.app)
    agent.cookies.clear()   # the agent proposes: token header only, no human session
    assert put_ann(client, _doc(plan=None, rows=[LABOR])).status_code == 200
    bad = {"condition_id": "pan", "add": [{"item": "KERDI", "role": "membrane", "unit": "roll",
                                           "roll_profile": {"rolls": [{"width_in": 39, "length_ft": 0}]}}]}
    r = agent.post("/api/projects/p1/canvas/propose-condition-edit", json=bad, headers=hdr)
    assert r.status_code == 422 and "length_ft" in r.text
    priced = {"condition_id": "pan", "add": [{"item": "KERDI", "role": "membrane", "unit": "roll",
                                              "roll_profile": dict(PROFILE, unit_price=1.0)}]}
    r = agent.post("/api/projects/p1/canvas/propose-condition-edit", json=priced, headers=hdr)
    assert r.status_code == 422 and "quantities-only" in r.text
    ok = {"condition_id": "pan", "add": [{"item": "KERDI", "role": "membrane", "unit": "roll", "roll_profile": PROFILE}]}
    r = agent.post("/api/projects/p1/canvas/propose-condition-edit", json=ok, headers=hdr)
    assert r.status_code == 200, r.text
    ann = json.loads((store.PROJECTS_DIR / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    row = next(b for b in ann["conditions"][0]["buildup"] if b["item"] == "KERDI")
    assert row["roll_profile"] == PROFILE and row["origin"]["reviewed"] is False


# ── END SPLICES (at most one end splice per drop, membranes only) ─────
# The same KING pan what-if with splicing allowed (the preset default): the canvas lays the 72 drops
# on one endless roll and cuts it where that orders least — 1 × 66' + 7 × 23' = 740 SF, 6 drops each
# end-joined once (a 2" lap), 19.5 LF of splice (6 × the 39" drop width).
SPLICED = dict(PROFILE, max_splices_per_drop=1, splice_treatment="lap")
SPLICED_PLAN = dict(PLAN, profiles={"pan": SPLICED},
                    rolls=[{"code": "KERDI200/20M", "width_in": 39, "length_ft": 66, "sf": 215, "label": "3'3\" × 66'", "count": 1},
                           {"code": "KERDI200/7M", "width_in": 39, "length_ft": 23, "sf": 75, "label": "3'3\" × 23'", "count": 7}],
                    order_sf=740, order_lf=227, max_splices_per_drop=1, splice_treatment="lap", splices=6, splice_lf=19.5)


def test_a_spliced_plan_books_its_splices_as_their_own_count(client):
    si, lines = _commit(client, _doc(plan=SPLICED_PLAN, rows=[LABOR, dict(KERDI, roll_profile=SPLICED), BAND]))
    [entry] = si["measure"]["membrane_plans"]
    assert entry["state"] == "figured" and entry["order_sf"] == 740
    assert (entry["splices"], entry["splice_lf"], entry["splice_treatment"]) == (6, 19.5, "lap")
    kerdi = [l for l in lines if "KERDI 200" in l["item"]]
    assert [(l["item"], l["qty"]) for l in kerdi] == [
        ("Schluter KERDI 200 (323 SF roll) — 3'3\" × 66' roll (215 SF)", 1.0),
        ("Schluter KERDI 200 (323 SF roll) — 3'3\" × 23' roll (75 SF)", 7.0)]
    for l in kerdi:
        assert "end splices: 6 (19.5 LF, lapped)" in l["qty_note"], l["qty_note"]
        assert "one end splice" in l["rationale"]
    # a lap splice buys nothing more: the band row still reads the plan's band LF (perimeter only)
    assert si["measure"]["band_lf"] == pytest.approx(641.83)


def test_a_butt_band_splice_is_named_as_already_in_the_band(client):
    prof = dict(PROFILE, max_splices_per_drop=1, splice_treatment="butt_band")
    plan = dict(SPLICED_PLAN, profiles={"pan": prof}, splice_treatment="butt_band", band_lf=641.83 + 19.5,
                band_lf_by_cond={"pan": 661.33})
    si, lines = _commit(client, _doc(plan=plan, rows=[LABOR, dict(KERDI, roll_profile=prof), BAND]))
    assert si["measure"]["band_lf"] == pytest.approx(661.33), "the canvas folds butt+band splice LF into band_lf once"
    kerdi = next(l for l in lines if "KERDI 200" in l["item"])
    assert "butted under KERDI-BAND (in the band LF)" in kerdi["qty_note"]
    band = next(l for l in lines if "KERDI-BAND" in l["item"])
    assert band["qty"] == math.ceil(661.33 * 1.10 / 98.417) == 8


def test_an_unspliced_plan_says_nothing_about_splices(client):
    si, lines = _commit(client, _doc())
    [entry] = si["measure"]["membrane_plans"]
    assert entry["splices"] == 0 and "splice_treatment" not in entry
    assert all("end splices" not in l["qty_note"] for l in lines if "KERDI 200" in l["item"])


@pytest.mark.parametrize("bad, text", [
    ({"max_splices_per_drop": 2}, "max_splices_per_drop"),
    ({"max_splices_per_drop": True}, "max_splices_per_drop"),
    ({"max_splices_per_drop": "1"}, "max_splices_per_drop"),
    ({"splice_treatment": "weld"}, "splice_treatment"),
])
def test_propose_condition_edit_validates_the_splice_fields(client, monkeypatch, bad, text):
    monkeypatch.setattr(config, "AGENT_TOKEN", "test-agent-token")
    hdr = {"X-Spline-Agent-Token": "test-agent-token"}
    agent = TestClient(main.app)
    agent.cookies.clear()   # the agent proposes: token header only, no human session
    assert put_ann(client, _doc(plan=None, rows=[LABOR])).status_code == 200
    body = {"condition_id": "pan", "add": [{"item": "KERDI", "role": "membrane", "unit": "roll", "roll_profile": dict(PROFILE, **bad)}]}
    r = agent.post("/api/projects/p1/canvas/propose-condition-edit", json=body, headers=hdr)
    assert r.status_code == 422 and text in r.text
    ok = {"condition_id": "pan", "add": [{"item": "KERDI", "role": "membrane", "unit": "roll", "roll_profile": SPLICED}]}
    assert agent.post("/api/projects/p1/canvas/propose-condition-edit", json=ok, headers=hdr).status_code == 200


# ── walls (P8): a Surface run's membrane plan is checked against the WALL SF it covers ─────────
WALL_PLAN = dict(PLAN, key="solo:wt|…", cond_ids=["wt"], profiles={"wt": PROFILE},
                 rolls=[{"code": "KERDI200", "width_in": 39, "length_ft": 98.4167, "sf": 323, "label": "3'3\" × 98'5\"", "count": 1},
                        {"code": "KERDI200/7M", "width_in": 39, "length_ft": 23, "sf": 75, "label": "3'3\" × 23'", "count": 1}],
                 order_sf=398, net_sf=318.4, lap_seam_lf=100, band_lf=71.84, band_lf_by_cond={"wt": 71.84}, cuts=11,
                 wall_lf=31.84, inside_corners=4, outside_corners=0)


def _wall_doc(plan=WALL_PLAN, height=10):
    return {"conditions": [{"id": "wt", "finish_tag": "PAN-K", "flooring_type": "ceramic", "labor_class": "wall", "multiplier": 1,
                            "buildup": [dict(KERDI, basis="wall_sf"), BAND]}],
            "shapes": [{"id": "w1", "condition_id": "wt", "sheet_id": "A.pdf#1", "measure_role": "surface_area", "height_ft": height,
                        "computed": {"area_sf": round(31.84 * height, 2), "perimeter_lf": 31.84}}],
            **({"membrane_plans": [plan]} if plan else {})}


def test_wall_membrane_plan_books_on_the_wall_sf_with_its_corners(client):
    si, lines = _commit(client, _wall_doc())
    [entry] = si["measure"]["membrane_plans"]
    assert entry["state"] == "figured" and entry["wall_lf"] == pytest.approx(31.84) and entry["inside_corners"] == 4
    kerdi = [l for l in lines if "KERDI 200" in l["item"]]
    assert [(l["qty"], l["item"]) for l in kerdi] == [(1.0, "Schluter KERDI 200 (323 SF roll)"),
                                                       (1.0, "Schluter KERDI 200 (323 SF roll) — 3'3\" × 23' roll (75 SF)")]
    assert "31.84 LF of wall, 4 inside / 0 outside corners" in kerdi[0]["qty_note"]
    band = next(l for l in lines if "KERDI-BAND" in l["item"])
    assert band["qty"] == math.ceil(71.84 * 1.10 / 98.417) == 1


def test_wall_height_changed_after_the_plan_is_stale(client):
    si, _ = _commit(client, _wall_doc(height=11))
    assert si["measure"]["membrane_plans"][0]["state"] == "stale"
