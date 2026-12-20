"""Scope by trade (scope_tables.py): schedules filed under the trades that price them, one row per item."""
import scope_tables


def _record(tables):
    ents = {"sheet:a.pdf#1": {"label": "A-101 — Plan", "facts": {"number": "A-101"}},
            "sheet:a.pdf#2": {"label": "M-601 — Schedules", "facts": {"number": ""}}}
    for tid, (title, kind, headers, rows, sheet) in tables.items():
        rids = []
        for i, (key, cells) in enumerate(rows):
            rid = f"row:{tid}:{i}"
            rids.append(rid)
            ents[rid] = {"facts": {"key": key, "cells": cells, "sheet": sheet, "cell_bbox": {}}}
        ents[f"schedule:{tid}"] = {"facts": {"title": title, "kind": kind, "headers": headers, "row_ids": rids,
                                             "sheet": sheet}}
    return {"entities": ents, "unresolved": []}


def _by_trade(out):
    return {t["trade"]: t for t in out["trades"]}


def test_finish_schedule_columns_go_to_their_trades_by_code():
    rec = _record({"t1": ("FINISH SCHEDULE", "material", ["ROOM", "FLOOR", "BASE", "WALLS", "CEILING"], [
        ("101", {"ROOM": "101", "FLOOR": "LVT-1", "BASE": "RB-1", "WALLS": "PT-1 / GWB", "CEILING": "ACT-1"}),
        ("102", {"ROOM": "102", "FLOOR": "CPT-1", "BASE": "WOOD", "WALLS": "VWC-1", "CEILING": "GWB"}),
    ], "a.pdf#1")})
    t = _by_trade(scope_tables.build("p", {}, rec, {}))
    assert {r["key"] for r in t["flooring"]["tables"][0]["rows"]} == {"101", "102"}
    assert {r["key"] for r in t["acoustical ceiling"]["tables"][0]["rows"]} == {"101"}     # GWB is not a lay-in ceiling
    assert {r["key"] for r in t["wood base"]["tables"][0]["rows"]} == {"102"}
    assert {r["key"] for r in t["wall covering"]["tables"][0]["rows"]} == {"102"}
    assert t["flooring"]["tables"][0]["sheet_number"] == "A-101"


def test_reference_tables_and_code_tables_are_left_out():
    rec = _record({"t1": ("TABLE 4.504.3 - VOC CONTENT LIMITS", "material", ["PRODUCT", "LIMIT"],
                          [("SEALERS", {"PRODUCT": "SEALERS", "LIMIT": "100"})], "a.pdf#1")})
    assert scope_tables.build("p", {}, rec, {})["trades"] == []


def test_per_unit_mechanical_schedule_is_turned_one_row_per_unit():
    rec = _record({"t1": ("PACKAGED ROOF TOP UNIT SCHEDULE", "mechanical_equipment", ["UNIT NO.", "RTU-G", "RTU-1", "RTU-2"], [
        ("SERVICE", {"UNIT NO.": "SERVICE", "RTU-G": "GYM", "RTU-1": "OFFICE", "RTU-2": "LOBBY"}),
        ("MANUFACTURER", {"UNIT NO.": "MANUFACTURER", "RTU-G": "ACME", "RTU-1": "ACME", "RTU-2": "ACME"}),
        ("TONS", {"UNIT NO.": "TONS", "RTU-G": "10", "RTU-1": "5", "RTU-2": "7.5"}),
    ], "a.pdf#2")})
    t = _by_trade(scope_tables.build("p", {}, rec, {}))
    rows = t["mechanical"]["tables"][0]["rows"]
    assert [r["key"] for r in rows] == ["RTU-G", "RTU-1", "RTU-2"]
    assert rows[0]["cells"]["SERVICE"] == "GYM"
    assert t["mechanical"]["tables"][0]["sheet_number"] == "M-601"


