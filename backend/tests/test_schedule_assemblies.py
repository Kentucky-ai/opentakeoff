"""Which company assembly prices a schedule row (schedule_assemblies.py): read off the row's words, never its tag."""
import schedule_assemblies as sa

ASM = [{"id": "a1", "name": "Water closet, floor mounted", "trade": "plumbing", "components": [{"item": "WC"}]},
       {"id": "a2", "name": "Lavatory, wall hung", "trade": "plumbing", "components": [{"item": "LAV"}]},
       {"id": "a3", "name": "Fan coil unit", "trade": "mechanical", "components": [{"item": "FCU"}]},
       {"id": "a4", "name": "Empty", "trade": "plumbing", "components": []}]


def test_row_text_reads_the_description_columns():
    assert sa.row_text(["TAG", "DESCRIPTION", "GPF"], {"TAG": "P-1", "DESCRIPTION": "WATER CLOSET FLOOR MOUNTED", "GPF": "1.28"}, "P-1") \
        == "WATER CLOSET FLOOR MOUNTED"
    assert sa.row_text(["TAG", "GPF"], {"TAG": "P-1", "GPF": "1.28"}, "P-1") == "1.28"


def test_name_match_stays_in_the_trade():
    s = sa.suggest("plumbing", "WATER CLOSET, FLOOR MOUNTED, FLUSH VALVE", ASM, maps=[])
    assert s["assembly_id"] == "a1" and s["how"] == "name"
    assert sa.suggest("plumbing", "FAN COIL UNIT", ASM, maps=[]) is None       # a mechanical assembly is not offered
    assert sa.suggest("plumbing", "FLOOR DRAIN", [ASM[3]], maps=[]) is None     # an assembly with no rows prices nothing


def test_a_saved_mapping_wins_over_the_name(tmp_path, monkeypatch):
    monkeypatch.setattr(sa.lib, "root", lambda: tmp_path)
    sa.remember("plumbing", "WALL HUNG WATER CLOSET CARRIER", "a2", "Lavatory, wall hung", by="t")
    s = sa.suggest("Plumbing", "WATER CLOSET WALL HUNG CARRIER", ASM)
    assert s["assembly_id"] == "a2" and s["how"] == "saved"
    assert sa.forget("plumbing", "WALL HUNG WATER CLOSET CARRIER") is True
    assert sa.suggest("plumbing", "WATER CLOSET WALL HUNG CARRIER", ASM)["how"] == "name"


def test_price_list_item_when_no_assembly_fits():
    items = [{"id": "i1", "name": "Floor drain 4in", "unit": "EA", "category": "material", "trade": "plumbing"},
             {"id": "i2", "name": "Floor drain install", "unit": "EA", "category": "labor", "trade": "plumbing"},
             {"id": "i3", "name": "Floor tile", "unit": "SF", "category": "material", "trade": "plumbing"}]
    s = sa.price_item("plumbing", "FLOOR DRAIN WITH TRAP PRIMER", items)
    assert s["item_id"] == "i1" and s["how"] == "price list"


def test_price_list_keyed_by_id_and_one_shared_word_is_not_a_match():
    book = {"wc": {"name": "Water closet, floor mount, flush valve", "category": "material", "unit": "ea", "trade": "plumbing"},
            "fd": {"name": "Floor drain", "category": "material", "unit": "ea", "trade": "plumbing"}}
    assert sa.price_item("plumbing", "PLUMBING FIXTURE · FLOOR DRAIN", book)["item_id"] == "fd"
    assert sa.price_item("plumbing", "WATER CLOSET FLOOR MT.-FLUSH VALVE", book)["item_id"] == "wc"
    # "FLOOR" alone must not price a rooftop unit or "VALVE" a tempering valve as a water closet
    assert sa.price_item("plumbing", "PACKAGED ROOF TOP UNIT · FIRST FLOOR ROOF", book) is None
    assert sa.price_item("plumbing", "PLUMBING FIXTURE · TEMPERING VALVE", book) is None


