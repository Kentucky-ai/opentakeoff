"""Schedule tags counted on the plans (schedule_counts.py): what an estimator counts by hand, and what is left out."""
import schedule_counts as sc


def _graph(sheets, tags):
    return {"graph": {"sheets": [{"key": k, "role": r, "sheet_no": n} for k, r, n in sheets],
                      "tags": [{"sheet": s, "key": k, "text": k, "bbox": [x, y, x + 0.01, y + 0.01], "in_table": t}
                               for s, k, x, y, t in tags]}}


def _record(views=None, blocks=None):
    ents = {}
    for sid, vs in (views or {}).items():
        ents[f"sheet:{sid}"] = {"facts": {"views_read": [{"title": t, "bbox": b} for t, b in vs]}}
    for i, (sid, b) in enumerate(blocks or []):
        ents[f"legend:{i}"] = {"kind": "legend", "facts": {}, "sources": [{"sheet_id": sid, "bbox_norm": b}]}
    return {"entities": ents}


SHEETS = [("m#1", "schedule", "M-001"), ("m#2", "plan", "M-101"), ("m#3", "plan", "P-101"),
          ("m#4", "schematic", "M-501"), ("m#5", "plan", "E-101"), ("m#6", "plan", "M-102")]


def test_schedule_schematic_and_other_trades_sheets_are_not_placements():
    g = _graph(SHEETS, [("m#1", "FCU-1", .1, .1, {"title": "FCU SCHEDULE"}), ("m#2", "FCU-1", .3, .3, None),
                        ("m#2", "FCU-1", .5, .5, None), ("m#4", "FCU-1", .2, .2, None), ("m#5", "FCU-1", .4, .4, None)])
    c = sc.plan_counts(g, _record(), ["FCU-1"], ("M", "H"))["FCU1"]
    assert c["n"] == 2 and [s["sheet"] for s in c["sheets"]] == ["M-101"]
    assert c["left_out"] == {"schedule tables": 1, "riser / schematic sheets": 1, "other trades' plans": 1}
    assert len(c["marks"]) == 2


def test_the_same_floor_on_two_sheets_counts_once():
    views = {"m#2": [("1/M-101 FIRST FLOOR DUCTWORK PLAN", [0, 0, 1, 1])],
             "m#6": [("1/M-102 FIRST FLOOR PIPING PLAN", [0, 0, 1, 1])]}
    g = _graph(SHEETS, [("m#2", "FCU-1", .3, .3, None), ("m#2", "FCU-1", .5, .5, None),
                        ("m#6", "FCU-1", .3, .3, None), ("m#6", "FCU-1", .5, .5, None)])
    c = sc.plan_counts(g, _record(views), ["FCU-1"], ("M",))["FCU1"]
    assert c["n"] == 2 and c["left_out"] == {"same floor on another sheet": 2}


def test_an_enlarged_plan_counts_only_when_the_overall_plans_show_none():
    views = {"m#2": [("1/M-101 FIRST FLOOR PLAN", [0, 0, .5, 1]), ("2/M-101 ENLARGED TOILET ROOM PLAN", [.5, 0, 1, 1])]}
    g = _graph(SHEETS, [("m#2", "P-1", .2, .2, None), ("m#2", "P-1", .7, .2, None), ("m#2", "P-2", .7, .4, None)])
    c = sc.plan_counts(g, _record(views), ["P-1", "P-2"], ("M",))
    assert c["P1"]["n"] == 1 and c["P1"]["left_out"] == {"enlarged plans": 1}
    assert c["P2"]["n"] == 1 and c["P2"]["sheets"][0]["enlarged"] is True


def test_a_legend_key_on_a_plan_is_not_a_placement():
    g = _graph(SHEETS, [("m#3", "P-1", .2, .2, None), ("m#3", "P-1", .81, .81, None)])
    c = sc.plan_counts(g, _record(blocks=[("m#3", [.8, .8, .95, .95])]), ["P-1"], ("P",))["P1"]
    assert c["n"] == 1 and c["left_out"] == {"legends and notes": 1}


def test_scheduled_quantity_column():
    assert sc.scheduled_qty(["TAG", "QTY"], {"TAG": "P-1", "QTY": "12"}) == 12
    assert sc.scheduled_qty(["TAG", "QTY"], {"TAG": "P-1", "QTY": "AS REQ"}) is None
    assert sc.scheduled_qty(["TAG", "MODEL"], {"TAG": "P-1"}) is None
