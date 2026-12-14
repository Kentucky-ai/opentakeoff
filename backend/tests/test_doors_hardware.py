"""Doors: what a door/frame/hardware estimator prices beyond the count (owner 2026-10-28: "wins would be identifying door
type, hardware, and additional needed items for install and counting which door types").

Plain data only: the words a sheet's text layer gives (x0, y0, x1, y1, text), schedule rows and tag hits, as the readers
return them. The behaviour on real sets (an office, a bank renovation, a multifamily set and the public demo set) is measured
in the PR with the door suite, never drawn here."""
import pytest
import doors_windows_takeoff as dwt
import hardware_sets as hs
import sheet_image
import wall_openings as wo
from test_wall_openings import _row


def _words(*lines, x=100.0, h=8.0, gap=12.0, top=100.0):
    """Words of level lines: each line is [(x offset, text), ...] at one height."""
    out = []
    for i, line in enumerate(lines):
        y0 = top + i * gap
        for dx, text in line:
            out.append((x + dx, y0, x + dx + 5.0 * len(text), y0 + h, text))
    return out


# ── hardware sets ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_legend_boxes_side_by_side_keep_their_own_quantities():
    """A multifamily A-6.0: three set boxes on one row, each closed by its QTY header; the quantities sit under each QTY,
    right against the next box's heading."""
    w = _words([(0, "HW"), (18, "SET"), (38, "#1"), (50, "-"), (56, "UNIT"), (80, "ENTRY"), (209, "QTY"),
                (234, "HW"), (252, "SET"), (272, "#4"), (284, "-"), (290, "DOUBLE"), (443, "QTY")],
               [(2, "HINGES"), (213, "3"), (236, "HINGES"), (447, "6")],
               [(2, "CLOSURE"), (213, "1"), (236, "DUMMY"), (266, "LEVER"), (296, "SET"), (447, "1")],
               [(2, "LEVER"), (32, "PASSAGE"), (72, "SET"), (213, "1"), (236, "WALL"), (262, "STOP"), (447, "2")])
    sets = {s["key"]: s for s in hs.read_page(w, 3024.0, 2160.0, "a.pdf#44")}
    assert [(i["item"], i["qty"]) for i in sets["1"]["items"]] == [("HINGES", 3), ("CLOSURE", 1), ("LEVER PASSAGE SET", 1)]
    assert [(i["item"], i["qty"]) for i in sets["4"]["items"]] == [("HINGES", 6), ("DUMMY LEVER SET", 1), ("WALL STOP", 2)]
    assert sets["1"]["name"] == "UNIT ENTRY"


def test_bullet_list_sets_read_their_door_tags_and_leave_unstated_quantities_unstated():
    """A bank renovation's A6.01: "SET 1" / "DOOR TAG(S): E100 &E101" / bullets; a title block word beside the list and the
    footnote under it are not items."""
    w = _words([(0, "SET"), (22, "1")],
               [(0, "DOOR"), (28, "TAG(S):"), (66, "E100"), (92, "&E101")],
               [(10, "•"), (44, "1"), (52, "-"), (60, '36"'), (80, "PULL")],
               [(10, "•"), (44, "HINGE(S)")],
               [(10, "•"), (44, "CLOSER"), (464, "Drawn"), (494, "By:")],
               [],
               [(0, "SET"), (22, "2")],
               [(0, "DOOR"), (28, "TAG(S):"), (66, "108A*")],
               [(10, "•"), (44, "ELECTRIC"), (92, "STRIKE")],
               [],
               [],
               [(0, "*"), (10, "OPERATION"), (64, "DESCRIPTION")],
               x=1910.0)
    sets = {s["key"]: s for s in hs.read_page(w, 2592.0, 1728.0, "b.pdf#5")}
    assert sets["1"]["tags"] == ["E100", "E101"] and sets["2"]["tags"] == ["108A"]
    assert [(i["item"], i["qty"]) for i in sets["1"]["items"]] == [('36" PULL', 1), ("HINGE(S)", None), ("CLOSER", None)]
    assert [i["item"] for i in sets["2"]["items"]] == ["ELECTRIC STRIKE"]