def test_canvas_condition_marks_the_row_taken_off_and_repeats_list_once():
    sched = ("DOOR SCHEDULE", "door", ["MARK", "TYPE"], [("D1", {"MARK": "D1"}), ("D2", {"MARK": "D2"})])
    rec = _record({"t1": (*sched, "a.pdf#1"), "t2": (*sched, "a.pdf#2")})
    ann = {"conditions": [{"id": "c1", "finish_tag": "d-1"}]}
    doors = _by_trade(scope_tables.build("p", {}, rec, ann))["doors"]
    assert len(doors["tables"]) == 1 and doors["tables"][0]["also_on"] == ["M-601"]
    assert [r["conditions"] for r in doors["tables"][0]["rows"]] == [["c1"], []]
    assert doors["taken_off"] == 1 and doors["rows"] == 2


def test_open_question_naming_the_row_links_it():
    rec = _record({"t1": ("PLUMBING FIXTURE SCHEDULE", "plumbing_fixture", ["MARK"], [("P-1", {}), ("P-2", {})], "a.pdf#1")})
    qs = [{"id": "q1", "status": "open", "title": "P-2 lavatory: which faucet?"}]
    rows = _by_trade(scope_tables.build("p", {}, rec, {}, questions=qs))["plumbing"]["tables"][0]["rows"]
    assert [r["question_id"] for r in rows] == [None, "q1"]


def test_panel_kind_needs_a_panel_title():
    rec = _record({"t1": ("BRACE WALL-WOOD STRUCTURAL PANEL", "panel", ["TYPE"], [("A", {})], "a.pdf#1")})
    assert "electrical" not in _by_trade(scope_tables.build("p", {}, rec, {}))


def test_panel_header_row_left_in_the_body_becomes_the_headers():
    """County E6.02: the Plan Indexer read COL1..COL5 and left "C K T # | ITEM | A M P S" as the first row."""
    hdr = {"COL1": "C K T #", "COL2": "ITEM", "COL3": "A M P S", "COL4": "C K T #"}
    rec = _record({"t1": ("NEW PANEL C SCHEDULE", "panel", ["COL1", "COL2", "COL3", "COL4", "COL5"], [
        ("C K T #", hdr),
        ("1", {"COL1": "1", "COL2": "DOOR POWER", "COL3": "20 A", "COL4": "2"}),
    ], "a.pdf#1")})
    tbl = _by_trade(scope_tables.build("p", {}, rec, {}))["electrical"]["tables"][0]
    assert tbl["headers"] == ["CKT", "ITEM", "AMPS", "CKT 2"]          # COL5 had nothing under it
    assert [r["key"] for r in tbl["rows"]] == ["1"]
    assert tbl["rows"][0]["cells"]["ITEM"] == "DOOR POWER"
    assert tbl["items"] is False                                       # circuits are not counted items


def test_a_data_first_row_keeps_its_headers_and_an_empty_placeholder_drops():
    rec = _record({"t1": ("FAN COIL UNIT SCHEDULE", "mechanical_equipment", ["TAG", "MODEL", "COL11"], [
        ("FCU-1", {"TAG": "FCU-1", "MODEL": "40VM"}), ("FCU-2", {"TAG": "FCU-2", "MODEL": "40VM"}),
        ("FCU-3", {"TAG": "FCU-3", "MODEL": "40VM"}),
    ], "a.pdf#1")})
    tbl = _by_trade(scope_tables.build("p", {}, rec, {}))["mechanical"]["tables"][0]
    assert tbl["headers"] == ["TAG", "MODEL"]
    assert [r["key"] for r in tbl["rows"]] == ["FCU-1", "FCU-2", "FCU-3"]


