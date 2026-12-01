"""Sourcebook — the company's setting-materials data + the grout coverage formula.

Guards four invariants: the shipped vendor template is dollar-free and well-formed (it
is what every tenant copies), a tenant's workspace Sourcebook loads (and an empty one is
an absent feature, never an error), the grout formula reproduces the published TDS table
(±2%) across the full 1/32"–1/2" joint range, and the /api/sourcebook endpoint serves
the tenant's data. No Claude, no network.

`install_sourcebook` writes a small fictional Sourcebook + ladders into a workspace and
points the loader at it; the resolver/ladder/pricing tests import it from here.
"""
import functools
import json
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

import main
import store
from modules.estimator_guide import sourcebook as sb
from modules.estimator_guide.model import FlooringType

VALID_KINDS = {"mortar", "grout", "adhesive", "sheet_good", "fastener", "lumber",
               "primer", "self_leveler", "membrane", "base", "transition", "prep",
               "moisture_barrier", "trim", "seam_tape", "sealant", "sundry"}
FLOORING_VALUES = {ft.value for ft in FlooringType}
TEMPLATE = Path(sb.__file__).resolve().parent / "sourcebook" / "_TEMPLATE.yaml.example"

_TILE = ["ceramic", "porcelain", "stone"]
_ALL = ["lvt", "vct", "sheet_vinyl", "rubber", "carpet", "carpet_tile", "ceramic",
        "porcelain", "stone", "hardwood"]

# ── a fictional company Sourcebook ────────────────────────────────────────────────
FIXTURE_VENDORS = {
    "acme.yaml": {"vendor": "Acme Setting Materials", "products": [
        {"key": "acme/thinset", "name": "Acme Standard Thinset", "kind": "mortar", "tier": "good",
         "unit": "bag", "package": "50 lb bag", "flooring_types": _TILE, "tds_edition": "2025-01-01",
         "rate_card_key": "Acme Standard Thinset 50#",
         "trowels": [{"notch": '1/4"x3/8" sq', "min": 60, "max": 70}]},
        {"key": "acme/lite_lft", "name": "Acme Lite LFT Mortar", "kind": "mortar", "tier": "better",
         "unit": "bag", "package": "30 lb bag", "flooring_types": _TILE, "tds_edition": "2025-01-01",
         "datasheet_url": "https://example.com/acme/lite-lft.pdf",
         "trowels": [{"notch": '1/2"x1/2" sq', "min": 40, "max": 50}]},
        {"key": "acme/premium", "name": "Acme Premium Mortar", "kind": "mortar", "tier": "best",
         "unit": "bag", "package": "50 lb bag", "flooring_types": _TILE, "tds_edition": "2025-01-01",
         "trowels": [{"notch": '1/2"x1/2" sq', "min": 45, "max": 55}]},
        {"key": "acme/color_grout", "name": "Acme Color Grout", "kind": "grout", "unit": "bag",
         "package": "25 lb bag", "flooring_types": _TILE, "tds_edition": "2025-01-01",
         "grout_defaults": {"tile_l_in": 12, "tile_w_in": 24, "tile_t_in": 0.375,
                            "joint_in": 0.125, "bag_lbs": 25}},
        {"key": "acme/adhesive_100", "name": "Acme Adhesive 100", "kind": "adhesive", "unit": "gal",
         "package": "4 gal pail", "flooring_types": ["lvt", "carpet_tile"], "tds_edition": "2025-01-01",
         "trowels": [{"notch": '1/16" U-notch', "min": 180, "max": 200}]},
        {"key": "acme/adhesive_200", "name": "Acme Adhesive 200", "kind": "adhesive", "unit": "gal",
         "package": "4 gal pail", "flooring_types": ["lvt"], "tds_edition": "unverified",
         "note": "coverage carried from the sell sheet — verify against the data sheet",
         "trowels": [{"notch": '1/16" U-notch', "min": 150, "max": 150}]},
        {"key": "acme/primer", "name": "Acme Primer", "kind": "primer", "unit": "gal",
         "package": "1 gal jug", "flooring_types": _ALL, "tds_edition": "2025-01-01",
         "trowels": [{"notch": "roller", "min": 300, "max": 400}]},
        {"key": "acme/sheet_membrane", "name": "Acme Sheet Membrane", "kind": "membrane",
         "unit": "roll", "package": "323 sf roll", "flooring_types": _TILE, "tds_edition": "2025-01-01",
         "trowels": [{"notch": "roll", "min": 323, "max": 323}]},
        {"key": "acme/liquid_membrane", "name": "Acme Liquid Membrane", "kind": "membrane",
         "unit": "pail", "package": "3.5 gal pail", "flooring_types": _ALL, "tds_edition": "2025-01-01",
         "trowels": [{"notch": "two coats", "min": 175, "max": 200}]},
        {"key": "acme/uncoupling_mat", "name": "Acme Uncoupling Mat", "kind": "membrane",
         "unit": "roll", "package": "175 sf roll", "flooring_types": _TILE, "tds_edition": "2025-01-01",
         "trowels": [{"notch": "roll", "min": 175, "max": 175}]},
        {"key": "acme/sealant", "name": "Acme Silicone Sealant", "kind": "sealant", "unit": "tube",
         "package": "10.1 oz tube", "flooring_types": _ALL, "tds_edition": "2025-01-01",
         "sealant_defaults": {"cartridge_fl_oz": 10.1, "bead_w_in": 0.125}},
    ]},
    "sample_profiles.yaml": {"vendor": "Sample Profiles", "products": [
        {"key": "sample/reducer", "name": "Sample Aluminum Reducer", "kind": "transition", "unit": "lf",
         "package": "8 ft stick", "flooring_types": ["transition", "lvt", "porcelain"],
         "tds_edition": "2025-01-01"},
        {"key": "sample/t_molding", "name": "Sample T-Molding", "kind": "transition", "unit": "lf",
         "package": "8 ft stick", "flooring_types": ["transition", "lvt"], "tds_edition": "2025-01-01"},
    ]},
}