def test_set_numbers_meet_however_they_are_written():
    assert hs.norm_set("4.0") == hs.norm_set("04") == hs.norm_set("#4") == hs.norm_set("SET 4") == "4"


def test_the_bill_totals_stated_quantities_counts_unstated_ones_and_names_what_does_not_line_up():
    sets = [{"set": "1", "key": "1", "name": "UNIT ENTRY", "items": [{"item": "HINGES", "qty": 3}, {"item": "CLOSER", "qty": None}],
             "notes": [], "tags": ["E100"], "sheet": "s", "ref": "hardware set 1 (s)"},
            {"set": "9", "key": "9", "name": "SPARE", "items": [{"item": "HINGES", "qty": 3}], "notes": [], "tags": [], "sheet": "s",
             "ref": "hardware set 9 (s)"}]
    b = hs.bill(sets, {"1.0": 4, "2": 1}, {"101": "1.0", "102": "1.0", "103": "1.0", "104": "1.0", "100E": "1"})
    hinges = next(i for i in b["items"] if i["item"] == "HINGES")
    closer = next(i for i in b["items"] if i["item"] == "CLOSER")
    assert (hinges["total"], closer["total"], closer["doors_unstated"]) == (12, None, 4)
    assert b["missing"] == ["2"] and b["unused"] == ["9"]
    assert b["tag_conflicts"] == [{"mark": "E100", "listed_in": "1", "scheduled": None}]     # the schedule says 100E


def test_a_mark_the_schedule_lists_twice_is_two_doors_on_its_set(monkeypatch, tmp_path):
    """The bank renovation lists 100E twice (both vestibule leaves) on set 1 with E101: three doors, not two marks."""
    sets = [{"set": "1", "key": "1", "name": "", "items": [{"item": "HINGES", "qty": 3}], "notes": [], "tags": ["E101"],
             "sheet": "s", "ref": "hardware set 1 (s)"}]
    monkeypatch.setattr(hs, "read", lambda *a, **k: sets)
    rows = [{"mark": m, "cells": {"HARDWARE SET": "1"}} for m in ("100E", "100E", "E101")]
    out, needs = {}, []
    dwt._hardware_and_install(tmp_path, rows, [], {}, out, needs)
    assert out["hardware"]["sets"][0]["doors"] == 3 and out["hardware"]["printed"][0]["doors"] == 3
    assert next(i for i in out["hardware"]["items"] if i["item"] == "HINGES")["total"] == 9


# ── schedule rows ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_an_existing_leaf_with_a_new_hardware_set_or_frame_is_an_opening_with_work():
    """A bank renovation: every leaf EXISTING; new hardware sets on eight rows, a new hollow-metal frame on one."""
    hw = {"DOOR MATERIAL": "EXISTING", "FRAME TYPE": "EXISTING", "FRAME MATERIAL": "EXISTING", "HARDWARE SET": "3"}
    frame = {"DOOR MATERIAL": "EXISTING", "FRAME TYPE": "1", "FRAME MATERIAL": "HOLLOW METAL", "HARDWARE SET": "2"}
    kept = {"DOOR MATERIAL": "EXISTING", "FRAME TYPE": "EXISTING", "FRAME MATERIAL": "EXISTING", "HARDWARE SET": "EXISTING"}
    assert wo.existing_parts(hw) == (False, ["door", "frame"])
    assert wo.existing_parts(frame) == (False, ["door"])
    assert wo.existing_parts(kept)[0] is True
    assert wo.existing_parts({"MARK": "104", "DESCRIPTION": "EXISTING TO REMAIN", "HARDWARE SET": "2"})[0] is True


def test_an_existing_door_the_schedule_repaints_is_still_the_painters():
    p = wo.painter_items({"cells": {"DOOR MATERIAL": "EXISTING", "DOOR FINISH": "PAINT P-03", "FRAME FINISH": "PAINT P-03"},
                          "existing": True})
    assert p["leaf"] is True and p["frame"] is True


