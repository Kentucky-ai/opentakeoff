"""merge_extractions now UNIONs rooms + products across legs (was primary-wholesale).
These lock the double-count SAFETY — critical for multi-building/multifamily sets where
rooms repeat across buildings."""
from modules.estimator_guide import extract_merge as EM


def _rooms(m):
    return [(r.get("building_number", ""), r.get("number"), r.get("area_sf")) for r in m["rooms"]]


def test_same_room_dedups_area_not_summed():
    m = EM.merge_extractions({"rooms": [{"number": "101", "area_sf": 200}]},
                             {"rooms": [{"number": "101", "perimeter_lf": 60}]})
    assert len(m["rooms"]) == 1
    assert m["rooms"][0]["area_sf"] == 200          # backfilled, never summed
    assert m["rooms"][0]["perimeter_lf"] == 60


def test_multifamily_same_number_different_building_kept_distinct():
    m = EM.merge_extractions({"rooms": [{"number": "101", "building_number": "A", "area_sf": 200}]},
                             {"rooms": [{"number": "101", "building_number": "B", "area_sf": 150}]})
    assert len(m["rooms"]) == 2
    assert {r["area_sf"] for r in m["rooms"]} == {200, 150}


def test_room_number_vs_name_normalizes_to_one():
    m = EM.merge_extractions({"rooms": [{"number": "101", "area_sf": 200}]},
                             {"rooms": [{"name": "Room 101", "area_sf": 200}]})
    assert len(m["rooms"]) == 1


def test_unkeyable_secondary_room_dropped():
    m = EM.merge_extractions({"rooms": [{"number": "101", "area_sf": 200}]},
                             {"rooms": [{"area_sf": 999}]})       # no number/name → can't dedup
    assert len(m["rooms"]) == 1                                   # not inflated


def test_finish_tags_unioned_across_legs():
    m = EM.merge_extractions({"rooms": [{"number": "101", "finish_tags": ["CPT-1"]}]},
                             {"rooms": [{"number": "101", "finish_tags": ["RB-1"]}]})
    assert set(m["rooms"][0]["finish_tags"]) == {"CPT-1", "RB-1"}


def test_products_dedup_by_tag_and_backfill():
    m = EM.merge_extractions({"products": [{"tag": "CPT-1", "manufacturer": "Shaw"}]},
                             {"products": [{"tag": "CPT 1", "color": "Gray"}]})
    assert len(m["products"]) == 1
    assert m["products"][0]["manufacturer"] == "Shaw" and m["products"][0]["color"] == "Gray"


def test_primary_empty_recovers_secondary_rooms():
    m = EM.merge_extractions({"rooms": []}, {"rooms": [{"number": "101", "area_sf": 150}]})
    assert len(m["rooms"]) == 1