FIXTURE_LADDERS = {"version": 1, "ladders": [
    {"flooring_types": ["lvt"], "categories": [
        # rung order is the company's preference, never alphabetical
        {"category": "adhesive", "keys": ["acme/adhesive_200", "acme/adhesive_100"],
         "pending": [{"name": "Some Other Adhesive", "verify": "pull its TDS before laddering"}]},
        {"category": "primer", "keys": ["acme/primer"]},
        {"category": "caulk", "keys": ["acme/sealant"]},
    ]},
    {"flooring_types": _TILE, "categories": [
        {"category": "mortar", "keys": ["acme/lite_lft", "acme/thinset", "acme/premium"]},
        {"category": "grout", "keys": ["acme/color_grout"]},
        {"category": "membrane_waterproofing", "keys": ["acme/sheet_membrane"]},
        {"category": "membrane_uncoupling", "keys": ["acme/uncoupling_mat"]},
        {"category": "base", "keys": []},
    ]},
    # the wildcard block fills a category nothing above answered; it is always last
    {"flooring_types": ["any"], "categories": [
        {"category": "membrane_waterproofing", "keys": ["acme/liquid_membrane"]},
    ]},
]}


def install_sourcebook(root: Path, monkeypatch, vendors=None, ladders=None) -> Path:
    """Write a workspace Sourcebook under `root`/library/sourcebook and point the loader
    at it. The loader's directory is resolved at import and its read is cached, so the
    test gets its own path AND its own cache; both revert with `monkeypatch`."""
    d = Path(root) / "library" / "sourcebook"
    d.mkdir(parents=True, exist_ok=True)
    for name, data in (FIXTURE_VENDORS if vendors is None else vendors).items():
        (d / name).write_text(yaml.safe_dump(data, sort_keys=False))
    lad = FIXTURE_LADDERS if ladders is None else ladders
    if lad:
        (d / "ladders.yaml").write_text(yaml.safe_dump(lad, sort_keys=False))
    monkeypatch.setattr(sb, "_SOURCEBOOK_DIR", d)
    monkeypatch.setattr(sb, "load_sourcebook", functools.lru_cache(maxsize=1)(sb.load_sourcebook.__wrapped__))
    return d


