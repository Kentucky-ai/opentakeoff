"""Resolver vocabulary aliases (#89/#90) — synonyms land on the ladder's real
categories instead of returning a silent empty.

Pins:
- setting_material is flooring-aware: mortar under tile, adhesive under
  resilient/wood, BOTH searched when no flooring context is given;
- "membrane" fans out to membrane_uncoupling + membrane_waterproofing (ladder
  order preserved within each, dedup by product_key);
- an unknown category returns known_categories so the caller self-corrects —
  an agent must never read empty-because-wrong-word as "no requirement";
- aliases are reported via resolved_category so the caller learns the real vocab.

Catalog is patched empty — these tests pin the ladder/Sourcebook side only,
independent of the gitignored vendor books — over the fictional workspace Sourcebook
in tests/test_sourcebook.py.
"""
import pytest

import catalog
from modules.estimator_guide import materials_resolver
from test_sourcebook import install_sourcebook


@pytest.fixture(autouse=True)
def _no_catalog(monkeypatch):
    monkeypatch.setattr(catalog, "list_families", lambda: [])


@pytest.fixture(autouse=True)
def _workspace_sourcebook(tmp_path, monkeypatch):
    install_sourcebook(tmp_path, monkeypatch)


def test_setting_material_under_tile_is_mortar():
    out = materials_resolver.resolve("setting_material", "ceramic")
    assert out["resolved_category"] == ["mortar"]
    assert out["recommended"] == materials_resolver.resolve("mortar", "ceramic")["recommended"]
    assert out["recommended"], "ceramic mortar ladder must not be empty"


def test_setting_material_under_resilient_is_adhesive():
    out = materials_resolver.resolve("setting_material", "lvt")
    assert out["resolved_category"] == ["adhesive"]
    assert out["recommended"] == materials_resolver.resolve("adhesive", "lvt")["recommended"]
    assert out["recommended"], "lvt adhesive ladder must not be empty"


def test_setting_material_without_flooring_searches_both():
    out = materials_resolver.resolve("setting_material")
    assert out["resolved_category"] == ["mortar", "adhesive"]


def test_membrane_fans_out_to_both_membrane_categories():
    out = materials_resolver.resolve("membrane", "ceramic")
    assert out["resolved_category"] == ["membrane_uncoupling", "membrane_waterproofing"]
    both = (materials_resolver.resolve("membrane_uncoupling", "ceramic")["recommended"]
            + materials_resolver.resolve("membrane_waterproofing", "ceramic")["recommended"])
    keys = [e["product_key"] for e in out["recommended"]]
    assert keys, "membrane fan-out must surface the membrane ladders"
    # dedup by product_key, alias order preserved
    assert keys == list(dict.fromkeys(e["product_key"] for e in both))
    assert keys == ["acme/uncoupling_mat", "acme/sheet_membrane"]


def test_unknown_category_teaches_the_vocabulary():
    out = materials_resolver.resolve("sorcery", "lvt")
    assert out["recommended"] == [] and out["catalog"] == []
    known = out["known_categories"]
    assert "adhesive" in known and "mortar" in known and "setting_material" in known


def test_spaces_normalize_to_underscores():
    spaced = materials_resolver.resolve("setting material", "ceramic")
    assert spaced["resolved_category"] == ["mortar"]
