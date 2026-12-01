"""Condition twins — what the SERVER has to get right about a family.

The inheritance rule itself is client-side (frontend/src/lib/variants.js, driven by
scripts/test_variants.mjs). Two things about it are the backend's problem, and both are
silently-wrong-bid bugs rather than crashes:

  1. A twin must reach the estimate as its OWN scope item. The commit groups conditions by
     resolved item, and `main.py` takes the FIRST non-empty build-up per group — so if two
     variants ever shared a finish tag, the 2nd floor's sealer and glue would just vanish while
     the quantities still added up. The distinct tag a twin is minted with is what prevents it;
     this pins that the two build-ups really do both survive.
  2. Variants of one finish book onto the SAME bid-sheet catalog row (same labor, same
     adhesive), and the tag cell used to be an assignment — so the sheet named only the last
     variant and read as though the other floor had been left out of the bid.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from conftest import put_ann
from modules.estimator_guide.model import (
    FlooringType, Measure, ScopeItem, ScopeStatus, WorksheetModel,
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Sample Office Building"}))
    m = WorksheetModel(project_id="p1", project_name="Sample Office Building")
    (tmp_path / "p1" / "model.json").write_text(json.dumps(m.model_dump(by_alias=True)))
    return TestClient(main.app), tmp_path


def _row(key, item, role, unit="gal", basis="area_sf", waste=0.0, **kw):
    return {"key": key, "item": item, "role": role, "unit": unit, "basis": basis,
            "waste_pct": waste, "src": "manual", **kw}


# A family: sheet vinyl on two decks. The finish row and the prep are shared (inherited);
# the moisture barrier is on grade only and the 2nd floor carries a primer and its own
# adhesive — the exact case the feature exists for.
FAMILY = {
    "conditions": [
        {"id": "c1", "finish_tag": "SV-1 — 1st Floor", "color": "#2f6f4f",
         "flooring_type": "sheet_vinyl", "family_id": "fam-1", "variant_label": "1st Floor",
         "buildup": [
             _row("b1", "sheet vinyl", "finish", unit="sf", waste=0.08),
             _row("b2", "Mapei Planipatch", "prep", unit="bag"),
             _row("b3", "epoxy MVB", "moisture_barrier"),
             _row("b4", "Adhesive - ECO 373 pressure sensitive", "adhesive"),
         ]},
        {"id": "c2", "finish_tag": "SV-1 — 2nd Floor", "color": "#2f6f4f",
         "flooring_type": "sheet_vinyl", "family_id": "fam-1", "variant_of": "c1",
         "variant_label": "2nd Floor", "buildup_dropped": ["b3"],
         "buildup": [
             _row("b1b", "sheet vinyl", "finish", unit="sf", waste=0.08, origin_key="b1", inherited=True),
             _row("b2b", "Mapei Planipatch", "prep", unit="bag", origin_key="b2", inherited=True),
             _row("b5", "Mapei Primer L", "primer"),
             _row("b6", "Adhesive - E-Grip III", "adhesive"),
         ]},
    ],
    "shapes": [
        {"id": "s1", "condition_id": "c1", "measure_role": "floor_area",
         "computed": {"area_sf": 4120, "perimeter_lf": 420}},
        {"id": "s2", "condition_id": "c2", "measure_role": "floor_area",
         "computed": {"area_sf": 3880, "perimeter_lf": 390}},
    ],
}


def test_family_fields_survive_the_round_trip(client):
    """No allow-list eats them: the doc is stored as written, so lineage persists."""
    c, _ = client
    assert put_ann(c, FAMILY).status_code == 200
    conds = c.get("/api/projects/p1/canvas/annotations").json()["conditions"]
    twin = next(x for x in conds if x["id"] == "c2")
    assert twin["variant_of"] == "c1"
    assert twin["family_id"] == conds[0]["family_id"] == "fam-1"
    assert twin["variant_label"] == "2nd Floor"
    assert twin["buildup_dropped"] == ["b3"]
    assert [r.get("inherited") for r in twin["buildup"]] == [True, True, None, None]
    assert [r.get("origin_key") for r in twin["buildup"]] == ["b1", "b2", None, None]


def test_each_variant_commits_to_its_own_scope_item_with_its_own_buildup(client):
    """The load-bearing one. Same family, distinct tags → two scope items, and NEITHER
    build-up is dropped. If a future change let twins share a tag, this fails."""
    c, _ = client
    put_ann(c, FAMILY)
    r = c.post("/api/projects/p1/canvas/commit")
    assert r.status_code == 200
    model = c.get("/api/projects/p1/model").json()
    items = {si["finish_tag"]: si for si in model["scope_items"]}
    assert set(items) == {"SV-1 — 1st Floor", "SV-1 — 2nd Floor"}
    first, second = items["SV-1 — 1st Floor"], items["SV-1 — 2nd Floor"]
    assert first["id"] != second["id"]
    assert round(first["measure"]["area_sf"]) == 4120
    assert round(second["measure"]["area_sf"]) == 3880
    # each carries ITS materials — the sealer split is the whole point
    firsts = {b["item"] for b in first["buildup"]}
    seconds = {b["item"] for b in second["buildup"]}
    assert "epoxy MVB" in firsts and "epoxy MVB" not in seconds
    assert "Mapei Primer L" in seconds and "Mapei Primer L" not in firsts
    assert "Adhesive - ECO 373 pressure sensitive" in firsts
    assert "Adhesive - E-Grip III" in seconds
    # the inherited rows are identical on both, which is what "following the family" means
    assert "sheet vinyl" in firsts and "sheet vinyl" in seconds


def test_estimate_explodes_both_variants(client):
    """Both floors reach the estimate lines, tagged, so nothing rolls up invisibly."""
    c, _ = client
    put_ann(c, FAMILY)
    c.post("/api/projects/p1/canvas/commit")
    model = c.get("/api/projects/p1/model").json()
    tags = {ln.get("finish_tag") for ln in model.get("estimate_lines") or []}
    assert {"SV-1 — 1st Floor", "SV-1 — 2nd Floor"} <= tags
    items = [(ln.get("finish_tag"), ln.get("item")) for ln in model["estimate_lines"]]
    assert ("SV-1 — 2nd Floor", "Mapei Primer L") in items
    assert ("SV-1 — 1st Floor", "epoxy MVB") in items


def test_duplicate_endpoint_mints_a_linked_twin(client):
    """The agent-facing mint (MCP duplicate_condition). One shot: link, copy, own tag."""
    c, _ = client
    put_ann(c, FAMILY)
    r = c.post("/api/projects/p1/canvas/duplicate-condition",
               json={"condition_id": "c1", "variant_label": "3rd Floor"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["finish_tag"] == "SV-1 — 3rd Floor"
    assert body["variant_of"] == "c1"
    assert body["inherited_rows"] == 4
    conds = c.get("/api/projects/p1/canvas/annotations").json()["conditions"]
    twin = next(x for x in conds if x["id"] == body["condition_id"])
    assert twin["family_id"] == "fam-1"                      # joined the family already there
    assert all(r_["inherited"] for r_ in twin["buildup"])     # every row still follows c1
    assert {r_["origin_key"] for r_ in twin["buildup"]} == {"b1", "b2", "b3", "b4"}
    assert {r_["key"] for r_ in twin["buildup"]}.isdisjoint({"b1", "b2", "b3", "b4"}), "fresh keys"
    assert "scope_item_id" not in twin, "a copy never inherits the source's reconciliation link"
    assert "buildup_dropped" not in twin, "tombstones are per-condition history, never inherited"


def test_duplicate_refuses_a_colliding_label_and_a_missing_one(client):
    """A twin without its own tag would lose its build-up at commit, so this is a hard stop."""
    c, _ = client
    put_ann(c, FAMILY)
    dup = c.post("/api/projects/p1/canvas/duplicate-condition",
                 json={"condition_id": "c1", "variant_label": "2nd Floor"})
    assert dup.status_code == 409 and "already tagged" in dup.json()["detail"]
    assert c.post("/api/projects/p1/canvas/duplicate-condition",
                  json={"condition_id": "c1"}).status_code == 422
    assert c.post("/api/projects/p1/canvas/duplicate-condition",
                  json={"condition_id": "nope", "variant_label": "x"}).status_code == 404
    # and nothing was written on any of the refusals
    assert len(c.get("/api/projects/p1/canvas/annotations").json()["conditions"]) == 2


def test_duplicate_by_tag_and_labelling_the_original(client):
    """Resolve by tag for a caller with no id, and label the pair as a set in one step."""
    c, _ = client
    put_ann(c, {"conditions": [
        {"id": "c9", "finish_tag": "LVT-1", "flooring_type": "lvt",
         "buildup": [_row("z1", "LVT field", "finish", unit="sf")]},
    ], "shapes": []})
    r = c.post("/api/projects/p1/canvas/duplicate-condition",
               json={"tag": "LVT-1", "variant_label": "Level 2", "label_original": "Level 1"})
    assert r.status_code == 200, r.text
    conds = {x["finish_tag"]: x for x in c.get("/api/projects/p1/canvas/annotations").json()["conditions"]}
    assert set(conds) == {"LVT-1 — Level 1", "LVT-1 — Level 2"}
    assert conds["LVT-1 — Level 1"]["variant_label"] == "Level 1"
    assert "variant_of" not in conds["LVT-1 — Level 1"], "the original is still the root"
    assert conds["LVT-1 — Level 2"]["variant_of"] == "c9"
    # twinning a twin composes off the BASE tag — suffixes never stack
    r2 = c.post("/api/projects/p1/canvas/duplicate-condition",
                json={"condition_id": r.json()["condition_id"], "variant_label": "Level 3"})
    assert r2.json()["finish_tag"] == "LVT-1 — Level 3"


def test_duplicate_leaves_an_agents_pencil_behind(client):
    """A proposed ADD is not a real row yet, and a review decision belongs to the row it was
    made on — neither may ride inheritance into a twin (that would put unreviewed material
    into a bid through the back door)."""
    c, _ = client
    pencil_add = _row("p1r", "proposed leveler", "self_leveler")
    pencil_add["origin"] = {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": False, "op": "add"}
    marked = _row("p2r", "epoxy MVB", "moisture_barrier")
    marked["origin"] = {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": False, "op": "remove"}
    put_ann(c, {"conditions": [
        {"id": "c8", "finish_tag": "SV-2", "flooring_type": "sheet_vinyl",
         "buildup": [_row("k1", "sheet vinyl", "finish", unit="sf"), pencil_add, marked]},
    ], "shapes": []})
    r = c.post("/api/projects/p1/canvas/duplicate-condition",
               json={"condition_id": "c8", "variant_label": "2nd Floor"})
    twin = next(x for x in c.get("/api/projects/p1/canvas/annotations").json()["conditions"]
                if x["id"] == r.json()["condition_id"])
    items = {b["item"] for b in twin["buildup"]}
    assert "proposed leveler" not in items, "a pencilled ADD does not exist yet"
    assert "epoxy MVB" in items, "a row marked for removal is still real, so it travels"
    assert all("origin" not in b for b in twin["buildup"]), "but no pending proposal travels"


def test_split_endpoint_freezes_the_rows_and_keeps_the_family(client):
    c, _ = client
    put_ann(c, FAMILY)
    r = c.post("/api/projects/p1/canvas/split-condition", json={"condition_id": "c2"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["split"] is True and body["frozen_rows"] == 2 and body["family_id"] == "fam-1"
    twin = next(x for x in c.get("/api/projects/p1/canvas/annotations").json()["conditions"]
                if x["id"] == "c2")
    assert "variant_of" not in twin
    assert "buildup_dropped" not in twin
    assert twin["family_id"] == "fam-1", "still groups and subtotals with its siblings"
    assert all("inherited" not in b and "origin_key" not in b for b in twin["buildup"])
    assert [b["item"] for b in twin["buildup"]] == [
        "sheet vinyl", "Mapei Planipatch", "Mapei Primer L", "Adhesive - E-Grip III"], "frozen where they stood"
    # idempotent: splitting a root is a no-op, not an error
    again = c.post("/api/projects/p1/canvas/split-condition", json={"condition_id": "c2"})
    assert again.status_code == 200 and again.json()["split"] is False


def test_bidsheet_lists_each_variant_on_its_own_tagged_lines(tmp_path):
    """Variants of one finish print as their own lines, each carrying its own tag — a
    reader can see both floors are in the bid, and the labor sums to both."""
    import openpyxl
    import bidsheet_export as bx
    from modules.estimator_guide.engines import takeoff

    m = WorksheetModel(project_id="p1", project_name="Sample Office Building")
    m.scope_items = [
        ScopeItem(id="SI-a", finish_tag="SV-1 — 1st Floor", flooring_type=FlooringType.lvt,
                  status=ScopeStatus.present, measure=Measure(area_sf=4120)),
        ScopeItem(id="SI-b", finish_tag="SV-1 — 2nd Floor", flooring_type=FlooringType.lvt,
                  status=ScopeStatus.present, measure=Measure(area_sf=3880)),
    ]
    takeoff.run_takeoff(m)
    out = str(tmp_path / "bid.xlsx")
    summary = bx.export(m, out)
    assert summary["out"] == out
    ws = openpyxl.load_workbook(out, data_only=False)[bx.SHEET]
    start = bx.builtin_mapping()["lines"]["start_row"]
    rows = [(ws.cell(row=r, column=1).value, ws.cell(row=r, column=2).value, ws.cell(row=r, column=3).value,
             ws.cell(row=r, column=9).value) for r in range(start, start + summary["lines_written"])]
    tags = {t for _, t, _, kind in rows if kind}
    assert {"SV-1 — 1st Floor", "SV-1 — 2nd Floor"} <= tags
    labor = [q for _, t, q, kind in rows if kind == "Labor" and isinstance(q, (int, float))]
    assert labor and round(sum(labor)) == 8000