def empty_sourcebook(root: Path, monkeypatch) -> None:
    """Point the loader at a workspace with no Sourcebook at all — a blank tenant."""
    monkeypatch.setattr(sb, "_SOURCEBOOK_DIR", Path(root) / "library" / "sourcebook")
    monkeypatch.setattr(sb, "load_sourcebook", functools.lru_cache(maxsize=1)(sb.load_sourcebook.__wrapped__))


@pytest.fixture
def sourcebook_ws(tmp_path, monkeypatch):
    return install_sourcebook(tmp_path, monkeypatch)


def _check_products(products):
    keys = [p["key"] for p in products]
    assert len(keys) == len(set(keys)), "duplicate product keys"
    for p in products:
        assert p.get("name") and p.get("unit"), p.get("key")
        assert p.get("package"), f"{p['key']}: missing package"
        assert p.get("kind") in VALID_KINDS, f"{p['key']}: kind {p.get('kind')!r}"
        assert set(p.get("flooring_types", [])) <= FLOORING_VALUES, p["key"]
        # unverified carried data must say so AND carry a verify note
        if p.get("tds_edition") == "unverified":
            assert p.get("note"), f"{p['key']}: unverified products need a verify note"
        # datasheet_url (optional) feeds the submittal package — must be a real http(s) link
        ds = p.get("datasheet_url")
        if ds is not None:
            assert isinstance(ds, str) and ds.startswith(("http://", "https://")), \
                f"{p['key']}: datasheet_url {ds!r} must be an http(s) URL"
        for t in p.get("trowels", []):
            assert t.get("notch"), p["key"]
            assert 0 < t["min"] <= t["max"], f"{p['key']}: {t['notch']}"
        # dollar-free guard — no price-shaped key anywhere in the payload
        blob = json.dumps(p).lower()
        for word in ("price", "cost", "usd", "$"):
            assert word not in blob, f"{p['key']}: pricing leaked into the sourcebook"


def test_the_shipped_template_is_well_formed_and_dollar_free():
    # every tenant starts a vendor file from the template, so it must pass the rules
    data = yaml.safe_load(TEMPLATE.read_text())
    assert data["vendor"] and data["products"]
    _check_products(data["products"])
    # mortars carry a tier; nothing else does
    assert all(p.get("tier") in {"good", "better", "best"} for p in data["products"] if p["kind"] == "mortar")
    assert not any(p.get("tier") for p in data["products"] if p["kind"] != "mortar")


def test_a_tenant_starts_with_an_empty_sourcebook(tmp_path, monkeypatch):
    empty_sourcebook(tmp_path, monkeypatch)
    assert sb.load_sourcebook() == {"vendors": []}
    assert sb.all_products() == []
    assert sb.load_ladders() == {"version": 0, "ladders": []}


def test_workspace_vendor_files_load_in_filename_order(sourcebook_ws):
    vendors = [v["vendor"] for v in sb.load_sourcebook()["vendors"]]
    assert vendors == ["Acme Setting Materials", "Sample Profiles"]
    _check_products(sb.all_products())
    # the template next to the vendor files is never loaded (wrong extension)
    (sourcebook_ws / "_TEMPLATE.yaml.example").write_text(TEMPLATE.read_text())
    sb.load_sourcebook.cache_clear()
    assert [v["vendor"] for v in sb.load_sourcebook()["vendors"]] == vendors


