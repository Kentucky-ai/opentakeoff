"""Labor-class subgroups + the manufacturer→supplier buying map. No Claude."""
import functools
import json

import pytest
import yaml
from fastapi.testclient import TestClient

import config
import main
import store
from modules.estimator_guide.engines import crossref, takeoff as takeoff_engine
from modules.estimator_guide.model import (
    FinishScheduleRow, FlooringType, Measure, ScopeItem, ScopeStatus, WorksheetModel,
)


def _scope(ft, labor_class="", area=1000):
    return ScopeItem(id=f"SI-{ft}-{labor_class or 'std'}", finish_tag=f"{ft.upper()}-1",
                     flooring_type=FlooringType(ft), labor_class=labor_class,
                     status=ScopeStatus.present, measure=Measure(area_sf=area))


def _labor_items(model, si_id):
    return [l.item for l in model.estimate_lines if l.scope_item_ref == si_id and l.role == "labor"]


def test_labor_class_labels_estimate_lines():
    m = WorksheetModel(project_id="p1")
    m.scope_items = [
        _scope("lvt", "herringbone"),
        _scope("lvt"),
        _scope("carpet_tile", "broadloom"),
    ]
    takeoff_engine.run_takeoff(m)
    assert _labor_items(m, "SI-lvt-herringbone") == ["Herringbone LVT Labor"]
    # standard install keeps the recipe's own label
    assert "Herringbone" not in " ".join(_labor_items(m, "SI-lvt-std"))
    assert _labor_items(m, "SI-carpet_tile-broadloom") == ["Broadloom Carpet Labor"]


def test_wall_tile_class_agrees_with_surface_mechanism():
    m = WorksheetModel(project_id="p1")
    si = _scope("porcelain", "wall")
    si.surface = "wall"   # commit sets this alongside labor_class="wall"
    m.scope_items = [si]
    takeoff_engine.run_takeoff(m)
    labor = _labor_items(m, si.id)
    assert labor and all(l == "Wall Tile Labor" for l in labor)


@pytest.fixture
def suppliers(tmp_path, monkeypatch):
    """The company's own buying map (workspace suppliers.yaml) — fictional names. The
    engine resolves the path at import and caches the read, so both are pinned here."""
    f = tmp_path / "suppliers.yaml"
    f.write_text(yaml.safe_dump({"suppliers": {
        "sample tile co": {"supplier": "Sample Distribution", "channel": "distributor"},
        "acme ceramics": {"supplier": "Acme Ceramics", "channel": "direct"},
        "example stone": {"supplier": "Example Stone Works", "channel": "direct"},
    }}))
    monkeypatch.setattr(crossref, "SUPPLIERS_FILE", f)
    monkeypatch.setattr(crossref, "_suppliers", functools.lru_cache(maxsize=1)(crossref._suppliers.__wrapped__))
    return f


def test_supplier_map_matches_substring(suppliers):
    assert crossref.supplier_for("Sample Tile Co USA") == {"supplier": "Sample Distribution", "channel": "distributor"}
    assert crossref.supplier_for("ACME CERAMICS")["supplier"].startswith("Acme")
    assert crossref.supplier_for("Example Stone")["channel"] == "direct"
    assert crossref.supplier_for("Some Unknown Mill") is None
    assert crossref.supplier_for("") is None


def test_a_tenant_with_no_supplier_map_names_no_supplier(tmp_path, monkeypatch):
    monkeypatch.setattr(crossref, "SUPPLIERS_FILE", tmp_path / "none.yaml")
    monkeypatch.setattr(crossref, "_suppliers", functools.lru_cache(maxsize=1)(crossref._suppliers.__wrapped__))
    assert crossref.supplier_for("Sample Tile Co") is None