def test_a_cell_that_took_the_next_rows_value_gives_it_back():
    """An office's A501A: A217's DOOR TYPE read "FG(2) F(2)" and GLAZING "GL-2 N/A", the values of A218A below it."""
    t = {"sheet": "s", "kind": "reference", "title": {"text": "DOOR SCHEDULE"}, "rows": [
        _row(**{"MARK": "A217", "DOOR TYPE": "FG(2) F(2)", "GLAZING": "GL-2 N/A", "WIDTH": "6'-0\"", "HEIGHT": "7'-0\""}),
        _row(**{"MARK": "A218A", "DOOR TYPE": "F(2)", "GLAZING": "N/A", "WIDTH": "6'-0\"", "HEIGHT": "7'-0\""})]}
    rows, _ = wo.schedule_rows({"tables": [t]})
    assert rows[0]["cells"]["DOOR TYPE"] == "FG(2)" and rows[0]["cells"]["GLAZING"] == "GL-2"
    assert rows[1]["cells"]["DOOR TYPE"] == "F(2)"


# ── tags on the plan ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _hit(mark, symbol, x, y, room=False, labelled=False):
    return {"mark": mark, "at": [x, y], "symbol": symbol, "room": room, **({"labelled": True} if labelled else {})}


def test_door_tags_lined_up_along_a_corridor_are_not_a_schedule_column():
    """An office plan: four turned door tags at one height, 0.03-0.07 of the sheet apart (a schedule's rows are under 0.02)."""
    corridor = [_hit(m, "box", x, 0.23) for m, x in (("A216", 0.2556), ("A214", 0.2828), ("A213", 0.3115), ("A210", 0.3768))]
    column = [_hit(f"D{i}", "box", 0.34, 0.29 + 0.006 * i) for i in range(6)]
    assert dwt._column_rows(corridor) == [] and len(dwt._column_rows(column)) == 6


def test_on_a_sheet_that_labels_its_rooms_a_lettered_number_with_no_name_over_it_is_a_door_tag():
    """A multifamily A-1.1: rooms and doors share numbers (LIN A102E); the labels carry their names stacked over them, a
    closet door tagged once has none. A plain room number (the demo set's 103) never becomes a door this way."""
    labels = [_hit(f"A10{i}C", "box", 0.1 + 0.05 * i, 0.5, room=True, labelled=True) for i in range(5)]
    door = _hit("A104G", "box", 0.69, 0.31)
    plain = _hit("103", "box", 0.4, 0.7)
    tags, _ = dwt.pick_tags({"rows": labels + [door, plain], "room_symbol": "box"}, {})
    assert [t["mark"] for t in tags] == ["A104G"]
    tags, _ = dwt.pick_tags({"rows": labels[:2] + [door], "room_symbol": "box"}, {})
    assert tags == []           # two labels read are not enough to call the sheet labelled


def test_a_swing_drawn_in_light_grey_is_background_and_a_black_one_beside_grey_lines_is_a_door():
    import math
    door = {"at": [0.5, 0.5], "width_in": 36, "page_ft": (100.0, 100.0)}       # 3 ft leaf: 0.03 of the sheet
    arc = [(0.5 + 0.03 * math.cos(a / 10), 0.5 + 0.03 * math.sin(a / 10)) for a in range(16)]
    assert dwt._screened_swing(door, [(x, y, True) for x, y in arc])                         # the demo set's 32:0
    assert not dwt._screened_swing(door, [(x, y, True) for x, y in arc] + [(x, y, False) for x, y in arc[:6]])


# ── hardware sets in the specification and in per-set tables ─────────────────────────────────────────────────────────

