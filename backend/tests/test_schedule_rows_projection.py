"""A schedule_facts answer over the model's budget keeps every cell of the rows it shows (platform e2e 2026-11-24, X2534
ME-4: the generic depth cut kept the rows and emptied their cells, and the Assistant said the unit heater schedule's
cells "came back empty")."""
import json

import agent_tools


def _sched(title, cols, n):
    rows = [{"n": i + 1, "row": f"ROW {i}", "cells": {c: f"{c} value {i} " + "x" * 40 for c in cols},
             "source": {"sheet": "ME-4", "sheet_id": "P.pdf#30", "bbox_norm": [0.1, 0.1, 0.2, 0.2], "text": f"ROW {i}"}}
            for i in range(n)]
    return {"schedule": title, "kind": "mechanical_equipment", "sheet": "ME-4", "sheet_id": "P.pdf#30", "headers": cols,
            "row_count": n, "keys": [r["row"] for r in rows], "rows": rows, "region": [0.1, 0.1, 0.5, 0.5]}


def test_an_over_budget_schedule_answer_keeps_its_cells_and_says_what_it_left_out():
    cols = ["DESIGNATION", "EUH-1", "EUH-2", "EUH-3"]
    payload = {"status": "ok", "query": "unit heater schedule on ME-4", "matched_by": "sheet:kind",
               "schedules": [_sched("UNIT HEATER SCHEDULE - ELEC.", cols, 18), _sched("FAN SCHEDULE", ["DESIGNATION", "EF-1"], 24)],
               "sources": [{"sheet_id": "P.pdf#30"}] * 30}
    text = json.dumps(payload)
    assert len(text) > 8000
    out = agent_tools.result_text(payload, 8000)
    got = json.loads(out)
    assert len(out) <= 8000
    heater = got["schedules"][0]
    assert heater["schedule"] == "UNIT HEATER SCHEDULE - ELEC." and heater["headers"] == cols
    assert heater["rows"] and all(set(r["cells"]) == set(cols) for r in heater["rows"])    # every cell, never {}
    assert heater["rows"][0]["cells"]["EUH-1"].startswith("EUH-1 value 0")
    assert len(heater["rows"]) == 18 and "rows_omitted" not in heater         # the schedule asked about keeps every row
    fan = got["schedules"][1] if len(got["schedules"]) > 1 else None
    if fan is not None:                                                         # the other schedule gives its rows up
        assert fan["rows_omitted"] == 24 - fan["rows_shown"] and fan["omitted_row_keys"][0] == f"ROW {fan['rows_shown']}"
    else:
        assert got["schedules_omitted"] == ["FAN SCHEDULE"]
    assert "NOT empty" in got["next"]


def test_a_schedule_answer_that_fits_is_unchanged():
    payload = {"status": "ok", "schedules": [_sched("FAN SCHEDULE", ["DESIGNATION", "EF-1"], 3)]}
    assert json.loads(agent_tools.result_text(payload, 16000)) == payload


def test_the_schedule_asked_about_keeps_every_row_when_many_others_come_with_it():
    """a fixture-schedule set (2026-11-30): a sheet with 46 schedules was cut to one row each, so the PLUMBING FIXTURE SCHEDULE
    reached the model as WC-1 alone and the Assistant printed a dash for the other seven fixtures."""
    cols = ["MARK", "TYPE", "MANUFACTURER", "MODEL", "TRIM MODEL", "FLOW", "DESCRIPTION"]
    lead = _sched("PLUMBING FIXTURE SCHEDULE", cols, 8)
    others = [_sched(f"SCHEDULE {k}", ["DESIGNATION", "A", "B"], 12) for k in range(45)]
    payload = {"status": "ok", "schedules": [lead, *others]}
    out = agent_tools.result_text(payload, 16000)
    got = json.loads(out)
    assert len(out) <= 16000
    first = got["schedules"][0]
    assert first["schedule"] == "PLUMBING FIXTURE SCHEDULE" and len(first["rows"]) == 8 and "rows_omitted" not in first
    assert all(set(r["cells"]) == set(cols) for r in first["rows"])
    rest = got["schedules"][1:]
    assert all(s.get("rows_omitted") for s in rest) or got.get("schedules_omitted")
    assert "never print a dash" in got["next"]


def test_a_row_the_ask_names_is_kept_when_rows_must_be_cut():
    """X2534 ME-3 (2026-11-30): the AIR HANDLING UNIT SCHEDULE's GAS HEAT EX rows were among those cut, and the
    Assistant said it could not read the cell asked about."""
    cols = ["DESIGNATION", "AHU-1"]
    rows = [{"n": i + 1, "row": f"ROW {i}", "cells": {"DESIGNATION": f"D{i} " + "y" * 300, "AHU-1": str(i)}}
            for i in range(40)]
    rows[33] = {"n": 34, "row": "ENT. AIR (DB/WB) GAS HEAT EX", "cells": {"DESIGNATION": "ENT. AIR (DB/WB) GAS HEAT EX", "AHU-1": "70"}}
    payload = {"status": "ok", "query": "what is the ahu-1 for ENT. AIR (DB/WB) GAS HEAT EX",
               "schedules": [{"schedule": "AIR HANDLING UNIT SCHEDULE", "headers": cols, "row_count": 40, "rows": rows}]}
    got = json.loads(agent_tools.result_text(payload, 8000))
    shown = got["schedules"][0]["rows"]
    assert any(r["row"] == "ENT. AIR (DB/WB) GAS HEAT EX" and r["cells"]["AHU-1"] == "70" for r in shown)
    assert got["schedules"][0]["rows_omitted"] == 40 - len(shown)