def test_an_equipment_row_without_a_description_reads_as_its_schedule():
    text = sa.row_text(["TAG", "SERVES", "MFR"], {"TAG": "EHC-1", "SERVES": "ERV-1", "MFR": "INDEECO"}, "EHC-1",
                       "ELECTRIC HEATING COIL SCHEDULE")
    assert text.startswith("Electric heating coil ·") and "EHC-1" not in text


def test_an_item_named_for_one_tag_prices_that_tag_only_and_only_the_same_thing():
    book = {"r1": {"name": "R1 2x4 edge-lit LED troffer", "category": "material", "unit": "ea", "trade": "electrical"},
            "wc": {"name": "Water closet, floor mount, flush valve (P-1)", "category": "material", "unit": "ea"}}
    assert sa.price_item("electrical", "R1 2X4 EDGE LIT TROFFER LED LUMINAIRE", book, "R1")["item_id"] == "r1"
    # S3 is a 4' linear, not R1's troffer, though both are "edge-lit LED"
    assert sa.price_item("electrical", "S3 4'-0\" EDGE-LIT LINEAR LED LUMINAIRE", book, "S3") is None
    # P1 the luminaire is not P-1 the water closet
    assert sa.price_item("electrical", "P1 DIRECT/INDIRECT LINEAR LED LUMINAIRE", book, "P1") is None


def test_finish_codes_are_priced_by_the_item_named_for_them():
    trades = [{"trade": "flooring", "tables": [{"items": True, "title": "FINISH SCHEDULE", "headers": ["ROOM", "FLOOR"],
               "rows": [{"key": "101", "codes": ["CPT-1", "VCT-2"]}, {"key": "102", "codes": ["CPT-1", "TBD"]}]}]}]
    book = {"a1": {"name": "CPT-1", "category": "material", "unit": "sf"}, "a2": {"name": "CPT-1", "category": "labor", "unit": "sf"}}
    sa.annotate(trades, [], book)
    assert trades[0]["tables"][0]["code_prices"] == {"CPT-1": {"item_id": "a1", "item_name": "CPT-1", "code": "CPT-1", "unit": "sf", "unit_cost": None,
                                                               "measure_kind": "area", "how": "price list", "match": "code", "why": "your price-list item CPT-1"}}


def test_a_price_saved_from_a_schedule_row_prices_the_same_row_on_the_next_job():
    # saved from the estimate under the row's words (no tag): a spec word that looks like a tag (IP65) is shared, not foreign
    name = "IP65 ARCHITECTURAL WEDGE WALL PACK LED LUMINAIRE STANDARD PER ARCHITECT"
    hit = sa.price_item("electrical", name, {"x1": {"name": name, "unit": "ea", "category": "material"}}, "WP-1")
    assert hit and hit["item_id"] == "x1"
    # a name carrying another row's tag still is that row's
    assert sa.price_item("electrical", "EDGE LIT LED LINEAR 4FT", {"r": {"name": "ELEC-TEST R1 2x4 edge-lit LED troffer", "unit": "ea"}}, "S3") is None


