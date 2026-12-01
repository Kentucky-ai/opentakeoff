"""Finish-tag cross-reference — tag → schedule row + rooms + scope + coverage status."""
from modules.estimator_guide.engines import crossref
from modules.estimator_guide.model import (
    FinishScheduleRow, FlooringType, ProductRef, Room, ScopeItem, WorksheetModel,
)


def _model():
    m = WorksheetModel(project_id="p")
    m.finish_schedule = [
        FinishScheduleRow(id="FS-1", tag="CPT-1", description="Carpet tile", manufacturer="Shaw", source_sheet="A-601"),
        FinishScheduleRow(id="FS-2", tag="LVT-2", description="Luxury vinyl", source_sheet="A-601"),  # scheduled, unscoped
    ]
    m.rooms = [
        Room(id="r1", number="101", name="Lobby", area_sf=500.0, finish_tags=["CPT-1"]),
        Room(id="r2", number="102", name="Corridor", area_sf=300.0, finish_tags=["CPT-1"]),
        Room(id="r3", number="103", name="Break", area_sf=120.0, finish_tags=["RB-9"]),   # used, not scheduled
    ]
    m.scope_items = [ScopeItem(id="s1", finish_tag="CPT-1", flooring_type=FlooringType.carpet_tile, room_ids=["r1", "r2"]),
                     ScopeItem(id="s2", finish_tag="RB-9", room_ids=["r3"])]
    m.products = [ProductRef(id="pr1", finish_tag="CPT-1", name="Shaw Contract", manufacturer="Shaw", role="finish")]
    return m


def test_tag_maps_to_rooms_and_area():
    xref = crossref.build_cross_reference(_model())
    by_tag = {t["tag"]: t for t in xref["tags"]}
    cpt = by_tag["CPT-1"]
    assert cpt["status"] == "ok"
    assert cpt["room_count"] == 2
    assert {r["number"] for r in cpt["rooms"]} == {"101", "102"}
    assert cpt["area_sf"] == 800.0
    assert cpt["product"]["manufacturer"] == "Shaw"
    assert cpt["schedule"]["source_sheet"] == "A-601"


def test_scheduled_but_unscoped_flagged():
    xref = crossref.build_cross_reference(_model())
    lvt = next(t for t in xref["tags"] if t["tag"] == "LVT-2")
    assert lvt["status"] == "scheduled_not_scoped"
    assert lvt["room_count"] == 0


def test_a_scheduled_tag_placed_in_rooms_with_no_scope_item_is_not_scoped():
    """Oakwood 103/113, live: PTW1/PTW2 (porcelain wall tile) sat on the schedule and in two
    rooms each with no scope item, and graded "ok" — the UI chipped them green "Scoped" while
    the canvas could not offer them and this row's add-as-condition control (gated on
    scheduled_not_scoped) stayed hidden. Rooms are provenance; only a scope item is scope."""
    m = _model()
    m.finish_schedule.append(
        FinishScheduleRow(id="FS-3", tag="PTW-1", description="Porcelain Tile (Wall)", location="Walls"))
    m.rooms.append(Room(id="r4", number="104", name="Bath", area_sf=60.0, finish_tags=["PTW-1"]))
    xref = crossref.build_cross_reference(m)
    ptw = next(t for t in xref["tags"] if t["tag"] == "PTW-1")
    assert ptw["status"] == "scheduled_not_scoped"   # NOT "ok"
    assert ptw["room_count"] == 1                    # the rooms are still reported
    assert ptw["scope_item_ids"] == []


def test_used_but_not_scheduled_flagged():
    xref = crossref.build_cross_reference(_model())
    rb = next(t for t in xref["tags"] if t["tag"] == "RB-9")
    assert rb["status"] == "scoped_not_scheduled"
    assert rb["schedule"] is None
    assert rb["room_count"] == 1


def test_counts_summary():
    xref = crossref.build_cross_reference(_model())
    c = xref["counts"]
    assert c["scheduled"] == 2 and c["ok"] == 1
    assert c["scheduled_not_scoped"] == 1 and c["scoped_not_scheduled"] == 1


def test_empty_model_is_safe():
    assert crossref.build_cross_reference(WorksheetModel(project_id="p")) == {
        "tags": [], "counts": {"scheduled": 0, "ok": 0, "scheduled_not_scoped": 0,
                               "scoped_not_scheduled": 0, "other_trade": 0,
                               "removed": 0},
        "basis": {"kind": "empty", "pages": []}, "canvas_only": [],
    }


# ── what the canvas needs to seed a condition's supplied materials ────────────