def test_untitled_tables_filed_by_their_columns():
    """A table whose title the Plan Indexer did not read is filed by its columns: a fault-current calculation box is
    no trade's schedule, a TYPE/CATALOG/WATTS table is the luminaire schedule, a wiring-device legend is electrical."""
    tk = scope_tables.table_kind
    assert tk("equipment", "", ["UT. XFRM FAULT CALC SERVICE ENTRANCE", "CALCULATION IFLA=[RATED KVA * 1000]"], "") == "reference_table"
    assert tk("equipment", "", ["TYPE", "MANUFACTURER", "CATALOG NUMBER", "WATTS", "REMARKS"], "A A1 B") == "lighting_fixture"
    assert tk("casework", "", ["XX", "WIRING DEVICES SWITCH - TYPE"], "2 3 K") == "electrical_equipment"
    # a titled schedule, a kitchen equipment table with power columns and a panel keep their kinds
    assert tk("equipment", "KITCHEN EQUIPMENT SCHEDULE", ["TAG", "CALC LOAD"], "") == "equipment"
    assert tk("equipment", "", ["TAG", "MODEL", "CATALOG", "WATTS", "VOLTS"], "") == "equipment"
    assert tk("panel", "PANEL LP LOAD CALCULATION", ["CKT", "LOAD"], "") == "panel"


def test_untitled_table_gets_a_name():
    rec = _record({"t1": ("", "equipment", ["TYPE", "MANUFACTURER", "CATALOG NUMBER", "WATTS"], [
        ("A", {"TYPE": "A", "MANUFACTURER": "ACME", "CATALOG NUMBER": "X1", "WATTS": "30"}),
    ], "a.pdf#1")})
    tbl = _by_trade(scope_tables.build("p", {}, rec, {}))["electrical"]["tables"][0]
    assert tbl["title"] == "LUMINAIRE SCHEDULE"


def test_untitled_name_from_columns():
    n = scope_tables.untitled_name
    assert n(["UT. XFRM FAULT CALC SERVICE ENTRANCE"]) == "CALCULATION"
    assert n([{"text": "TYPE"}, {"text": "CATALOG NUMBER"}, {"text": "WATTS"}]) == "LUMINAIRE SCHEDULE"
    assert n(["XX", "WIRING DEVICES SWITCH"]) == "ELECTRICAL DEVICES"
    assert n(["TAG", "MODEL", "CFM"]) == ""


def test_a_braced_wall_panel_schedule_is_structural_not_an_electrical_panel():
    # live 2026-12-14 (a public ADU set): "BRACE WALL-WOOD STRUCTURAL PANEL (WSP)" was filed under Electrical
    from project_record.classify import _classify
    kind = _classify("BRACE WALL-WOOD STRUCTURAL PANEL (WSP)", ["MARK", "TYPE", "LENGTH"], ["BW1", "BW2"])
    assert kind == "structural"
    assert "electrical" not in scope_tables.KIND_TRADES.get(scope_tables.table_kind(kind, "BRACE WALL-WOOD STRUCTURAL PANEL (WSP)", [], ""), ())
    assert _classify("PANEL SCHEDULE LP-1", ["CKT", "LOAD"], ["1", "3"]) == "panel"


def test_a_reference_kind_braced_wall_panel_with_no_trade_is_never_electrical():
    # X6: the indexer's table kind "reference", no schedule type / trade; every backend path that files a schedule
    from project_record.classify import _classify, legend_family
    title = "BRACE WALL-WOOD STRUCTURAL PANEL (WSP)"
    for headers in ([], ["MARK", "TYPE", "LENGTH"], ["PANEL", "NAILING", "EDGE"]):
        for schedule_type in ("", "reference", "other"):
            kind = _classify(title, headers, [], "reference", "", schedule_type)
            assert kind not in ("panel", "electrical_equipment", "lighting_fixture", "conductor"), (headers, schedule_type, kind)
            corrected = scope_tables.table_kind(kind, title, headers, "")
            trades = scope_tables._row_trades(corrected, title, headers, {})
            assert "electrical" not in trades, (headers, schedule_type, trades)
    assert legend_family(title) not in ("electrical",)


