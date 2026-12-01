# Item Groups (grouped choose-one/all categories over a condition's populated
# components). Backend contract for the Conditions rebuild: recipe_defaults returns a
# `groups` array the frontend renders as named categories. Additive — components are
# unchanged; groups only reference them by index.
import main
from modules.estimator_guide.engines import takeoff as takeoff_engine

_TILE = [
    {"item": "Tile labor", "role": "labor"},
    {"item": "Tile field material", "role": "finish"},
    {"item": "Mapei Keraflex SG Gray (mortar)", "role": "sundry"},
    {"item": "Mapei Ultracolor Plus FA (grout)", "role": "sundry"},
    {"item": "Tile base", "role": "base"},
    {"item": "Substrate prep / skim", "role": "prep"},
]


def _all_indexes(groups):
    return sorted(i for g in groups for i in g["item_indexes"])


def test_explicit_groups_named_and_typed():
    recipe = {"groups": [
        {"name": "Thinset / Mortar", "select": "one",
         "items": ["Mapei Keraflex SG Gray (mortar)"], "spec_kind": "mortar"},
        {"name": "Grout", "select": "one",
         "items": ["Mapei Ultracolor Plus FA (grout)"], "spec_kind": "grout"},
    ]}
    groups = main._build_item_groups(_TILE, recipe)
    by = {g["name"]: g for g in groups}
    assert "Thinset / Mortar" in by and "Grout" in by
    assert by["Thinset / Mortar"]["select"] == "one"
    assert by["Thinset / Mortar"]["spec_kind"] == "mortar"
    # the mortar group points at the Keraflex line
    assert _TILE[by["Grout"]["selected_index"]]["item"] == "Mapei Ultracolor Plus FA (grout)"


def test_every_component_is_covered_exactly_once():
    # partial explicit groups → the rest fall to role-derived groups; nothing dropped/dup'd
    recipe = {"groups": [
        {"name": "Grout", "select": "one", "items": ["Mapei Ultracolor Plus FA (grout)"]},
    ]}
    groups = main._build_item_groups(_TILE, recipe)
    assert _all_indexes(groups) == list(range(len(_TILE)))


def test_auto_derive_buckets_by_role():
    comps = [
        {"item": "Labor", "role": "labor"},
        {"item": "Glue A", "role": "adhesive"},
        {"item": "Glue B", "role": "adhesive"},
        {"item": "Base", "role": "base"},
    ]
    groups = main._build_item_groups(comps, {})
    by = {g["name"]: g for g in groups}
    assert by["Adhesive"]["select"] == "one"
    assert len(by["Adhesive"]["item_indexes"]) == 2          # both adhesives → one choose-one group
    assert by["Labor"]["select"] == "all"


def test_transition_recipe_is_linear():
    # transition is its own condition (like base/stairs): linear (perimeter_lf). Its
    # profile comes from the documents, so the shipped recipe is the labor line only.
    r = takeoff_engine.load_recipes()["transition"]
    assert r["components"], "transition recipe has components"
    assert all(c.get("basis") == "perimeter_lf" for c in r["components"])
    assert all(c.get("role") == "labor" for c in r["components"])


def test_recipe_components_helper_builds_grouped_assembly():
    # _recipe_components powers both recipe_defaults and the "add condition from schedule"
    # endpoint — it must return the populated components + grouped categories, every
    # component covered by a group.
    comps, groups, recipe, sub = main._recipe_components("porcelain")
    assert [c["item"] for c in comps] == ["Tile labor"]
    assert [g["name"] for g in groups] == ["Labor"]
    assert _all_indexes(groups) == list(range(len(comps)))


def test_buildup_component_keeps_spec_at_commit():
    # spec (grout color, Schluter finish/size/shape, tile color…) must survive the
    # canvas-commit boundary into the worksheet — _Tolerant drops undeclared keys, so
    # this guards that spec stays a real field and reaches the estimate/PO.
    from modules.estimator_guide.model import BuildupComponent
    b = BuildupComponent(**{"item": "Mapei Ultracolor Plus FA (grout)", "role": "sundry",
                            "spec": "5 Chamois", "waste_pct": 0.0})
    assert b.spec == "5 Chamois"
