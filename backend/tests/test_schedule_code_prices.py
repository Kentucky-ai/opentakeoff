"""A finish schedule's codes priced from the Library by code (time-to-value 2026-12-15, fictional): the finish schedule
made LVT, CPT, CT and GWB conditions with no price although the Library had LVT-1 and CPT-1, and the estimator priced
each by hand. schedule_assemblies.code_item: the item of the very code, else the ONE item of its tag family
(proposal_export.same_finish: LVT and LVP one family, LVT-1 and LVP-2 not); several are an offer (code_offer), never a
guess; labor is never what a code is priced with. The scope tables give them whether or not the row-word suggestions are
on (OTP_SCHEDULE_PRICING), which held the codes back too. frontend lib/libraryCodePrice.js says the same
(scripts/test_library_code_price.mjs)."""
import pytest
from fastapi.testclient import TestClient

import schedule_assemblies as sa

BOOK = {
    "lvt1": {"name": "Fictional luxury vinyl plank", "code": "LVT-1", "unit": "sf", "unit_cost": 4.25, "category": "material"},
    "lvt1l": {"name": "Fictional luxury vinyl plank install", "code": "LVT-1", "unit": "sf", "unit_cost": 1.1, "category": "labor"},
    "cpt1": {"name": "Fictional carpet tile", "code": "CPT-1", "unit": "sf", "unit_cost": 3.1, "category": "material"},
    "adh": {"name": "Fictional carpet adhesive", "code": "ADH-2", "unit": "gal", "unit_cost": 21, "category": "material"},
    "word": {"name": "Carpet", "unit": "sf", "unit_cost": 2, "category": "material"},
}


def test_the_item_of_the_very_code_prices_it():
    hit = sa.code_item("LVT-1", BOOK)
    assert hit["item_id"] == "lvt1" and hit["match"] == "code" and hit["unit"] == "sf" and hit["measure_kind"] == "area"
    assert sa.code_item("lvt 1", BOOK)["item_id"] == "lvt1", "case, dashes and spaces do not count"


def test_the_one_item_of_its_tag_family_prices_a_bare_code():
    assert sa.code_item("LVT", BOOK)["item_id"] == "lvt1"
    assert sa.code_item("LVT", BOOK)["match"] == "family"
    assert sa.code_item("CPT", BOOK)["item_id"] == "cpt1"
    assert sa.code_item("LVP", BOOK)["item_id"] == "lvt1", "LVT and LVP are one family (luxury vinyl)"
    assert sa.code_item("LVP-2", BOOK) is None, "LVT-1 and LVP-2 are not one finish"
    # nothing of its code or family: CT is not CPT, GWB has nothing, and a word ("Carpet") is no code
    assert sa.code_item("CT", BOOK) is None and sa.code_item("GWB", BOOK) is None
    assert sa.code_item("CARPET", BOOK) is None


def test_several_candidates_are_an_offer_never_a_guess():
    book = {**BOOK, "cpt10": {"name": "Fictional broadloom", "code": "CPT-10", "unit": "sf", "unit_cost": 5, "category": "material"}}
    assert sa.code_item("CPT", book) is None
    assert {o["item_id"] for o in sa.code_offer("CPT", book)} == {"cpt1", "cpt10"}
    # the code itself still names one: CPT-1 is not CPT-10
    assert sa.code_item("CPT-1", book)["item_id"] == "cpt1" and sa.code_offer("CPT-1", book) == []


def test_labor_is_never_the_price_of_a_code():
    assert sa.code_item("LVT-1", {"l": BOOK["lvt1l"]}) is None


def test_an_assembly_of_the_code_counts_as_one_candidate():
    asm = [{"id": "as1", "name": "LVT-1", "measure_kind": "area", "components": [{"item": "x"}]}]
    assert sa.code_item("LVT-1", {}, asm)["assembly_id"] == "as1"
    assert sa.code_item("LVT-1", BOOK, asm) is None and len(sa.code_offer("LVT-1", BOOK, asm)) == 2


def _finish_trades():
    return [{"trade": "flooring", "tables": [{"items": True, "kind": "room_finish", "title": "ROOM FINISH SCHEDULE", "headers": ["ROOM", "FLOOR", "WALLS"],
             "rows": [{"key": "101", "codes": ["LVT", "GWB"]}, {"key": "102", "codes": ["CPT", "CT"]}]}]}]


def test_annotate_codes_prices_the_finish_schedule():
    trades = _finish_trades()
    sa.annotate_codes(trades, [], BOOK)
    g = trades[0]["tables"][0]
    assert {c: h["item_id"] for c, h in g["code_prices"].items()} == {"LVT": "lvt1", "CPT": "cpt1"}
    assert "code_offers" not in g


@pytest.fixture
def client(tmp_path, monkeypatch):
    import config
    import costbook
    import main
    import plan_reading
    import project_record
    import scope_tables
    import store
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    monkeypatch.delenv("OTP_SCHEDULE_PRICING", raising=False)
    (tmp_path / "projects/p1").mkdir(parents=True)
    (tmp_path / "projects/p1/project.json").write_text('{"id": "p1", "name": "Fictional suite"}')
    for k, v in BOOK.items():
        costbook.put("items", k, v)
    monkeypatch.setattr(plan_reading, "allowed", lambda: True)
    monkeypatch.setattr(project_record, "load", lambda pdir: {"id": "p1"})
    monkeypatch.setattr(scope_tables, "build", lambda *a, **k: {"trades": _finish_trades()})
    return TestClient(main.app)


def test_the_scope_tables_price_finish_codes_with_the_word_suggestions_off(client):
    out = client.get("/api/projects/p1/scope-tables").json()
    g = out["trades"][0]["tables"][0]
    assert {c: h["item_id"] for c, h in g.get("code_prices", {}).items()} == {"LVT": "lvt1", "CPT": "cpt1"}