def test_crossref_carries_supplier(suppliers):
    m = WorksheetModel(project_id="p1")
    m.finish_schedule = [FinishScheduleRow(id="FS-1", tag="CT-2", description="wall tile",
                                           manufacturer="Sample Tile Co", product="Harbor")]
    out = crossref.build_cross_reference(m)
    tag = next(t for t in out["tags"] if t["tag"] == "CT-2")
    assert tag["supplier"] == {"supplier": "Sample Distribution", "channel": "distributor"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    m = WorksheetModel(project_id="p1")
    m.scope_items = [_scope("lvt")]
    (tmp_path / "p1" / "model.json").write_text(json.dumps(m.model_dump(by_alias=True)))
    return TestClient(main.app), tmp_path


def test_commit_carries_labor_class_and_wall_surface(client):
    c, tmp = client
    ann = {
        "conditions": [
            {"id": "c1", "finish_tag": "CT-9", "color": "#000", "flooring_type": "porcelain", "labor_class": "wall"},
            {"id": "c2", "finish_tag": "LVT-9", "color": "#000", "flooring_type": "lvt", "labor_class": "herringbone"},
        ],
        "shapes": [
            {"id": "s1", "condition_id": "c1", "measure_role": "surface_area", "computed": {"area_sf": 200}},
            {"id": "s2", "condition_id": "c2", "measure_role": "floor_area", "computed": {"area_sf": 500}},
        ],
    }
    c.put("/api/projects/p1/canvas/annotations", json=ann)
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    ct = next(s for s in saved["scope_items"] if s["finish_tag"] == "CT-9")
    assert ct["labor_class"] == "wall" and ct["surface"] == "wall"
    lvt = next(s for s in saved["scope_items"] if s["finish_tag"] == "LVT-9")
    assert lvt["labor_class"] == "herringbone"
    assert any(l["item"] == "Herringbone LVT Labor" for l in saved["estimate_lines"])


def test_scope_item_edit_accepts_labor_class(client):
    c, tmp = client
    r = c.post("/api/projects/p1/edit", json={"target": "scope_item", "id": "SI-lvt-std",
                                              "fields": {"labor_class": "pattern"}})
    assert r.status_code == 200
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    si = next(s for s in saved["scope_items"] if s["id"] == "SI-lvt-std")
    assert si["labor_class"] == "pattern"


# ── one install-labor line per scope ─────────────────────────────────────────

def test_a_second_labor_line_keeps_its_own_name_and_rate():
    """`_LABOR_CLASS_LABEL` names the INSTALL labor for the bid sheet's own row —
    every entry in it is a way of installing the finish. An assembly can carry a
    second, different labor line: applying a waterproofing membrane is not inside the
    tile rate. Renaming that one too booked 757 SF of waterproofing onto Wall Tile
    Labor and priced it at the tile rate. Install labor is authored first — in the assembly
    and in the estimator's own build-up — so the first labor row takes the name."""
    from modules.estimator_guide.engines import takeoff
    from modules.estimator_guide.model import (
        BuildupComponent, FlooringType, Measure, ScopeItem, WorksheetModel,
    )

    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(
        id="SI-1", finish_tag="CT", flooring_type=FlooringType.ceramic,
        surface="wall", labor_class="wall", measure=Measure(area_sf=2657.0, wall_sf=2657.0),
        buildup=[
            BuildupComponent(item="Tile labor", role="labor", unit="sf", basis="area_sf"),
            BuildupComponent(item="Ceramic Tile (wall)", role="finish", unit="sf", basis="area_sf"),
            BuildupComponent(item="Waterproofing labor", role="labor", unit="sf",
                             basis="wall_sf", basis_qty=757.0),
        ])]
    labor = [l for l in takeoff.run_takeoff(m).estimate_lines if l.role == "labor"]
    assert [l.item for l in labor] == ["Wall Tile Labor", "Waterproofing labor"]
    assert labor[0].qty == 2657.0        # the install line, on the whole wall
    assert labor[1].qty == 757.0         # the membrane's own labor, on its own carrier


# ── stone is its own rate, thin brick is its own subgroup ─────────────────────

def test_stone_books_to_stone_labor_on_every_install():
    """"Stone needs its own labor amount": a stone floor, a stone wall and a stone
    pattern all book to Stone Labor — the per-project override bumps a job, the label
    never splits it back into tile rates."""
    m = WorksheetModel(project_id="p1")
    wall = _scope("stone", "wall")
    wall.surface = "wall"
    m.scope_items = [_scope("stone"), wall, _scope("stone", "pattern"), _scope("porcelain")]
    takeoff_engine.run_takeoff(m)
    assert _labor_items(m, "SI-stone-std") == ["Stone Labor"]
    assert _labor_items(m, "SI-stone-wall") == ["Stone Labor"]
    assert _labor_items(m, "SI-stone-pattern") == ["Stone Labor"]
    # the tile twins keep their own surface/pattern labels
    assert _labor_items(m, "SI-porcelain-std") == ["Tile Labor"]


def test_thin_brick_is_a_wall_subgroup_with_its_own_label():
    """Thin brick: its own rate, on a wall, whichever tile family filed it. The
    variant rides wall_sf like the wall branch, and a stone thin-brick line is thin
    brick, not stone."""
    recipes = takeoff_engine.load_recipes()
    for ft in ("ceramic", "porcelain", "stone"):
        assert "thin_brick" in recipes[ft].get("variants", {}), ft
    var = recipes["porcelain"]["variants"]["thin_brick"]
    for c in var["components"]:
        assert c.get("basis") == "wall_sf", f"{c['item']} is on {c.get('basis')}"
    assert [c["item"] for c in var["components"] if c["role"] == "labor"] == ["Thin brick labor"]
    assert "thin_brick" in takeoff_engine.WALL_LABOR_CLASSES
    m = WorksheetModel(project_id="p1")
    for ft in ("ceramic", "stone"):
        si = _scope(ft, "thin_brick")
        si.surface = "wall"
        si.measure = Measure(area_sf=300, wall_sf=300)
        m.scope_items.append(si)
    takeoff_engine.run_takeoff(m)
    assert _labor_items(m, "SI-ceramic-thin_brick") == ["Thin Brick Labor"]
    assert _labor_items(m, "SI-stone-thin_brick") == ["Thin Brick Labor"]
