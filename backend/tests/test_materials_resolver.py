"""Unified materials resolver (#61) — the contract the condition pickers wire to.

Pins the load-bearing invariants:
- `recommended` = the company's preference ladder, order VERBATIM (never resorted);
- every spread-rate recommendation carries TDS-verified coverage data — the
  auto-quantity gate (no guessed rates, ever);
- catalog keys are all namespaced `cat:` so downstream joins know the source;
- the response is DOLLAR-FREE even though the catalog feed carries prices;
- `q` filters both sections; unknown category = empty sections, never a 500.

The ladders and Sourcebook are the tenant's own; these tests run over the fictional
workspace Sourcebook in tests/test_sourcebook.py.
"""
import json
import re

import pytest
from fastapi.testclient import TestClient

import catalog
import config
import main
from modules.estimator_guide import materials_resolver, sourcebook
from test_sourcebook import install_sourcebook

# Mirrors tests/test_ladders.py: categories whose products convert measured qty →
# purchase qty via a spread rate (base/pad/tack_strip/protection are 1:1/per-piece).
SPREAD_RATE = {"adhesive", "mortar", "grout", "membrane_waterproofing",
               "membrane_uncoupling", "primer", "caulk", "base_adhesive"}

# ── fake vendor catalogs (WITH prices — proving the resolver strips them) ──────
MSI = {
    "vendor": "MSI", "currency": "USD", "source": "test",
    "families": [
        {"name": "LVT", "count": 2,
         "facets": ["Wear Layer", "Thickness", "Plank Size", "Product"],
         "facet_values": {},
         "items": [
             {"code": "", "name": "Nove", "description": "Nove: 9x48 6mil 2mm",
              "price": 0.65, "unit": "sf", "tier": "Truckload",
              "facets": {"Wear Layer": "6mil", "Thickness": "2mm",
                         "Plank Size": "9x48", "Product": "Nove"}},
             {"code": "", "name": "Prescott", "description": "Prescott: 7x48 12mil",
              "price": 1.25, "unit": "sf", "tier": "Any quantity",
              "facets": {"Wear Layer": "12mil", "Thickness": "2.5mm",
                         "Plank Size": "7x48", "Product": "Prescott"}}]},
        {"name": "Tile", "count": 1, "facets": ["Size", "Finish", "Product"],
         "facet_values": {},
         "items": [
             {"code": "", "name": "Carrara White",
              "description": "Carrara White 12x24 Matte", "price": 1.15,
              "unit": "sf", "tier": "Any quantity",
              "facets": {"Size": "12x24", "Finish": "Matte",
                         "Product": "Carrara White"}}]},
    ],
}
SCHLUTER = {
    "vendor": "Schlüter-Systems", "currency": "USD", "source": "test",
    "families": [
        {"name": "DITRA", "count": 1, "facets": ["Size"], "facet_values": {},
         "items": [{"code": "DITRA150", "description": "DITRA UNCOUPLING MEMBRANE 54 SF",
                    "price": 100.0, "unit": "ea", "discontinued": False,
                    "facets": {"Size": "54 sf"}}]},
        {"name": "SET", "count": 1, "facets": [], "facet_values": {},
         "items": [{"code": "SET253", "description": "SCHLUTER ALL-SET GRAY 50#",
                    "price": 30.0, "unit": "ea", "discontinued": False, "facets": {}}]},
        {"name": "SCHIENE", "count": 2, "facets": ["Size", "Material"], "facet_values": {},
         "items": [
             {"code": "A100M", "description": "SCHIENE ALUM 3/8\"", "price": 20.0,
              "unit": "ea", "discontinued": False,
              "facets": {"Size": "3/8\"", "Material": "Aluminum", "Finish": ""}},
             {"code": "A125OLD", "description": "SCHIENE ALUM 1/2\" DISCONTINUED",
              "price": 20.0, "unit": "ea", "discontinued": True, "facets": {}}]},
    ],
}


@pytest.fixture(autouse=True)
def _workspace_sourcebook(tmp_path, monkeypatch):
    install_sourcebook(tmp_path / "ws", monkeypatch)