def test_a_specification_set_reads_its_quantities_description_and_notes():
    """A multifamily book's 08 71 00: heading, a "...:" line saying what the set serves, "1 each ..." items, and lines the
    door supplier furnishes kept as notes (with their wrapped second line)."""
    w = _words([(0, "HARDWARE"), (50, "SET"), (72, "#1")],
               [(0, "Unit"), (24, "Entry"), (52, "Doors"), (82, "U1"), (96, "(20"), (116, "min.):")],
               [(0, "1"), (10, "each"), (36, "Passage"), (76, "Latch"), (104, "Kwikset"), (144, "Halifax"), (184, "154"), (204, "HFL")],
               [(0, "1"), (10, "each"), (36, "Single"), (70, "Cylinder"), (114, "Deadbolt"), (160, "Kwikset"), (200, "780-S")],
               [(0, "BALANCE"), (44, "OF"), (58, "HARDWARE"), (108, "BY"), (122, "DOOR"), (148, "SUPPLIER"), (196, "(NOTE")],
               [(0, "SPRING"), (36, "HINGES)")],
               [(0, "HARDWARE"), (50, "SET"), (72, "#2")],
               [(0, "Mech."), (30, "Door"), (56, "U7:")],
               [(0, "1"), (10, "each"), (36, "Storeroom"), (90, "Lock")],
               x=72.0)
    sets = {s["key"]: s for s in hs.read_page(w, 612.0, 792.0, "spec.pdf#4", spec=True)}
    assert [(i["item"], i["qty"]) for i in sets["1"]["items"]] == [("PASSAGE LATCH KWIKSET HALIFAX 154 HFL", 1),
                                                                   ("SINGLE CYLINDER DEADBOLT KWIKSET 780-S", 1)]
    assert sets["1"]["name"] == "UNIT ENTRY DOORS U1 (20 MIN.)"
    assert sets["1"]["notes"] == ["BALANCE OF HARDWARE BY DOOR SUPPLIER (NOTE SPRING HINGES)"]
    assert [(i["item"], i["qty"]) for i in sets["2"]["items"]] == [("STOREROOM LOCK", 1)]


def test_a_specification_set_that_names_its_doors_carries_them_and_decimal_quantities():
    """A theater renovation's addendum: "SET #1.0 – BEVERAGE / WORKROOM DOORS: / 101D, 101E", quantities written 3.0."""
    w = _words([(0, "SET"), (22, "#1.0"), (46, "–"), (56, "BEVERAGE")],
               [(0, "WORKROOM"), (56, "DOORS:")],
               [(0, "101D,"), (32, "101E")],
               [(-20, "3.0"), (0, "HINGE"), (36, "FBB179"), (76, "NRP")],
               [(-20, "1.0"), (0, "OVERHEAD"), (52, "STOP")],
               [(0, "SET"), (22, "#2.0"), (46, "–STORAGE"), (100, "DOOR:")],
               [(0, "106")],
               [(-20, "3.0"), (0, "HINGE"), (36, "FBB179")],
               [(0, "END"), (24, "OF"), (40, "SECTION")],
               x=92.0)
    sets = {s["key"]: s for s in hs.read_page(w, 612.0, 792.0, "add1.pdf#11", spec=True)}
    assert sets["1"]["tags"] == ["101D", "101E"] and sets["2"]["tags"] == ["106"]
    assert [(i["item"], i["qty"]) for i in sets["1"]["items"]] == [("HINGE FBB179 NRP", 3), ("OVERHEAD STOP", 1)]


def test_per_set_tables_anchor_each_row_on_its_quantity():
    """A retail A2.4: "100-STOREFRONT ENTRY" over ITEM | QUANTITY | FINISH | MANUFACTURER | MODEL #, an item wrapped over two
    lines, pair quantities ("1-1/2 PR."), a row that states none ("-"), and a heading shared by two doors."""
    w = _words([(0, "100-STOREFRONT"), (80, "ENTRY")],
               [(0, "ITEM"), (60, "QUANTITY"), (110, "FINISH"), (150, "MANUFACTURER"), (230, "MODEL"), (262, "#")],
               [(0, "CLOSER/")],
               [(64, "2"), (110, "-"), (230, "TOP")],
               [(0, "PIVOTS")],
               [(0, "BUTTS"), (64, "1-1/2"), (90, "PR."), (110, "US26D")],
               [(0, "PANIC"), (30, "DEVICE"), (66, "-"), (150, "LOCKNET")],
               [],
               [(0, "108-MEN'S"), (50, "TOILET"), (84, "/"), (92, "109-WOMEN'S"), (156, "TOILET")],
               [(0, "ITEM"), (60, "QUANTITY"), (110, "FINISH"), (150, "MANUFACTURER")],
               [(0, "LOCKSET"), (64, "1"), (110, "626")],
               x=1300.0, gap=10.0)
    sets = {s["key"]: s for s in hs.read_page(w, 3024.0, 2160.0, "a24.pdf")}
    assert [(i["item"], i["qty"]) for i in sets["100"]["items"]] == [("CLOSER/ PIVOTS", 2), ("BUTTS", 1.5), ("PANIC DEVICE", None)]
    assert sets["108"]["items"] == sets["109"]["items"] == [{"item": "LOCKSET", "qty": 1}]