def test_header_printed_again_inside_a_door_schedule_is_no_row():
    """Stress test 2026-12-15 (fictional rows shaped like the real ones): the header printed again inside a unit's door
    schedule was read as rows, and Yes put "DR-TYPE SIZExSIZE" on the estimate."""
    import schedule_assemblies
    h = ["NUMBER", "TYPE", "WIDTH", "HEIGHT", "NOTES"]
    cells = lambda *v: dict(zip(h, v))   # noqa: E731
    rec = _record({"t1": ("UNIT B DOOR SCHEDULE", "door", h, [
        ("1", cells("1", "A", "3'-0\"", "6'-8\"", "")),
        ("NUMBER", cells("NUMBER", "TYPE", "SIZE", "SIZE", "NOTES")),
        ("2", cells("2", "B", "2'-8\"", "6'-8\"", "")),
        ("NUMBER", cells("NUMBER", "TYPE", "WIDTH", "HEIGHT", "NOTES")),
        ("3", cells("3", "A", "3'-0\"", "6'-8\"", "")),
    ], "a.pdf#1")})
    out = scope_tables.build("p", {}, rec, {})
    rows = _by_trade(out)["doors"]["tables"][0]["rows"]
    assert [r["key"] for r in rows] == ["1", "2", "3"]
    schedule_assemblies.opening_groups(out["trades"])
    assert not any("TYPE" in r.get("group", {}).get("tag", "") for r in rows)


def test_header_like_rows_need_heading_words_only():
    h = ["CODE", "MATERIAL", "MANUFACTURER"]
    assert not scope_tables.header_repeat(h, "CPT", {"CODE": "CPT", "MATERIAL": "CARPET", "MANUFACTURER": "ACME"})
    assert not scope_tables.header_repeat(h, "STANDARD PLAN", {"CODE": "STANDARD PLAN"})
    assert scope_tables.header_repeat(["MARK", "DOOR TYPE", "REMARKS"], "MARK", {"MARK": "MARK", "DOOR TYPE": "TYPE"})


def test_standard_and_adaptable_blocks_of_one_door_schedule_stay_apart():
    """Stress test 2026-12-15 (fictional rows): a door schedule printed as a STANDARD PLAN block and an ADAPTABLE PLAN
    block, each B-01 .. B-04. The sub-heading rows start the blocks and are no doors; every door of every block is a row,
    so the A 2'-6" type counts its three doors."""
    import schedule_assemblies
    h = ["NUMBER", "TYPE", "WIDTH", "HEIGHT", "NOTES"]
    cells = lambda *v: dict(zip(h, v))   # noqa: E731
    ents = {"sheet:a.pdf#1": {"label": "A-404 — Unit C", "facts": {"number": "A-404"}}}
    printed = [("STANDARD PLAN", {"NUMBER": "STANDARD PLAN"}),
               ("B-01", cells("B-01", "A", "2'-6\"", "6'-8\"", "")), ("B-02", cells("B-02", "B", "3'-0\"", "6'-8\"", "")),
               ("B-03", cells("B-03", "A", "2'-6\"", "6'-8\"", "")),
               ("ADAPTABLE PLAN", {"NUMBER": "ADAPTABLE PLAN"}),
               ("B-01", cells("B-01", "A", "3'-0\"", "6'-8\"", "")), ("B-02", cells("B-02", "A", "2'-6\"", "6'-8\"", "")),
               ("B-03", cells("B-03", "A", "3'-0\"", "6'-8\"", ""))]
    rids, seen = [], {}
    for key, c in printed:      # a repeated mark gets its own row entity (row:<table>:<key>~<n>)
        seen[key] = seen.get(key, 0) + 1
        rid = f"row:t1:{key}" + (f"~{seen[key]}" if seen[key] > 1 else "")
        rids.append(rid)
        ents[rid] = {"facts": {"key": key, "cells": c, "sheet": "a.pdf#1", "cell_bbox": {}}}
    ents["schedule:t1"] = {"facts": {"title": "UNIT C DOOR SCHEDULE", "kind": "door", "headers": h, "row_ids": rids,
                                     "sheet": "a.pdf#1"}}
    out = scope_tables.build("p", {}, {"entities": ents, "unresolved": []}, {})
    rows = _by_trade(out)["doors"]["tables"][0]["rows"]
    assert [(r["key"], r.get("block")) for r in rows] == [
        ("B-01", "STANDARD PLAN"), ("B-02", "STANDARD PLAN"), ("B-03", "STANDARD PLAN"),
        ("B-01", "ADAPTABLE PLAN"), ("B-02", "ADAPTABLE PLAN"), ("B-03", "ADAPTABLE PLAN")]
    schedule_assemblies.opening_groups(out["trades"])
    tags = [r["group"]["tag"] for r in rows]
    a26 = next(t for t in tags if t.startswith("DR-A 2"))
    assert tags.count(a26) == 3


