"""A company's cost codes follow the trades it picked (e2e round 2, 2026-10-31, P0-2).

Every company used to be seeded with Flooring, Painting, Carpentry, Concrete, Electrical, Plumbing and General
conditions codes, so a roofing + electrical company read Flooring first and had no Roofing code at all. The library is
now seeded with the CSI codes of the picked trades plus General's, re-seeded when the trades change, and a code the
company made, edited or uses is never removed.
"""
import json
import re
from pathlib import Path

import pytest

import costbook
import settings
import store
import trade_catalog

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _own_projects(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    (tmp_path / "projects").mkdir()
    return tmp_path / "projects"


def _codes():
    return {row["code"]: row for row in costbook.load()["cost_codes"].values()}


def _trades_of(codes):
    return {row["trade"] for row in codes.values()}


def test_the_server_and_the_picker_offer_the_same_standard_codes():
    js = (ROOT / "frontend/src/lib/costCodes.js").read_text()
    block = js[js.index("TRADE_CODE_SETS = {"):js.index("};", js.index("TRADE_CODE_SETS = {"))]
    parsed = {}
    for m in re.finditer(r'(?:"([^"]+)"|([a-z]+)):\s*\[(.*?)\]\s*\](?=,\s*(?:"|[a-z]+:|$)|,?\s*$)', block, re.S):
        trade = m.group(1) or m.group(2)
        parsed[trade] = tuple(re.findall(r'\["([^"]+)", "([^"]+)"\]', m.group(3) + "]"))
    assert parsed == trade_catalog.COST_CODES
    # every catalog trade and General has its set
    assert set(trade_catalog.COST_CODES) == {t.id for t in trade_catalog.TRADES} | {"general"}


def test_a_roofing_and_electrical_company_gets_its_own_codes_and_no_flooring():
    settings.update_settings(trades_in_scope=["roofing", "electrical"])
    codes = _codes()
    assert {"07 54 00", "07 62 00", "26 05 33", "26 27 26", "01 00 00"} <= set(codes)
    assert _trades_of(codes) == {"General", "Roofing", "Electrical"}
    assert not any(row["name"] in ("Flooring", "Painting", "Carpentry") for row in codes.values())
    # the Library read (and the estimate's cost-code list) shows the same
    assert {row["trade"] for row in costbook.summary()["cost_codes"]} == {"General", "Roofing", "Electrical"}


def test_no_trades_picked_seeds_general_only_never_flooring():
    codes = _codes()
    assert _trades_of(codes) == {"General"}


def test_adding_and_removing_a_trade_keeps_what_the_company_made_or_uses(_own_projects):
    settings.update_settings(trades_in_scope=["roofing"])
    costbook.put("cost_codes", "mine", {"name": "Fictional roof warranty", "code": "RW-1", "trade": "Roofing"})
    assert "07 54 00" in _codes() and "RW-1" in _codes()   # the first write keeps the seeded codes
    settings.update_settings(trades_in_scope=["roofing", "electrical"])
    assert "26 27 26" in _codes(), "a new trade's standard codes are added"
    by_code = {row["code"]: cid for cid, row in costbook.load()["cost_codes"].items()}
    # an edited standard code and one a project line uses are the company's now
    costbook.put("cost_codes", by_code["26 51 00"], {"name": "Lighting (our wording)", "code": "26 51 00", "trade": "Electrical"})
    project = _own_projects / "p-elec"
    project.mkdir()
    (project / "model.json").write_text(json.dumps({"cost_code_overrides": {"fixture": by_code["26 24 16"]}}))
    costbook.put("items", "wire", {"name": "Fictional wire", "unit": "lf", "unit_cost": 1, "cost_code": by_code["26 05 19"]})
    settings.update_settings(trades_in_scope=["roofing"])
    codes = _codes()
    assert "26 27 26" not in codes and "26 05 33" not in codes, "untouched, unused codes of a dropped trade go"
    assert {"26 51 00", "26 24 16", "26 05 19"} <= set(codes), "edited, project-used and item-used codes stay"
    assert "RW-1" in codes and "07 54 00" in codes


def test_a_library_seeded_the_old_way_follows_the_trades_on_its_next_read(_own_projects):
    old = {kind: {} for kind in costbook.KINDS}
    old["cost_codes"] = costbook._legacy_seed_rows()
    used = next(cid for cid, row in old["cost_codes"].items() if row["name"] == "Painting")
    old["items"]["paint"] = {"id": "paint", "name": "Fictional paint", "unit": "gal", "unit_cost": 1.0, "category": "material",
                             "cost_code": used, "aliases": [], "code": "", "vendor": "", "taxable": True,
                             "suggested_waste": 0, "coverage": None, "hours_per_unit": None}
    costbook.lib._write_json(costbook._path(), old)
    json_path = Path(settings._path())
    json_path.write_text(json.dumps({"trades_in_scope": ["roofing", "electrical"]}))
    summary = costbook.summary()
    names = {row["name"] for row in summary["cost_codes"]}
    assert "Flooring" not in names and "Carpentry" not in names and "General conditions" not in names
    assert "Painting" in names, "a seeded code an item uses is kept"
    assert {"Thermoplastic membrane roofing", "Wiring devices", "General requirements"} <= names
    # once in step, a read changes nothing
    before = costbook.revision()
    costbook.summary()
    assert costbook.revision() == before


def test_a_code_the_company_keyed_in_by_number_is_not_doubled():
    costbook.put("cost_codes", "ours", {"name": "Our TPO code", "code": "075400", "trade": "Roofing"})
    settings.update_settings(trades_in_scope=["roofing"])
    tpo = [row for row in costbook.load()["cost_codes"].values() if costbook._digits(row["code"]) == "075400"]
    assert [row["id"] for row in tpo] == ["ours"]