def test_a_set_number_printed_twice_is_kept_and_flagged_not_dropped():
    one = {"set": "CH7", "key": "CH7", "name": "OFFICE", "items": [{"item": "ENTRY LOCK", "qty": 1}], "notes": [], "tags": [],
           "sheet": "s", "ref": "r"}
    two = {**one, "key": "CH7#2", "name": "POOL EQUIPMENT", "items": [{"item": "HINGES", "qty": 8}], "duplicate_of": "CH7"}
    b = hs.bill([one, two], {}, {})
    assert b["duplicate_set_numbers"] == ["CH7"] and [p["name"] for p in b["printed"]] == ["OFFICE", "POOL EQUIPMENT"]
    assert b["unused"] == ["CH7"]


# ── schedules the index reads twice, mislabels or misses ────────────────────────────────────────────────────────────

def _door_table(sheet, title, *rows):
    return {"sheet": sheet, "kind": "reference", "title": {"text": title}, "rows": [_row(**r) for r in rows]}


def test_a_schedule_printed_again_on_another_sheet_is_read_once():
    """A multifamily set prints its unit door schedule on every unit plan: nine copies of 13 types were read as 117 doors."""
    rows = [{"TYPE": f"U{i}", "DOOR TYPE": "D1", "WIDTH": "3'-0\"", "HEIGHT": "6'-8\""} for i in (1, 2)]
    g = {"tables": [_door_table("a110.pdf", "DOOR SCHEDULE - UNITS", *rows), _door_table("a111.pdf", "DOOR SCHEDULE - UNITS", *rows),
                    _door_table("a600.pdf", "DOOR SCHEDULE - UNITS", *rows)]}
    out, _ = wo.schedule_rows(g)
    assert [r["mark"] for r in out] == ["U1", "U2"] and not any(r.get("duplicate_mark") for r in out)


def test_a_door_and_frame_legend_is_no_schedule_and_a_panel_type_column_types_the_door():
    g = {"tables": [_door_table("s.pdf", "DOOR AND FRAME LEGEND", {"MARK": "VINYL", "A": "x", "B": "y"}),
                    _door_table("s.pdf", "DOOR SCHEDULE - CLUBHOUSE",
                                {"MARK": "100A", "PANELS PANEL 1 TYPE": "D3", "PANELS PANEL 1 WIDTH": "3'-0\"", "PANELS PANEL HEIGHT": "7'-0\""})]}
    rows, _ = wo.schedule_rows(g)
    assert [r["mark"] for r in rows] == ["100A"]
    assert dwt.group_doors(rows)["groups"][0]["type"] == "D3"


