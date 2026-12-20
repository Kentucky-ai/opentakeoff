"""A material's labor twin is its own, linked explicitly (same code, same name, "<name> labor", "<code>-L", as
library_drop.with_labor_twins pairs them), never the only labor item in its unit (time-to-value 2026-12-15, fictional:
CPT-1 took LVT-1's install labor). Without a twin nothing is attached; labor stays an offer (founder rule).
frontend lib/assemblies.js laborTwin says the same (scripts/test_labor_twin_explicit.mjs)."""
import condition_library as cl

LVT1 = {"id": "lvt1", "code": "LVT-1", "name": "Fictional luxury vinyl plank", "unit": "sf", "category": "material"}
CPT1 = {"id": "cpt1", "code": "CPT-1", "name": "Fictional carpet tile", "unit": "sf", "category": "material"}
LVT1L = {"id": "lvt1l", "code": "LVT-1", "name": "Fictional luxury vinyl plank install", "unit": "sf", "category": "labor"}
ITEMS = [LVT1, CPT1, LVT1L]


def test_the_only_labor_item_in_the_unit_is_not_a_twin():
    assert cl.labor_twin(CPT1, ITEMS) is None
    assert [x["id"] for x in cl.labor_choices(CPT1, ITEMS)] == ["lvt1l"], "offered, not attached"


def test_its_own_twin_goes_with_it():
    assert cl.labor_twin(LVT1, ITEMS)["id"] == "lvt1l"
    named = {"id": "n", "name": "Fictional carpet tile labor", "unit": "sf", "category": "labor"}
    assert cl.labor_twin(CPT1, [*ITEMS, named])["id"] == "n"