def test_tile_mortar_tiers_complete(sourcebook_ws):
    # The good/better/best ladder must be present among tile mortars, but additional
    # untiered mortars (carried pending a tier) are allowed.
    mortars = [p for p in sb.all_products()
               if p["kind"] == "mortar" and "porcelain" in p.get("flooring_types", [])]
    tiers = [p["tier"] for p in mortars if p.get("tier")]
    assert set(tiers) >= {"good", "better", "best"}, tiers
    assert all(t in {"good", "better", "best"} for t in tiers), tiers


def test_grout_formula_reproduces_tds_anchors():
    # Published grout TDS: 12x24x3/8" tile @ 1/8" joint = 207 sf/10 lb, 518 sf/25 lb
    assert sb.grout_coverage_sf_per_bag(12, 24, 0.375, 0.125, 10) == pytest.approx(207, rel=0.02)
    assert sb.grout_coverage_sf_per_bag(12, 24, 0.375, 0.125, 25) == pytest.approx(518, rel=0.02)
    # more TDS vectors from the same table (10 lb bag): 12x12x3/8 @ 1/8 = 156; 6x6x1/4 @ 1/16 = 233
    assert sb.grout_coverage_sf_per_bag(12, 12, 0.375, 0.125, 10) == pytest.approx(156, rel=0.02)
    assert sb.grout_coverage_sf_per_bag(6, 6, 0.25, 0.0625, 10) == pytest.approx(233, rel=0.02)


def test_grout_formula_full_joint_range():
    # linear in joint width → exact halving/doubling across 1/32"–1/2", monotonic decreasing
    at = lambda j: sb.grout_coverage_sf_per_bag(12, 24, 0.375, j, 25)
    assert at(1 / 32) == pytest.approx(at(1 / 16) * 2, rel=1e-9)
    assert at(0.5) == pytest.approx(at(0.25) / 2, rel=1e-9)
    joints = [1 / 32, 1 / 16, 1 / 8, 1 / 4, 3 / 8, 1 / 2]
    covs = [at(j) for j in joints]
    assert covs == sorted(covs, reverse=True)


def test_grout_formula_guards_bad_input():
    assert sb.grout_coverage_sf_per_bag(0, 24, 0.375, 0.125, 10) == 0.0
    assert sb.grout_coverage_sf_per_bag(12, 24, 0.375, -1, 10) == 0.0
    assert sb.grout_coverage_sf_per_bag(12, 24, None, 0.125, 10) == 0.0


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    return TestClient(main.app)


def test_endpoint_serves_sourcebook(client, sourcebook_ws):
    r = client.get("/api/sourcebook")
    assert r.status_code == 200
    body = r.json()
    assert {v["vendor"] for v in body["vendors"]} == {"Acme Setting Materials", "Sample Profiles"}
    assert body["ladders"] == FIXTURE_LADDERS["ladders"]


def test_endpoint_serves_an_empty_sourcebook(client, tmp_path, monkeypatch):
    empty_sourcebook(tmp_path / "blank", monkeypatch)
    r = client.get("/api/sourcebook")
    assert r.status_code == 200 and r.json() == {"vendors": [], "ladders": []}


def test_recipe_defaults_install_variant(client):
    """recipe-defaults is the LABOR reference (materials come from the documents): the
    install variant still selects its labor line, and nothing else."""
    base = client.get("/api/recipe-defaults/hardwood").json()
    slp = client.get("/api/recipe-defaults/hardwood?install=sleeper_staple").json()
    items = " · ".join(c["item"] for c in slp["components"])
    assert "staple" in items.lower() and "sleeper" not in items.lower()   # labor, not the sleepers
    assert all(c["role"] == "labor" for c in slp["components"] + base["components"])
    assert all(c["waste_pct"] == 0.0 for c in slp["components"])  # never auto-waste
    # unknown variant falls back to the base glue-down set
    fallback = client.get("/api/recipe-defaults/hardwood?install=nonsense").json()
    assert [c["item"] for c in fallback["components"]] == [c["item"] for c in base["components"]]