@pytest.fixture
def fake_catalogs(tmp_path, monkeypatch):
    (tmp_path / "msi_catalog.json").write_text(json.dumps(MSI))
    (tmp_path / "schluter_catalog.json").write_text(json.dumps(SCHLUTER))
    monkeypatch.setattr(catalog, "DATA_DIR", tmp_path)


@pytest.fixture
def client(monkeypatch):
    return TestClient(main.app)


# ── ladder order preserved verbatim ───────────────────────────────────────────

def _ladder_keys(flooring, category):
    for block in sourcebook.load_ladders()["ladders"]:
        if flooring in block["flooring_types"]:
            for c in block["categories"]:
                if c["category"] == category:
                    return c.get("keys", [])
    return []


def test_recommended_is_the_ladder_verbatim():
    res = materials_resolver.resolve("adhesive", "lvt")
    assert [e["product_key"] for e in res["recommended"]] == _ladder_keys("lvt", "adhesive")
    res = materials_resolver.resolve("mortar", "porcelain")
    assert [e["product_key"] for e in res["recommended"]] == _ladder_keys("porcelain", "mortar")
    assert res["recommended"], "porcelain mortar ladder must not be empty"
    # the company's order, not the tier order or the alphabet
    assert [e["product_key"] for e in res["recommended"]] == ["acme/lite_lft", "acme/thinset", "acme/premium"]


def test_every_ladder_everywhere_survives_resolution_in_order():
    # every (flooring, category) with rungs resolves to the same keys, same order
    for block in sourcebook.load_ladders()["ladders"]:
        for fl in block["flooring_types"]:
            for c in block["categories"]:
                if not c.get("keys"):
                    continue
                got = [e["product_key"] for e in
                       materials_resolver.resolve(c["category"], fl)["recommended"]]
                assert got == c["keys"], f"{fl}/{c['category']} lost ladder order"


def test_spread_rate_recommendations_all_carry_verified_coverage():
    # the auto-quantity gate: a spread-rate rung without TDS data must not exist
    for block in sourcebook.load_ladders()["ladders"]:
        for fl in block["flooring_types"]:
            for c in block["categories"]:
                if c["category"] not in SPREAD_RATE:
                    continue
                for e in materials_resolver.resolve(c["category"], fl)["recommended"]:
                    assert e["coverage_verified"] is True, f"{e['product_key']} not gated"
                    assert (e.get("trowels") or e.get("coverage")
                            or e.get("grout_defaults") or e.get("sealant_defaults")), \
                        f"{e['product_key']} verified without rate data"


def test_recommended_entry_carries_the_contract_fields():
    e = materials_resolver.resolve("mortar", "porcelain")["recommended"][0]
    for field in ("product_key", "name", "manufacturer", "kind", "unit",
                  "coverage_verified", "spec_attrs", "datasheet_url", "source"):
        assert field in e, f"missing {field}"
    assert e["source"] == "sourcebook"
    assert (e["manufacturer"], e["tier"]) == ("Acme Setting Materials", "better")


# ── catalog section: namespacing, filtering, spec_attrs ───────────────────────

def test_catalog_keys_all_cat_namespaced(fake_catalogs):
    for cat_name, fl in (("finish", "lvt"), ("finish", "porcelain"),
                         ("mortar", "porcelain"), ("membrane_uncoupling", "porcelain"),
                         ("transition", "")):
        for e in materials_resolver.resolve(cat_name, fl)["catalog"]:
            assert e["product_key"].startswith("cat:"), e["product_key"]
    keys = [e["product_key"] for e in materials_resolver.resolve("finish", "lvt")["catalog"]]
    assert keys and all(k.startswith("cat:msi/") for k in keys)
    keys = [e["product_key"] for e in
            materials_resolver.resolve("membrane_uncoupling", "porcelain")["catalog"]]
    assert keys == ["cat:schluter/ditra150"]     # code-keyed, vendor aliased