def test_a_reader_section_is_the_rows_block():
    rec = _record({"t1": ("DOOR SCHEDULE", "door", ["MARK", "TYPE"], [("D1", {"MARK": "D1", "TYPE": "A"})], "a.pdf#1")})
    rec["entities"]["row:t1:0"]["facts"]["section"] = "BUILDING B"
    rows = _by_trade(scope_tables.build("p", {}, rec, {}))["doors"]["tables"][0]["rows"]
    assert rows[0]["block"] == "BUILDING B"
    assert scope_tables.subheading("B-05", {"MARK": "B-05"}) == ""
    assert scope_tables.subheading("NOTES", {"MARK": "NOTES"}) == ""


def test_numbered_door_schedule_offers_its_doors_when_read_as_a_door_schedule():
    """Stress test 2026-12-15 (fictional rows): A-601's DOOR SCHEDULE, marks 01 .. 04, got no "Add to conditions?".
    Numbered marks and the title are no reason: read as a door schedule its four rows are offered, grouped by type and
    size. The record filed it as another kind (room_schedule, reference_table), which scope-tables leaves out; a table
    titled DOOR SCHEDULE with door columns is read as a door schedule whatever it was filed as (app parsing)."""
    import schedule_assemblies
    h = ["NUMBER", "TYPE", "WIDTH", "HEIGHT", "NOTES"]
    rows = [(m, dict(zip(h, (m, t, w, "7'-0\"", "")))) for m, t, w in
            (("01", "A", "3'-0\""), ("02", "A", "3'-0\""), ("03", "B", "3'-6\""), ("04", "C", "6'-0\""))]
    out = scope_tables.build("p", {}, _record({"t1": ("DOOR SCHEDULE", "door", h, rows, "a.pdf#1")}), {})
    table = _by_trade(out)["doors"]["tables"][0]
    assert [r["key"] for r in table["rows"]] == ["01", "02", "03", "04"] and table["items"]
    schedule_assemblies.opening_groups(out["trades"])
    assert len({r["group"]["tag"] for r in table["rows"]}) == 3
    for kind in ("room_schedule", "reference_table", ""):
        got = scope_tables.build("p", {}, _record({"t1": ("DOOR SCHEDULE", kind, h, rows, "a.pdf#1")}), {})
        filed = _by_trade(got)["doors"]["tables"][0]
        assert [r["key"] for r in filed["rows"]] == ["01", "02", "03", "04"] and filed["items"], kind
    # the title alone is not enough: a "DOOR SCHEDULE" heading over a table with no door columns keeps its kind
    notes = ["KEY", "NOTE"]
    assert scope_tables.table_kind("reference_table", "DOOR SCHEDULE NOTES", notes, "") == "reference_table"
    assert scope_tables.table_kind("room_schedule", "DOOR SCHEDULE", ["ROOM", "NAME"], "") == "room_schedule"
    assert scope_tables.table_kind("room_schedule", "ROOM FINISH SCHEDULE", h, "") == "room_schedule"