def test_schedule_carries_the_extractors_finish_category():
    """The category was extracted and then dropped here, so the canvas fell back to
    keyword-guessing the flooring type off the tag — and an opaque tag has no keyword."""
    m = _model()
    m.finish_schedule[0].type = "carpet"
    cpt = next(t for t in crossref.build_cross_reference(m)["tags"] if t["tag"] == "CPT-1")
    assert cpt["schedule"]["type"] == "carpet"
    # a row with no category reads as empty, never as a guess
    lvt = next(t for t in crossref.build_cross_reference(m)["tags"] if t["tag"] == "LVT-2")
    assert lvt["schedule"]["type"] == ""


def test_every_specd_product_for_a_tag_is_returned_by_role():
    """A Division-9 spec names the finish AND its supporting materials under one tag.
    `setdefault` kept the first and dropped the rest, so the condition's supporting
    lines had nothing to seed from and stayed generic recipe names."""
    m = _model()
    m.products += [
        ProductRef(id="pr2", finish_tag="CPT-1", name="AT-200", manufacturer="Shaw", role="adhesive"),
        ProductRef(id="pr3", finish_tag="CPT-1", name="Primer T", manufacturer="Mapei", role="primer"),
    ]
    cpt = next(t for t in crossref.build_cross_reference(m)["tags"] if t["tag"] == "CPT-1")
    assert {p["role"] for p in cpt["products"]} == {"finish", "adhesive", "primer"}
    assert {p["name"] for p in cpt["products"]} == {"Shaw Contract", "AT-200", "Primer T"}


def test_finish_product_sorts_first_so_the_single_product_field_is_stable():
    """`product` (the field the UI has always read) must still mean the finish, no
    matter what order the extractor emitted the products in."""
    m = _model()
    m.products = [
        ProductRef(id="pr2", finish_tag="CPT-1", name="AT-200", role="adhesive"),
        ProductRef(id="pr1", finish_tag="CPT-1", name="Shaw Contract", manufacturer="Shaw", role="finish"),
    ]
    cpt = next(t for t in crossref.build_cross_reference(m)["tags"] if t["tag"] == "CPT-1")
    assert cpt["product"]["name"] == "Shaw Contract"
    assert cpt["products"][0]["role"] == "finish"


def test_a_roleless_product_reads_as_the_finish():
    """ProductRef.role defaults to "" — the extractor omits it constantly. Treating a
    roleless product as the finish is what the single-product field always did."""
    m = _model()
    m.products = [ProductRef(id="pr1", finish_tag="CPT-1", name="Shaw Contract")]
    cpt = next(t for t in crossref.build_cross_reference(m)["tags"] if t["tag"] == "CPT-1")
    assert cpt["products"][0]["role"] == "finish"


def test_tag_with_no_products_returns_an_empty_list_not_none():
    lvt = next(t for t in crossref.build_cross_reference(_model())["tags"] if t["tag"] == "LVT-2")
    assert lvt["product"] is None and lvt["products"] == []


# ── excluded scope items (2026-08-17: "remove" must actually remove) ─────────────


def test_an_excluded_stray_tag_leaves_the_table():
    """A tag whose ONLY source is excluded scope items (a shared spec book's stray)
    stops emitting a row — this is what makes the Scope tab's remove button real."""
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="QT", excluded=True, exclude_reason="stray")]
    xref = crossref.build_cross_reference(m)
    assert [t["tag"] for t in xref["tags"]] == []


def test_a_schedule_backed_tag_survives_exclusion_and_reads_removed():
    """The Oakwood guard: a schedule-row-backed tag NEVER disappears. It grades
    `removed` rather than `scheduled_not_scoped` (2026-08-18) — the estimator took it
    out of the bid, which is an ANSWER, not the missing-scope gap amber shouts about."""
    m = WorksheetModel(project_id="p")
    m.finish_schedule = [FinishScheduleRow(id="FS-1", tag="CPT-1", description="Carpet tile")]
    m.scope_items = [ScopeItem(id="s1", finish_tag="CPT-1", excluded=True)]
    xref = crossref.build_cross_reference(m)
    (row,) = xref["tags"]
    assert row["status"] == "removed"
    assert row["active_item_ids"] == [] and row["excluded_item_ids"] == ["s1"]


def test_a_room_placed_tag_survives_exclusion():
    m = WorksheetModel(project_id="p")
    m.rooms = [Room(id="r1", number="101", name="Lobby", finish_tags=["RB-9"])]
    m.scope_items = [ScopeItem(id="s1", finish_tag="RB-9", room_ids=["r1"], excluded=True)]
    xref = crossref.build_cross_reference(m)
    assert [t["tag"] for t in xref["tags"]] == ["RB-9"]