def test_one_match_for_several_sizes_prices_material_per_size():
    """FCU-1 … FCU-3 are three sizes of one unit: one assembly by name fits their labor, not one material price."""
    def row(k, model, mbh):
        return {"key": k, "cells": {"TAG NO.": k, "MODEL NO.": model, "TYPE": "CEILING CASSETTE", "COOLING MBH": mbh}}
    table = {"title": "FAN COIL UNIT SCHEDULE", "items": True, "headers": ["TAG NO.", "MODEL NO.", "TYPE", "COOLING MBH"],
             "rows": [row("FCU-1", "FXZQ05", "5.8"), row("FCU-2", "FXZQ07", "7.5"), row("FCU-3", "FXZQ07", "7.5")]}
    trades = [{"trade": "mechanical", "tables": [table]}]
    asm = [{"id": "a1", "name": "Fan coil unit, ceiling cassette - furnish & install", "trade": "mechanical", "measure_kind": "count", "components": [{"item": "FCU"}]}]
    sa.annotate(trades, asm, {})
    sizes = [r["assembly"].get("per_size") for r in table["rows"]]
    assert sizes == ["FXZQ05 · 5.8 MBH", "FXZQ07 · 7.5 MBH", "FXZQ07 · 7.5 MBH"]
    # one size only, or a pairing the estimator saved, stays whole
    one = {"title": "FAN COIL UNIT SCHEDULE", "items": True, "headers": table["headers"], "rows": [row("FCU-1", "FXZQ05", "5.8")]}
    sa.annotate([{"trade": "mechanical", "tables": [one]}], asm, {})
    assert "per_size" not in one["rows"][0]["assembly"]
    same = {"title": "FAN COIL UNIT SCHEDULE", "items": True, "headers": table["headers"], "rows": [row("FCU-1", "FXZQ05", "5.8"), row("FCU-2", "FXZQ05", "5.8")]}
    sa.annotate([{"trade": "mechanical", "tables": [same]}], asm, {})
    assert all("per_size" not in r["assembly"] for r in same["rows"])


def test_a_size_priced_on_an_earlier_job_counts_as_priced():
    def row(k, model, mbh):
        return {"key": k, "cells": {"TAG NO.": k, "MODEL NO.": model, "TYPE": "CEILING CASSETTE", "COOLING MBH": mbh}}
    table = {"title": "FAN COIL UNIT SCHEDULE", "items": True, "headers": ["TAG NO.", "MODEL NO.", "TYPE", "COOLING MBH"],
             "rows": [row("FCU-1", "FXZQ05", "5.8"), row("FCU-2", "FXZQ07", "7.5")]}
    asm = [{"id": "a1", "name": "Fan coil unit, ceiling cassette - furnish & install", "trade": "mechanical",
            "components": [{"item": "Fan coil unit", "role": "material"}, {"item": "Install", "role": "labor"}]}]
    # the estimator typed FCU-1's price last job: the Library holds it under the line's name (costbook keyed by id)
    book = {"i1": {"name": sa.sized_name("Fan coil unit", "FXZQ05 · 5.8 MBH"), "category": "material", "unit": "ea"}}
    sa.annotate([{"trade": "mechanical", "tables": [table]}], asm, book)
    assert table["rows"][0]["assembly"].get("per_size_priced") is True
    assert not table["rows"][1]["assembly"].get("per_size_priced")


def test_describe_names_each_row_with_its_type_and_size():
    trades = [{"trade": "doors", "tables": [{"title": "DOOR SCHEDULE", "items": True,
               "headers": ["NO.", "TYPE", "DOOR WIDTH", "DOOR HEIGHT", "REMARKS"],
               "rows": [{"key": "1", "cells": {"NO.": "1", "TYPE": "A", "DOOR WIDTH": "3' - 0\"", "DOOR HEIGHT": "6' - 8\"", "REMARKS": ""}}]}]}]
    sa.describe(trades)
    assert trades[0]["tables"][0]["rows"][0]["what"] == "Door · A · 3' - 0\" × 6' - 8\""


def test_describe_leaves_out_a_head_height():
    trades = [{"trade": "windows", "tables": [{"title": "WINDOW SCHEDULE", "items": True,
               "headers": ["NO.", "TYPE", "SIZE WIDTH", "SIZE HEIGHT", "HEAD HEIGHT"],
               "rows": [{"key": "6", "cells": {"NO.": "6", "TYPE": "A", "SIZE WIDTH": "2' - 0\"", "SIZE HEIGHT": "4' - 0\"", "HEAD HEIGHT": "6' - 8\""}}]}]}]
    sa.describe(trades)
    assert trades[0]["tables"][0]["rows"][0]["what"] == "Window · A · 2' - 0\" × 4' - 0\""


