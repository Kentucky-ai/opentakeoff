"""A material schedule the free index read builds the condition (Office Building A161A, 2026-10-27): with no paid read, the
schedule's manufacturer, line, color, size and its GROUT columns are the condition's finish and supporting product,
for any trade's row (paint, base, a lighting count item), never only the legend text. Fictional values below."""
import json

import doc_conditions_api
import floor_auto
import plan_index
import store


def _graph():
    cell = lambda t: {"text": t, "bbox": [0.1, 0.1, 0.2, 0.11]}   # noqa: E731
    tile = {"kind": "equipment", "sheet": "set.pdf#10", "title": {"text": "PORCELAIN TILE AND BASE SCHEDULE"},
            "rows": [{"key": "PTF-7", "sheet": "set.pdf#10", "cells": {
                "FINISH CODE": cell("PTF-7"), "MANUFACTURER": cell("ACME TILE"), "MFG. LINE": cell("RIVERSTONE"),
                "COLOR": cell("FOG"), "TYPE": cell("PORCELAIN TILE"), "SIZE": cell('24" X 48"'), "FINISH": cell("MATTE"),
                "GROUT MANUF": cell("ACME SETTING"), "GROUT NO.": cell(""), "GROUT COLOR": cell("12 ASH"),
                "REMARKS": cell("CORRIDORS")}},
                     {"key": "PWT-7", "sheet": "set.pdf#10", "cells": {
                "FINISH CODE": cell("PWT-7"), "MANUFACTURER": cell("ACME TILE"), "TYPE": cell("PORCELAIN"),
                "SIZE": cell('3" X 12"'), "GROUT COLOR": cell("TBD"), "REMARKS": cell("RESTROOMS REFER TO ELEVATIONS")}},
                     {"key": "PTB-7", "sheet": "set.pdf#10", "cells": {
                "FINISH CODE": cell("PTB-7"), "MANUFACTURER": cell("ACME METAL"), "TYPE": cell("COVE BASE AND TRIM")}}]}
    paint = {"kind": "equipment", "sheet": "set.pdf#10", "title": {"text": "PAINT SCHEDULE"},
             "rows": [{"key": "PTL-7", "sheet": "set.pdf#10", "cells": {
                 "FINISH CODE": cell("PTL-7"), "MANUFACTURER": cell("ACME PAINT"), "COLOR": cell("AP 100 CHALK"),
                 "FINISH/SHEEN": cell("EGGSHELL"), "REMARKS": cell("TYPICAL WALLS U.N.O")}}]}
    base = {"kind": "finish", "sheet": "set.pdf#10", "title": {"text": "RUBBER BASE SCHEDULE"},
            "rows": [{"key": "RB-7", "sheet": "set.pdf#10", "cells": {
                "FINISH CODE": cell("RB-7"), "MANUFACTURER": cell("ACME RUBBER"), "TYPE": cell("VINYL"), "SIZE": cell('4"')}}]}
    lvt = {"kind": "finish", "sheet": "set.pdf#10", "title": {"text": "VINYL COMPOSITE TILE AND LUXURY VINYLO TILE SCHEDULE"},
           "rows": [{"key": "LVT-7", "sheet": "set.pdf#10", "cells": {
               "FINISH CODE": cell("LVT-7"), "MANUFACTURER": cell("ACME FLOORS"), "STYLE NAME": cell("OAKLINE"),
               "SIZE": cell('7" X 48"')}}]}
    return {"sheets": [{"key": "set.pdf#10", "sheet_no": "A161A"}], "tables": [tile, paint, base, lvt]}


def _project(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    d = tmp_path / "p1"
    (d / "index").mkdir(parents=True)
    (d / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional"}))
    monkeypatch.setattr(plan_index, "graph", lambda project_dir: _graph())
    return "p1"


def test_a_tile_row_gives_its_finish_size_and_grout(tmp_path, monkeypatch):
    pid = _project(tmp_path, monkeypatch)
    rows, lines = doc_conditions_api.indexed_schedule_row(pid, "PTF-7")
    r = rows[0]
    assert (r.manufacturer, r.product, r.color, r.size) == ("ACME TILE", "RIVERSTONE", "FOG", '24" X 48"')
    assert r.source_sheet == "A161A PORCELAIN TILE AND BASE SCHEDULE" and r.remarks == "CORRIDORS"
    assert [x.text for x in lines] == ["PTF-7 GROUT: ACME SETTING 12 ASH"]   # the grout's columns, not the tile's color
    assert doc_conditions_api.indexed_schedule_row(pid, "PWT-7")[1] == []     # TBD names no product


def test_a_paint_row_builds_a_paint_condition(tmp_path, monkeypatch):
    pid = _project(tmp_path, monkeypatch)
    r = doc_conditions_api.indexed_schedule_row(pid, "PTL-7")[0][0]
    assert (r.manufacturer, r.color, r.remarks) == ("ACME PAINT", "AP 100 CHALK", "TYPICAL WALLS U.N.O")


def test_codes_take_their_role_from_their_schedule_section():
    legend = floor_auto.finish_legend(_graph())
    roles = {v["code"]: (v["type"], v["role"]) for v in legend.values()}
    assert roles["PTF-7"] == ("porcelain", "floor")
    assert roles["PWT-7"] == ("", "wall_tile")       # porcelain wall tile is never a floor
    assert roles["PTB-7"] == ("base", "base")
    assert roles["RB-7"] == ("base", "base")         # RUBBER BASE SCHEDULE, though the row says only VINYL
    assert roles["LVT-7"] == ("lvt", "floor")        # the section's misspelling ("VINYLO") falls to the tag letters
    assert roles["PTL-7"] == ("", "paint")
