"""Panel schedules read from the plan index when the schedule's header row was indexed as its first body row."""
import electrical_circuits


def _cell(text):
    return {"text": text}


def test_a_letter_spaced_header_row_under_placeholder_columns_is_read():
    """County E6.02 (live 2026-10-25): "C K T # | ITEM | A M P S | P O L E" sat in row 1 under COL1..COL8 and
    the main breaker band "400 A MCB"; no panel was read, so "which panel feeds the call center" took 13 calls."""
    heads = ["COL1", "COL2", "COL3", "400 A MCB", "COL5", "COL6", "COL7"]
    names = ["C K T #", "ITEM", "A M P S", "P O L E", "A M P S", "ITEM", "C K T #"]
    rows = [{"cells": {h: _cell(n) for h, n in zip(heads, names)}},
            {"cells": {h: _cell(v) for h, v in zip(heads, ["1", "DOOR POWER", "20 A", "1", "20 A", "EXTERIOR LIGHTING", "2"])}},
            {"cells": {h: _cell(v) for h, v in zip(heads, ["3", "FCU-1", "20 A", "2", "20 A", "SPARE", "4"])}},
            {"cells": {h: _cell(v) for h, v in zip(heads, ["5", "--", "", "", "", "SPACE", "6"])}}]
    table = {"sheet": "set.pdf#60", "title": "NEW PANEL C SCHEDULE", "headers": heads, "rows": rows}
    (panel,) = electrical_circuits.panels_from_index([table])
    assert panel["panel"] == "C" and panel["main"] == "400 A MCB"
    c = panel["circuits"]
    assert c[1]["description"] == "DOOR POWER" and c[1]["breaker_a"] == 20
    assert c[2]["description"] == "EXTERIOR LIGHTING"
    assert c[3]["poles"] == 2 and c[5]["part_of"] == 3
    assert c[4]["spare"] is True


def test_a_schedule_with_real_headers_is_unchanged():
    table = {"sheet": "s#1", "title": "PANEL L1", "headers": ["CKT", "DESCRIPTION", "TRIP"],
             "rows": [{"cells": {"CKT": _cell("1"), "DESCRIPTION": _cell("LIGHTS"), "TRIP": _cell("20")}}]}
    (panel,) = electrical_circuits.panels_from_index([table])
    assert panel["circuits"][1]["description"] == "LIGHTS" and "main" not in panel