def test_describe_adds_capacity_and_gives_room_finish_codes_their_legend_words():
    trades = [{"trade": "mechanical", "tables": [{"title": "HEAT PUMP SCHEDULE", "items": True,
               "headers": ["TAG", "TYPE", "MODEL", "COOLING MBH"],
               "rows": [{"key": "HP-1", "cells": {"TAG": "HP-1", "TYPE": "AIR COOLED", "MODEL": "X1", "COOLING MBH": "36"}}]}]},
              {"trade": "paint", "tables": [
                  {"title": "FINISH LEGEND (BASIS OF DESIGN, SEE SPECIFICATIONS)", "items": True, "headers": ["KEY", "TYPE"],
                   "rows": [{"key": "PT-1", "cells": {"KEY": "PT-1", "TYPE": "EGGSHELL PAINT"}}]},
                  {"title": "FINISH SCHEDULE", "items": True, "kind": "room_finish", "headers": ["ROOM", "WALLS"],
                   "rows": [{"key": "101", "codes": ["PT-1"], "cells": {"ROOM": "101", "WALLS": "PT-1"}}]}]}]
    sa.describe(trades)
    assert trades[0]["tables"][0]["rows"][0]["what"] == "Heat pump · AIR COOLED · 36"
    assert trades[1]["tables"][0]["rows"][0]["what"] == "Finish legend · EGGSHELL PAINT"
    assert trades[1]["tables"][1]["code_what"] == {"PT-1": "Finish legend · EGGSHELL PAINT"}


def test_door_rows_of_one_type_and_size_are_one_condition_named_by_type_and_size():
    # live 2026-12-14 (a public ADU set): doors 1, 3 and 5 are type A 3'-0" x 6'-8"; each was its own "Door N" condition and
    # the price typed on door 3 left door 5 needing one. Fictional schedule in the same shape.
    door = lambda n, t, w: {"key": n, "cells": {"NO.": n, "TYPE": t, "DOOR WIDTH": w, "DOOR HEIGHT": "6' - 8\"", "REMARKS": ""}}  # noqa: E731
    trades = [{"trade": "doors", "tables": [{"kind": "door", "items": True, "title": "DOOR SCHEDULE",
                                            "rows": [door("1", "A", "3' - 0\""), door("2", "E", "2' - 8\""), door("3", "A", "3' - 0\""),
                                                     door("5", "A", "3' - 0\"")]}]},
              {"trade": "windows", "tables": [{"kind": "window", "items": True, "title": "WINDOW SCHEDULE",
                                              "rows": [{"key": "3", "cells": {"MARK": "3", "SIZE": "3040"}}]}]}]
    sa.opening_groups(trades)
    rows = trades[0]["tables"][0]["rows"]
    tags = [r["group"]["tag"] for r in rows]
    assert tags[0] == tags[2] == tags[3] != tags[1]
    assert tags[0] == "DR-A 3-0x6-8" and tags[1] == "DR-E 2-8x6-8"      # the doors takeoff's own condition names
    assert rows[0]["group"]["what"] == "Door type A, 3'-0\" x 6'-8\""
    assert trades[1]["tables"][0]["rows"][0]["group"]["tag"] == "WN 3040"   # a window groups by its size, as a door does


