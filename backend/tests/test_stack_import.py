"""Stack 'Item Cost By Type' import: quantities autopopulate, pricing NEVER imported.

Locks feedback_stack_pricing_never_use — Stack's unit/extended costs are wrong and
must never reach the corpus or an estimate; only takeoff quantities are usable.
"""
import json

import main


_CSV = (
    "Item Name,Takeoff Name,Plan Name,Folder Level 2,Folder Level 3,Cost Type,"
    "Takeoff Quantity,Purchase Unit,Measured Quantity,Takeoff Unit,Unit Cost,Extended Cost\n"
    "Carpet Tile,CPT-1 field,A130 - FLOOR FINISH PLAN,Flooring,Carpet,Material,"
    "1250,SF,1200,SF,3.75,4687.50\n"
    "LVT,LVT-1 field,A131 - FLOOR FINISH PLAN,Flooring,Resilient,Material,"
    "820.5,SF,800,SF,2.10,1681.05\n"
)


def test_parse_stack_csv_captures_qty_drops_pricing():
    out = main._parse_stack_csv(_CSV.encode())
    assert out["item_count"] == 2 and out["page_count"] == 2
    # quantities flow through
    rows = [it for pg in out["pages"] for it in pg["items"]]
    cpt = next(r for r in rows if r["takeoff"] == "CPT-1 field")
    assert cpt["qty"] == "1250" and cpt["unit"] == "SF" and cpt["meas_qty"] == "1200"
    assert cpt["assembly"] == "Flooring / Carpet"
    # NO pricing anywhere in the parsed structure (Stack costs are wrong by policy)
    blob = json.dumps(out).lower()
    assert "3.75" not in blob and "4687" not in blob and "2.10" not in blob and "1681" not in blob
    for r in rows:
        assert "unit_cost" not in r and "cost" not in {k for k in r if k != "cost_type"}


def test_sheet_code_extraction():
    assert main._sheet_code("A130 - FLOOR FINISH PLAN") == "A130"
    assert main._sheet_code("A130") == "A130"


def test_match_plans_handles_dotted_sheet_codes():
    """AF1.0 / A4.1 style sheet numbers must match a marked-up file named after them.
    File names are normalized to alphanumerics, so the code has to be compared the same way."""
    pages = [{"plan": "AF1.0 - NEW WORK FLOOR PATTERN PLAN"}, {"plan": "A4.1 - ELEVATIONS"},
             {"plan": "A130 - FLOOR FINISH PLAN"}, {"plan": "A9.9 - NOTHING UPLOADED"}]
    files = [{"name": "Takeoffs - Sample Office - AF1.0.pdf"}, {"name": "A4.1 elevations marked.pdf"},
             {"name": "A130-marked.pdf"}]
    main._match_plans(pages, files)
    assert [p["plan_file"] for p in pages] == [
        "Takeoffs - Sample Office - AF1.0.pdf", "A4.1 elevations marked.pdf", "A130-marked.pdf", None]