def test_a_door_schedule_the_index_missed_is_read_from_its_words():
    """A retail A2.4: MARK | LOCATION | TYPE | SIZE | DOOR | FINISH | HARDWARE | REMARKS, a row's size written a little
    above its mark, and a "REMARKS:" notes list beside the table that is not part of it."""
    import hardware_sets
    w = _words([(0, "MARK"), (40, "LOCATION"), (148, "TYPE"), (222, "SIZE"), (299, "DOOR"), (406, "FINISH"), (449, "HARDWARE"),
                (509, "REMARKS"), (615, "REMARKS:")],
               [],
               [(6, "100"), (40, "ENTRY"), (157, "A"), (298, "GLASS"), (468, "100"), (509, "1,3,5"), (636, "ALL")],
               [(6, "102"), (40, "STAGING"), (157, "D"), (202, "3'-0\""), (224, "x"), (232, "7'-0\""), (298, "WOOD"),
                (468, "102"), (509, "1,2,8")],
               x=996.0, h=10.0, gap=16.0, top=1297.0)
    w += [(996 + dx, 1325.0, 996 + dx + 5.0 * len(t), 1333.0, t) for dx, t in ((187, "(2)"), (202, "3'-0\""), (224, "x"), (232, "7'-0\""))]
    tables = dwt._word_tables(hardware_sets._lines(w, 3024.0, 2160.0), 3024.0, 2160.0, "a24.pdf")
    rows, _ = wo.schedule_rows({"tables": tables})
    assert [(r["mark"], r["w_ft"], r["cells"]["TYPE"], r["cells"]["HARDWARE"]) for r in rows] == [
        ("100", 3.0, "A", "100"), ("102", 3.0, "D", "102")]
    assert "ALL" not in rows[0]["cells"].get("REMARKS", "")


def test_a_cased_opening_in_a_type_schedule_is_typed_by_its_door_type_not_its_mark():
    row = {"mark": "U12", "cells": {"TYPE": "U12", "DOOR TYPE": "", "WIDTH": "3'-0\""}, "w_ft": 3.0, "h_ft": None, "size_text": "3'-0\""}
    assert dwt.door_group_key(row)[0] == "-"
    row = {**row, "mark": "U1", "cells": {"TYPE": "U1", "DOOR TYPE": "D1"}}
    assert dwt.door_group_key(row)[0] == "D1"


def test_hardware_boxes_numbered_without_a_set_word_read_by_column():
    """A hotel's A8.01: boxes "#1 GUEST ENTRY" / "3 HINGES" in columns side by side, a "**HDWR FINISH" note, a heading
    wrapped over two lines, an item with no quantity, and a neighbour's last word reaching into the column."""
    def box(x, y, lines):
        out = []
        for i, line in enumerate(lines):
            for dx, t in line:
                out.append((x + dx, y + 11.0 * i, x + dx + 5.0 * len(t), y + 11.0 * i + 10.0, t))
        return out
    w = box(500, 150, [[(0, "#1"), (20, "GUEST"), (52, "ENTRY")], [(0, "3"), (10, "HINGES")], [(0, "1"), (10, "ELECTRONIC"), (66, "LOCK")]])
    w += box(500, 200, [[(0, "#2"), (20, "PBX,"), (46, "OFFICES,")], [(0, "FOOD"), (26, "PREP")], [(0, "3"), (10, "HINGES")],
                        [(150, "BY"), (170, "MFR")]])
    w += box(690, 150, [[(0, "#13"), (24, "POOL")], [(0, "**HDWR"), (40, "FINISH"), (76, "BLACK")], [(0, "1"), (10, "PUSH/PULL")]])
    w += box(690, 211, [[(0, "#14"), (24, "CHUTE")], [(1, "3"), (10, "HINGES")], [(0, "MAGNETIC"), (46, "HOLD"), (72, "OPEN")]])
    w += box(880, 150, [[(0, "#24"), (24, "LINEN")], [(0, "3"), (10, "HINGES")]])
    w += box(880, 200, [[(0, "#25"), (24, "CLOSETS")], [(0, "1"), (10, "WALL"), (36, "STOP")]])
    sets = {s["key"]: s for s in hs.read_page(w, 3024.0, 2160.0, "a801.pdf")}
    assert [(i["item"], i["qty"]) for i in sets["1"]["items"]] == [("HINGES", 3), ("ELECTRONIC LOCK", 1)]
    assert sets["2"]["name"] == "PBX, OFFICES, FOOD PREP" and sets["2"]["notes"] == ["BY MFR"]
    assert sets["13"]["notes"] == ["HDWR FINISH BLACK"] and sets["13"]["items"] == [{"item": "PUSH/PULL", "qty": 1}]
    assert [(i["item"], i["qty"]) for i in sets["14"]["items"]] == [("HINGES", 3), ("MAGNETIC HOLD OPEN", None)]


