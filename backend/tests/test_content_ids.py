"""Phase 1 — content-stable entity ids.

The core regression these pin: an id must depend on the entity's *content*, not
its list position, so a reparse that inserts/reorders entities leaves untouched
entities' ids unchanged. That's what keeps the issue_desk overlay, provenance and
estimator decisions bound across reparses. Plus the v2 migration: recompute ids
from each entity's own fields, rewire every FK, idempotent. No Claude, no network.
"""
from modules.estimator_guide import pipeline as P
from modules.estimator_guide.migrate import remap_ids_v2

_PDFS = [{"name": "a.pdf", "kind": "plan", "sha256": "x"}]


def _raw():
    return {
        "rooms": [
            {"number": "101", "name": "Office", "finish_tags": ["LVT-1"]},
            {"number": "102", "name": "Lobby", "finish_tags": ["CPT-1"]},
        ],
        "products": [
            {"role": "finish", "tag": "LVT-1", "name": "Mohawk LVT", "manufacturer": "Mohawk"},
            {"role": "finish", "tag": "CPT-1", "name": "Shaw Carpet", "manufacturer": "Shaw"},
        ],
        "scope_items": [
            {"finish_tag": "LVT-1", "room_numbers": ["101"]},
            {"finish_tag": "CPT-1", "room_numbers": ["102"]},
        ],
    }


def _ids(m):
    return {
        "rooms": [r.id for r in m.rooms],
        "products": [p.id for p in m.products],
        "scope": {s.finish_tag: s.id for s in m.scope_items},
    }


# ── ids are deterministic across re-assembly ─────────────────────────────────
def test_assemble_twice_identical_ids():
    a = P.assemble(_raw(), "p", "P", _PDFS)
    b = P.assemble(_raw(), "p", "P", _PDFS)
    assert _ids(a) == _ids(b)


def test_ids_are_content_keyed_not_positional():
    m = P.assemble(_raw(), "p", "P", _PDFS)
    # the room id is a hash of its number, not its index
    assert m.rooms[0].id == P._cid("R", "101")
    assert m.scope_items and all(s.id == P._cid("SI", s.finish_tag) for s in m.scope_items)


# ── the core regression: prepend an entity, existing ids must not shift ───────
def test_prepending_room_keeps_existing_ids():
    before = _ids(P.assemble(_raw(), "p", "P", _PDFS))
    raw2 = _raw()
    raw2["rooms"].insert(0, {"number": "100", "name": "Vestibule", "finish_tags": ["LVT-1"]})
    after = _ids(P.assemble(raw2, "p", "P", _PDFS))
    # 101 and 102 keep their ids; the new room is simply additional
    assert before["rooms"][0] in after["rooms"]    # 101
    assert before["rooms"][1] in after["rooms"]    # 102
    assert before["scope"] == after["scope"]        # scope ids unchanged
    assert len(after["rooms"]) == 3


def test_same_named_unnumbered_rooms_get_distinct_ids():
    raw = {"rooms": [{"name": "Closet", "finish_tags": []},
                     {"name": "Closet", "finish_tags": []}], "products": [], "scope_items": []}
    m = P.assemble(raw, "p", "P", _PDFS)
    ids = [r.id for r in m.rooms]
    assert len(ids) == len(set(ids))               # collision suffix kept them distinct
    assert ids[0] == P._cid("R", "Closet")          # first keeps the bare id


def test_fk_wiring_survives_content_ids():
    m = P.assemble(_raw(), "p", "P", _PDFS)
    room_ids = {r.id for r in m.rooms}
    for s in m.scope_items:
        assert all(rid in room_ids for rid in s.room_ids)   # scope->room FKs resolve
        if s.product_ref:
            assert s.product_ref in {p.id for p in m.products}


# ── migration: recompute + rewire + idempotent ───────────────────────────────
def test_migrate_remaps_and_resolves_all_fks():
    m = P.assemble(_raw(), "p", "P", _PDFS)
    # simulate an OLD model with position-based ids by hand-rewriting them
    old_room, old_scope = m.rooms[0].id, m.scope_items[0].id
    m.rooms[0].id = "R-office-0"
    for s in m.scope_items:
        s.room_ids = ["R-office-0" if x == old_room else x for x in s.room_ids]
    m.scope_items[0].id = "SI-lvt-1-0"
    m.audit.decisions.append({"ts": "t", "target": "scope_item", "id": "SI-lvt-1-0", "fields": {"reviewed": True}})

    remap_ids_v2(m)

    room_ids = {r.id for r in m.rooms}
    assert "R-office-0" not in room_ids                      # remapped away
    assert m.rooms[0].id == P._cid("R", "101")
    for s in m.scope_items:
        assert all(rid in room_ids for rid in s.room_ids)    # FKs rewired
    # the decision followed its scope item to the new id
    assert m.audit.decisions[-1]["id"] == P._cid("SI", "LVT-1")
    assert m.audit.version >= 2


def test_migrate_is_idempotent():
    m = P.assemble(_raw(), "p", "P", _PDFS)
    remap_ids_v2(m)
    snapshot = m.model_dump(by_alias=True)
    remap_ids_v2(m)
    assert m.model_dump(by_alias=True) == snapshot
