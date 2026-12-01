"""Preference ladders (library/sourcebook/ladders.yaml in the tenant workspace).

A tenant's ladders are its own data, so these tests run the loader and the resolver over
a fictional workspace Sourcebook (tests/test_sourcebook.py) and pin the invariants that
keep unverified data out of the takeoff math:
- every laddered key resolves to a real Sourcebook product;
- quantity-bearing categories only ladder products that carry TDS coverage data
  (trowels/coverage, or grout_defaults / sealant_defaults for a rate computed from
  published geometry — tile+joint for grout, the bead for a sealant);
- kit products awaiting TDS verification live in `pending` as name+verify notes,
  never as keys;
- the `any` wildcard block fills only what no finish-specific block answered.
"""
import pytest

from modules.estimator_guide import materials_resolver as mr
from modules.estimator_guide import sourcebook
from test_sourcebook import FIXTURE_LADDERS, empty_sourcebook, install_sourcebook

# Categories whose products convert measured qty → purchase qty via a spread rate.
# base/pad/tack_strip/protection are 1:1, per-piece, or roll goods — no rate needed.
SPREAD_RATE = {"adhesive", "mortar", "grout", "membrane_waterproofing",
               "membrane_uncoupling", "primer", "caulk", "base_adhesive"}
KNOWN_TYPES = {"lvt", "vct", "sheet_vinyl", "rubber", "carpet", "carpet_tile",
               "ceramic", "porcelain", "stone", "hardwood", "any"}


def check_ladders(ladders: list[dict], products: list[dict]) -> None:
    """The rules a company's ladders.yaml must satisfy against its own Sourcebook."""
    by_key = {p["key"]: p for p in products}
    for block in ladders:
        for ft in block["flooring_types"]:
            assert ft in KNOWN_TYPES, f"unknown flooring_type {ft}"
        for cat in block["categories"]:
            keys = cat.get("keys", [])
            assert len(keys) == len(set(keys)), f"duplicate rung in {cat['category']}"
            for key in keys:
                assert key in by_key, f"{cat['category']}: {key} not in Sourcebook"
                if cat["category"] in SPREAD_RATE:
                    p = by_key[key]
                    assert (p.get("trowels") or p.get("coverage")
                            or p.get("grout_defaults") or p.get("sealant_defaults")), \
                        f"{key} laddered in {cat['category']} without TDS coverage data"
            for pend in cat.get("pending", []):
                assert pend.get("name") and pend.get("verify"), \
                    f"{cat['category']}: pending entry needs name + verify note"
                assert pend["name"] not in by_key, "pending must be a product NAME, never a key"
    wild = [i for i, b in enumerate(ladders) if "any" in b["flooring_types"]]
    assert wild in ([], [len(ladders) - 1]), "the wildcard block must be the last one"


@pytest.fixture
def ws(tmp_path, monkeypatch):
    return install_sourcebook(tmp_path, monkeypatch)


def test_the_workspace_ladders_load_and_pass_the_rules(ws):
    data = sourcebook.load_ladders()
    assert data["version"] == 1 and data["ladders"] == FIXTURE_LADDERS["ladders"]
    check_ladders(data["ladders"], sourcebook.all_products())


def test_a_tenant_with_no_ladders_resolves_nothing(tmp_path, monkeypatch):
    empty_sourcebook(tmp_path, monkeypatch)
    assert sourcebook.load_ladders() == {"version": 0, "ladders": []}
    assert mr._ladder_keys("mortar", "porcelain") == []


@pytest.mark.parametrize("bad, why", [
    ({"category": "mortar", "keys": ["acme/nope"]}, "not in Sourcebook"),
    ({"category": "mortar", "keys": ["acme/thinset", "acme/thinset"]}, "duplicate rung"),
    ({"category": "mortar", "keys": [], "pending": [{"name": "X"}]}, "verify note"),
    ({"category": "mortar", "keys": [], "pending": [{"name": "acme/thinset", "verify": "v"}]},
     "never a key"),
])
def test_the_rules_catch_a_broken_rung(ws, bad, why):
    ladders = [{"flooring_types": ["porcelain"], "categories": [bad]}]
    with pytest.raises(AssertionError, match=why):
        check_ladders(ladders, sourcebook.all_products())


def test_a_spread_rate_rung_without_coverage_is_refused(ws):
    products = sourcebook.all_products() + [{"key": "acme/no_rate", "name": "No Rate", "kind": "mortar"}]
    ladders = [{"flooring_types": ["porcelain"], "categories": [{"category": "mortar", "keys": ["acme/no_rate"]}]}]
    with pytest.raises(AssertionError, match="without TDS coverage"):
        check_ladders(ladders, products)


def test_the_wildcard_block_is_last_and_never_shadows_a_real_rung(ws):
    """`any` FILLS a category nothing above answered; it must not replace one. The
    file order is the whole mechanism (materials_resolver._ladder_keys returns on the
    first block that has both the type and the category), so a wildcard placed above
    a real rung would silently reroute that type's products. Waterproofing is why the
    wildcard exists: a membrane is substrate work, not a tile product."""
    # tile keeps ITS waterproofing rung, and every other finish gets the wildcard's
    assert mr._ladder_keys("membrane_waterproofing", "ceramic") == ["acme/sheet_membrane"]
    for ft in ("lvt", "carpet_tile", "vct", "sheet_vinyl", "rubber", "hardwood"):
        assert mr._ladder_keys("membrane_waterproofing", ft) == ["acme/liquid_membrane"], ft
    # and it does not invent rungs for categories it does not carry
    assert mr._ladder_keys("adhesive", "lvt")[0] == "acme/adhesive_200"
    assert mr._ladder_keys("mortar", "hardwood") == []