def test_a_single_letter_with_no_outline_is_text_not_a_door_tag():
    """A multifamily unit plan: the type marks E-X "found" as the R of a spaced-out title, the W of "W/ MICRO", the X of
    24"X36". Lettered marks count only inside a drawn tag."""
    rows = [_hit("R", "none", 0.2, 0.2), _hit("W", "none", 0.3, 0.3), _hit("A", "circle", 0.4, 0.4), _hit("B", "circle", 0.5, 0.5),
            _hit("U2", "none", 0.6, 0.6)]
    tags, symbol = dwt.pick_tags({"rows": rows, "room_symbol": "box"}, {})
    assert symbol == "circle" and sorted(t["mark"] for t in tags) == ["A", "B", "U2"]


# ── rows the index dropped ───────────────────────────────────────────────────────────────────────────────────────────

def test_a_door_row_the_index_dropped_is_read_back_from_the_tables_words(tmp_path):
    """A multifamily set's DOOR SCHEDULE - SERVICE: the index kept "FRR" and dropped "7575" two lines above it (it keys a
    reference table's rows by at most three digits). The row is read back from the words inside the table, under the
    table's own columns, and a three-letter mark is a door in a table of door numbers."""
    import pdf_fixtures as fitz
    W, H = 1000.0, 800.0
    cols = {"MARK": 100, "ROOM NAME": 160, "PANEL 1 TYPE": 300, "WIDTH": 360, "FRAME FINISH": 430, "HARDWARE": 520}
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    p.insert_text((100, 90), "DOOR SCHEDULE - SERVICE", fontsize=10)
    for h, x in cols.items():
        p.insert_text((x, 110), h, fontsize=7)
    rows = {"7575": ("SPRINKLER ROOM", "D1", "3'-0\"", "HM", "1"), "FRR": ("Fire Riser Room", "D1", "3'-0\"", "HM", "1")}
    for i, (mark, cells) in enumerate(rows.items()):
        for x, text in zip(cols.values(), (mark, *cells)):
            p.insert_text((x, 130 + 14 * i), text, fontsize=7)
    (tmp_path / "source").mkdir()
    doc.save(tmp_path / "source" / "s.pdf")

    def box(x, y, w=40):
        return [x / W, (y - 7) / H, (x + w) / W, (y + 2) / H]
    heads = {h: {"text": h, "bbox": box(x, 110)} for h, x in cols.items()}
    frr = {"key": "FRR", "sheet": "s.pdf", "cells": {h: {"text": t, "bbox": box(x, 144)}
                                                       for (h, x), t in zip(cols.items(), ("FRR", *rows["FRR"]))}}
    table = {"kind": "reference", "sheet": "s.pdf", "title": {"text": "DOOR SCHEDULE - SERVICE"}, "headers": list(cols),
             "header_cells": heads, "rows": [frr], "region": [100 / W, 80 / H, 600 / W, 146 / H], "schedule_type": "door"}
    got, _ = wo.schedule_rows(dwt._recover_rows(tmp_path, {"tables": [table]}), "door")
    by = {r["mark"]: r["cells"] for r in got}
    assert set(by) == {"7575", "FRR"}
    assert (by["7575"]["PANEL 1 TYPE"], by["7575"]["ROOM NAME"], by["7575"]["HARDWARE"]) == ("D1", "SPRINKLER ROOM", "1")
    assert dwt.ROW_MARK.match("FRR") and not dwt.DOOR_MARK.match("FRR")       # lettered: kept in a table of door numbers