def test_catalog_filtered_by_category_and_flooring(fake_catalogs):
    # lvt finish sees MSI LVT, never Tile — and vice versa
    lvt = materials_resolver.resolve("finish", "lvt")["catalog"]
    assert {e["family"] for e in lvt} == {"LVT"}
    tile = materials_resolver.resolve("finish", "porcelain")["catalog"]
    assert {e["family"] for e in tile} == {"Tile"}
    # no flooring → finish has no catalog fill (family is flooring-driven)
    assert materials_resolver.resolve("finish", "")["catalog"] == []
    # discontinued items never reach the picker
    schiene = materials_resolver.resolve("transition", "")["catalog"]
    assert "cat:schluter/a100m" in {e["product_key"] for e in schiene}
    assert "cat:schluter/a125old" not in {e["product_key"] for e in schiene}


def test_catalog_spec_attrs_autofill_and_no_verified_coverage(fake_catalogs):
    e = next(x for x in materials_resolver.resolve("finish", "lvt")["catalog"]
             if x["name"].startswith("Nove"))
    assert e["spec_attrs"]["plank_size"] == "9x48"
    assert e["spec_attrs"]["wear_layer"] == "6mil"
    assert e["coverage_verified"] is False       # no rate on the item → gated OFF
    assert e["unit"] == "sf"
    # empty facet values are dropped, not carried as ""
    a = next(x for x in materials_resolver.resolve("transition", "")["catalog"]
             if x["product_key"] == "cat:schluter/a100m")
    assert "finish" not in a["spec_attrs"] and a["spec_attrs"]["material"] == "Aluminum"


def test_kind_fallback_for_unladdered_categories():
    # transition has no ladder — the Sourcebook's curated profiles still lead
    rec = materials_resolver.resolve("transition", "transition")["recommended"]
    assert rec and all(e["kind"] == "transition" for e in rec)
    assert all(e["source"] == "sourcebook" for e in rec)
    assert [e["product_key"] for e in rec] == ["sample/reducer", "sample/t_molding"]


# ── dollar-free: the hard rule, asserted literally ────────────────────────────

def test_response_is_dollar_free(fake_catalogs, client):
    blobs = []
    for cat_name, fl in (("adhesive", "lvt"), ("mortar", "porcelain"),
                         ("grout", "ceramic"), ("finish", "lvt"),
                         ("finish", "porcelain"), ("transition", "transition"),
                         ("membrane_uncoupling", "porcelain")):
        r = client.get(f"/api/materials/for-category?category={cat_name}&flooring={fl}")
        assert r.status_code == 200
        blobs.append(r.text)
    blob = "\n".join(blobs).lower()
    assert not re.search(r"price|unit_cost|currency|extended|\$\d", blob), \
        "a dollar reached the resolver response"
    # the MSI price-break tier ("Truckload"/"Any quantity") is price data too
    assert "truckload" not in blob


# ── q filter, both sections ───────────────────────────────────────────────────

def test_q_filters_both_sections(fake_catalogs):
    res = materials_resolver.resolve("mortar", "porcelain", q="lite lft")
    assert [e["product_key"] for e in res["recommended"]] == ["acme/lite_lft"]
    assert res["catalog"] == []                  # ALL-SET doesn't match "lite lft"
    res = materials_resolver.resolve("mortar", "porcelain", q="all-set")
    assert res["recommended"] == []
    assert [e["product_key"] for e in res["catalog"]] == ["cat:schluter/set253"]
    # code search works (how estimators hunt Schlüter SKUs)
    res = materials_resolver.resolve("mortar", "porcelain", q="set253")
    assert [e["product_key"] for e in res["catalog"]] == ["cat:schluter/set253"]


# ── unknown inputs: empty sections, never a 500 ───────────────────────────────

def test_unknown_category_and_flooring_return_empty_not_500(fake_catalogs, client):
    r = client.get("/api/materials/for-category?category=warp_drive&flooring=lvt")
    assert r.status_code == 200
    body = r.json()
    assert body["recommended"] == [] and body["catalog"] == []
    # …and an empty resolution teaches the vocabulary (#89) instead of letting
    # a caller read wrong-word-empty as "no requirement"
    assert "adhesive" in body["known_categories"]
    r = client.get("/api/materials/for-category")                    # no params at all
    assert r.status_code == 200 and r.json() == {"recommended": [], "catalog": []}
    r = client.get("/api/materials/for-category?category=adhesive&flooring=klingon")
    assert r.status_code == 200
    assert r.json()["recommended"] == []         # unknown flooring = no ladder match