def test_a_lettered_first_row_under_placeholder_columns_is_kept():
    """Live test 2026-12-15: a shear wall holdown schedule read under COL1..COL4 with no printed header row lost row A —
    its all-letter cells ("A | SIMPSON HDU | SSTB | DBL STUD") were taken for the header. A first row keyed like the rows
    under it (A over B, C) is data."""
    heads = ["COL1", "COL2", "COL3", "COL4"]
    rows = [(k, dict(zip(heads, [k, hd, anchor, post]))) for k, hd, anchor, post in [
        ("A", "SIMPSON HDU", "SSTB", "DBL STUD"), ("B", "SIMPSON HDQ", "SSTB", "4X4 POST"),
        ("C", "SIMPSON HHDQ", "SB", "6X6 POST")]]
    rec = _record({"t1": ("SHEARWALL HOLDOWN SCHEDULE", "structural", heads, rows, "a.pdf#1")})
    tbl = _by_trade(scope_tables.build("p", {}, rec, {}))["carpentry"]["tables"][0]
    assert [r["key"] for r in tbl["rows"]] == ["A", "B", "C"]
    assert tbl["headers"] == heads
    headers, rename, drop = scope_tables.real_headers(heads, [{"key": k, "cells": c} for k, c in rows])
    assert drop is False and rename == {}


def test_a_holdown_schedule_spelled_with_one_d_is_carpentry():
    assert scope_tables.table_kind("structural", "HOLDOWN SCHEDULE", ["MARK", "MODEL"], "A B C") == "structural:carpentry"


def test_a_turned_schedule_keeps_two_attribute_rows_read_alike():
    """Live test 2026-12-15: two consecutive rows read alike ("CL" twice) were one, the second overwriting the first."""
    heads = ["ITEM", "RTU-1", "RTU-2"]
    rows = [{"key": k, "cells": {"ITEM": k, "RTU-1": a, "RTU-2": b}} for k, a, b in [
        ("MODEL", "48FC", "48FC"), ("CL", "COND LINE A", "COND LINE B"), ("CL", "3/4", "1"), ("TONS", "5", "7.5")]]
    headers, out = scope_tables.pivot(heads, rows)
    rtu1 = next(r for r in out if r["key"] == "RTU-1")
    assert rtu1["cells"] == {"MODEL": "48FC", "CL": "COND LINE A", "CL 2": "3/4", "TONS": "5"}


def test_a601_door_schedule_with_detail_columns_offers_its_doors():
    """Stress test 2026-12-15: A-601's DOOR SCHEDULE (typed door by the Plan Indexer) with DETAIL HEAD / JAMB / THRESHOLD
    columns: the record now files it door (project_record.classify), and its four doors get "Add to conditions?"."""
    from project_record.classify import classify_schedule
    import schedule_assemblies
    h = ["NO.", "TYPE", "DOOR WIDTH", "DOOR HEIGHT", "DOOR THICKNESS", "DOOR MATERIAL", "DETAIL HEAD", "DETAIL JAMB",
         "DETAIL THRESHOLD", "REMARKS"]
    rows = [(m, dict(zip(h, (m, t, w, "7'-0\"", "1 3/4\"", "WD", "1/A-610", "2/A-610", "3/A-610", "")))) for m, t, w in
            (("01", "A", "3'-0\""), ("02", "A", "3'-0\""), ("03", "B", "3'-6\""), ("04", "C", "6'-0\""))]
    kind = classify_schedule("DOOR SCHEDULE", h, [m for m, _ in rows], "reference", "", "door")
    assert kind == "door"
    out = scope_tables.build("p", {}, _record({"t1": ("DOOR SCHEDULE", kind, h, rows, "a.pdf#1")}), {})
    table = _by_trade(out)["doors"]["tables"][0]
    assert [r["key"] for r in table["rows"]] == ["01", "02", "03", "04"] and table["items"]
    schedule_assemblies.opening_groups(out["trades"])
    assert len({r["group"]["tag"] for r in table["rows"]}) == 3