# ── trades ───────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_one_tag_splits_into_the_trades_that_price_it():
    """The bank renovation's 108A: an existing leaf, a new frame, paint, and set 2 (electric strike, access by others)."""
    import door_trades as dt
    row = {"mark": "108A", "frame": "1", "kept": ["door"], "finishes": {"door": "PAINT P-03", "frame": "BLACK"},
           "remarks": [], "set": "2", "set_key": "2"}
    items = [{"item": "HINGES", "qty": None}, {"item": "ELECTRIC STRIKE", "qty": None},
             {"item": "CONTROLLED ACCESS - BY SECURITY CONTRACT", "qty": None}, {"item": "CLOSER", "qty": None}]
    by = {}
    for ln in dt.opening_lines(row, items):
        by.setdefault(ln["trade"], []).append(ln["item"])
    assert by[dt.FRAMES] == ["frame (1)"]                                  # the leaf stays: no leaf line
    assert by[dt.PAINT] == ["paint door (PAINT P-03)"]                      # "BLACK" names no paint: not the painter's
    assert by[dt.HARDWARE] == ["HINGES", "ELECTRIC STRIKE", "CLOSER"]
    assert by[dt.OTHERS] == ["CONTROLLED ACCESS - BY SECURITY CONTRACT"]
    assert by[dt.ELECTRICAL] == ["power and wiring to electric strike"]


def test_the_trade_totals_count_openings_by_row_and_keep_unstated_quantities_unstated():
    import door_trades as dt
    rows = [{"mark": m, "leaf": "WD", "frame": "HM", "rating": r, "glazing": g, "remarks": rem, "set": "1", "set_key": "1"}
            for m, r, g, rem in (("100E", None, None, []), ("100E", None, None, []),
                                 ("101", "20 MIN", "GL-1", ["ADA THRESHOLD", "UNDERCUT DOOR SLAB 1\"", "8"]))]
    out = dt.split(rows, {"1": {"items": [{"item": "HINGES", "qty": 3}, {"item": "CARD READER", "qty": None}]}})
    t = {x["trade"]: x for x in out["trades"]}
    frames = {ln["item"]: ln for ln in t[dt.FRAMES]["lines"]}
    assert t[dt.FRAMES]["openings"] == 3 and frames["door leaf (WD)"]["qty"] == 3
    assert frames["fire label, door and frame (20 MIN)"]["qty"] == 1 and "UNDERCUT DOOR SLAB 1\"" in frames
    hw = {ln["item"]: ln for ln in t[dt.HARDWARE]["lines"]}
    assert hw["HINGES"]["qty"] == 9 and "ADA THRESHOLD" in hw and "8" not in hw          # a bare note number is no item
    assert t[dt.ACCESS]["lines"] == [{"item": "CARD READER", "qty": None, "unstated": 3, "openings": 3}]
    assert out["example"]["mark"] == "101" and out["per_opening"]["lines_max"] == 8 and out["per_opening"]["trades_max"] == 4
    twice = dt.opening_lines({"mark": "A101A", "remarks": ["ADA THRESHOLD"], "set": "1"}, [{"item": "ADA THRESHOLD", "qty": 1}])
    assert [ln["item"] for ln in twice].count("ADA THRESHOLD") == 1        # printed in the set and in the remarks: once


def test_finish_legend_grid_with_hash_numbers_is_not_hardware():
    """Live 2026-12-03: a finish legend's grout colour boxes ("GROUT #60 COLOUR" over a supplier rep's phone number) read
    as hardware set 60 holding item 456-3997 x 931. A "#n" grid box that names no hardware is not a set, and a phone number
    is never a quantity."""
    def box(x, y, lines):
        return _words(*lines, x=x, top=y)
    w = box(100, 100, [[(0, "#60"), (24, "CHARCOAL")], [(0, "REP"), (24, "NAME")], [(0, "555-456-3997")]])
    w += box(300, 100, [[(0, "#61"), (24, "SAND")], [(0, "CLASS"), (40, "A")]])
    w += box(500, 100, [[(0, "#62"), (24, "WHITE")], [(0, "555-111-2222")]])
    w += box(100, 160, [[(0, "#63"), (24, "GREY")], [(0, "ASTM"), (40, "E84")]])
    w += box(300, 160, [[(0, "#64"), (24, "BONE")], [(0, "ASTM"), (40, "E84")]])
    w += box(500, 160, [[(0, "#65"), (24, "BLACK")], [(0, "ASTM"), (40, "E84")]])
    assert hs.read_page(w, 2592.0, 1728.0, "f.pdf#8") == []
    assert hs._QTY_HEAD.match("555-456-3997") is None
    assert hs._QTY_HEAD.match("3 HINGES").group(1) == "3"