def test_window_rows_of_one_type_and_size_are_one_condition_like_doors():
    """Retest 2026-12-16 (fictional rows): "Add 8" on a window schedule made WN-1 … WN-8 at 1 EA each, while the doors of
    the same set grouped into 4. Windows group by type and size the way doors do; a row with neither keeps its mark."""
    h = ["MARK", "TYPE", "WIDTH", "HEIGHT"]
    row = lambda m, t, w, ht: {"key": m, "cells": dict(zip(h, [m, t, w, ht]))}   # noqa: E731
    rows = [row("1", "SLIDER", "4'-0\"", "3'-0\""), row("2", "SLIDER", "4'-0\"", "3'-0\""), row("3", "FIXED", "2'-0\"", "2'-0\""),
            row("4", "SLIDER", "4'-0\"", "3'-0\""), row("5", "SINGLE HUNG", "3'-0\"", "5'-0\""), row("6", "FIXED", "2'-0\"", "2'-0\""),
            row("7", "SLIDER", "6'-0\"", "4'-0\""), row("8", "SINGLE HUNG", "3'-0\"", "5'-0\""),
            {"key": "9", "cells": {"MARK": "9", "TYPE": "", "WIDTH": "", "HEIGHT": ""}}]
    trades = [{"trade": "windows", "tables": [{"kind": "window", "items": True, "title": "WINDOW SCHEDULE", "headers": h, "rows": rows}]}]
    sa.opening_groups(trades)
    tags = [r["group"]["tag"] for r in rows]
    assert tags[0] == tags[1] == tags[3] == "WN-SLIDER 4-0x3-0"
    assert tags[2] == tags[5] == "WN-FIXED 2-0x2-0" and tags[4] == tags[7] == "WN-SINGLE HUNG 3-0x5-0"
    assert tags[6] == "WN-SLIDER 6-0x4-0" and tags[8] == "WN-9"
    assert len(set(tags[:8])) == 4


def test_window_rows_are_named_by_mark_type_and_size_short():
    """Stress test 2026-12-15 (fictional rows): every window line on the estimate carried the same long words, the
    schedule's material, finish and glazing alike on every row and the size cut off past them."""
    h = ["MARK", "TYPE", "WIDTH", "HEIGHT", "HEAD HEIGHT", "MATERIAL", "FINISH", "GLAZING", "DESCRIPTION"]
    common = ["VINYL", "WHITE", "DUAL GLAZED LOW-E INSULATED", "VINYL WINDOW WITH NAILING FLANGE, SCREEN AND TEMPERED GLASS WHERE REQUIRED"]
    row = lambda m, t, w, ht: {"key": m, "cells": dict(zip(h, [m, t, w, ht, "6'-8\"", *common]))}   # noqa: E731
    table = {"title": "UNIT B WINDOW SCHEDULE", "kind": "window", "items": True, "headers": h,
             "rows": [row("1", "SLIDER", "4'-0\"", "3'-0\""), row("2", "SINGLE HUNG", "3'-0\"", "5'-0\""), row("3", "FIXED", "2'-0\"", "2'-0\"")]}
    trades = [{"trade": "windows", "tables": [table]}]
    sa.describe(trades)
    sa.annotate(trades, [], [])      # pricing by the words keeps the short name
    sa.opening_groups(trades)
    whats = [r["what"] for r in table["rows"]]
    assert whats == ["Window 1 · SLIDER · 4'-0\" × 3'-0\"", "Window 2 · SINGLE HUNG · 3'-0\" × 5'-0\"",
                     "Window 3 · FIXED · 2'-0\" × 2'-0\""]
    assert [r["group"]["what"] for r in table["rows"]] == ["Window · SLIDER · 4'-0\" x 3'-0\"",
                                                             "Window · SINGLE HUNG · 3'-0\" x 5'-0\"",
                                                             "Window · FIXED · 2'-0\" x 2'-0\""]
    # a window schedule with only a mark and a size cell
    sized = {"title": "WINDOW SCHEDULE", "kind": "window", "items": True, "headers": ["MARK", "SIZE", "REMARKS"],
             "rows": [{"key": "W4", "cells": {"MARK": "W4", "SIZE": "3040", "REMARKS": "EGRESS"}}]}
    sa.describe([{"trade": "windows", "tables": [sized]}])
    assert sized["rows"][0]["what"] == "Window W4 · 3040"
