"""Live 2026-11-06 (Coffee Shop, new-user run): the floor procedure said "A601 was not used: it is a schedules and diagrams
sheet, not plans. A610 was not used: ..." A601 is a FLOOR FINISH PLAN & SCHEDULE (a finish plan beside the room finish
schedule) and A610 the interior elevations; the title block read only the project name, so the number's "6" decided.
A sheet carrying a plan view is a plans sheet even with a schedule on it; elevation views make an elevations sheet,
which the wall procedure points to elevation_wall_area. Fictional fixtures only."""
from project_record import inventory
from project_record import sheets as sheetmeta
from procedures.engine import sheet_ok
from procedures.trades.finishes import FLOORS, WALLS

FINISH_PLAN_LINES = ["FINISH PLAN CODED NOTES", "FINISH SCHEDULE", "FLOOR FINISH PLAN & SCHEDULE",
                     "FINISH PLAN - LEVEL 01", "ROOM FINISH SCHEDULE", "SEE INTERIOR ELEVATIONS",
                     "REFER TO REFLECTED CEILING PLAN FOR ALL SOFFIT AND BULKHEAD DETAILS AND HEIGHTS"]
ELEVATION_LINES = ["ELEVATION GENERAL NOTES", "NOT ALL FIXTURES MAY BE SHOWN ON ARCHITECTURAL ELEVATIONS",
                   "PLAN FOR LOCATION AND TYPE.", "REFER TO ELEVATIONS.", "INTERIOR ELEVATIONS",
                   "1 INTERIOR ELEVATION @ DINING ROOM", "INTERIOR ELEVATION @ PREP KITCHEN 1", "SCHEDULE FOR BASE"]


def _type(number, title, lines):
    page = {"lines": [[t, [[0, 0, len(t)]], -1] for t in lines]}
    views = sheetmeta.view_titles(page)
    return sheetmeta.sheet_type(sheetmeta.parse_number(number).get("sheet_type", ""), title, *views,
                                *sheetmeta.elevation_titles(page)), views


def test_a_finish_plan_with_its_schedule_is_a_plans_sheet():
    stype, views = _type("A601", "FICTIONAL CAFE 12", FINISH_PLAN_LINES)
    assert stype == "plans" and views == ["FINISH PLAN - LEVEL 01"]
    sheet = {"key": "set.pdf#20", "facts": {"number": "A601", "title": "FICTIONAL CAFE 12", "view_titles": views,
                                            "discipline": "architectural", "sheet_type": stype}}
    assert sheet_ok(FLOORS, sheet, asked=True) == (True, "")


def test_interior_elevations_are_an_elevations_sheet_the_wall_procedure_points_to_elevation_wall_area():
    stype, _ = _type("A610", "FICTIONAL CAFE 12", ELEVATION_LINES)
    assert stype == "elevations"
    page = {"lines": [[t] for t in ELEVATION_LINES]}
    assert sheetmeta.elevation_titles(page) == ["INTERIOR ELEVATIONS", "1 INTERIOR ELEVATION @ DINING ROOM",
                                                "INTERIOR ELEVATION @ PREP KITCHEN 1"]
    sheet = {"key": "set2.pdf#2", "facts": {"number": "A610", "title": "FICTIONAL CAFE 12", "view_titles": [],
                                            "discipline": "architectural", "sheet_type": stype}}
    ok, why = sheet_ok(WALLS, sheet, asked=True)
    assert not ok and why.startswith("it is an elevations sheet") and "elevation_wall_area" in why
    assert "schedules" not in why


def test_a_schedules_only_sheet_and_drawing_digits_keep_their_number_type():
    assert _type("A602", "FICTIONAL CAFE 12", ["DOOR SCHEDULE", "HARDWARE SCHEDULE", "KEY PLAN"])[0] == \
        "schedules_and_diagrams"
    assert _type("E601", "PANEL SCHEDULES", ["PANEL LP-1", "FLOOR PLAN NOTES"])[0] == "schedules_and_diagrams"
    assert _type("A501", "DETAILS", ["ENLARGED PLAN DETAIL"])[0] == "details"     # a drawing digit stands
    assert _type("A201", "EXTERIOR ELEVATIONS", [])[0] == "elevations"
    assert _type("A101", "FLOOR PLAN", [])[0] == "plans"


def test_a_title_naming_a_drawing_and_a_schedule_is_the_drawing():
    assert inventory.type_of_title("ROOM FINISH SCHEDULE & FLOOR FINISH PLAN") == "plans"
    assert inventory.type_of_title("FLOOR FINISH PLAN & SCHEDULE") == "plans"
    assert inventory.type_of_title("DOOR SCHEDULE AND INTERIOR ELEVATIONS") == "elevations"
    assert inventory.type_of_title("DOOR SCHEDULE") == "schedules_and_diagrams"
    ident = inventory.identity({"number": "A601", "title": "FICTIONAL CAFE 12", "view_titles": ["FINISH PLAN - LEVEL 01"],
                                "sheet_type": "plans"})
    assert ident["sheet_type"] == "plans"


def test_floor_plans_numbered_a2_are_plans_not_elevations():
    """Fire Station (Wold, live 2026-11-08): A2.01 MAIN LEVEL FLOOR PLAN and A2.02 FLOOR FINISH PLAN were filed as
    elevations by the number's "2"; the floors procedure took off the cover sheet instead. A plan view with no elevation
    view makes a plans sheet; an elevations sheet with a key plan or an enlarged plan beside its elevations stays one."""
    assert sheetmeta.sheet_type("elevations", "CONSTRUCTION DOCUMENT SET", "MAIN LEVEL FLOOR PLAN",
                                "MAIN LEVEL REFLECTED CEILING PLAN") == "plans"
    assert sheetmeta.sheet_type("elevations", "", "FLOOR FINISH PLAN & FLOOR PATTERN PLAN") == "plans"
    assert sheetmeta.sheet_type("elevations", "EXTERIOR ELEVATIONS", "EXTERIOR ELEVATIONS", "KEY PLAN") == "elevations"
    assert sheetmeta.sheet_type("elevations", "INTERIOR ELEVATIONS", "1 INTERIOR ELEVATION @ COFFEE",
                                "ENLARGED RESTROOM PLAN") == "elevations"
    assert sheetmeta.sheet_type("details", "PLAN DETAILS", "PLAN DETAILS") == "details"
    # a title naming both (6 W Elder P2.00 in the 2026-11-08 sweep) keeps the number's answer
    assert sheetmeta.sheet_type("elevations", "ARCHITECTURAL PLANS AND ELEVATIONS, AND PRICING INSTRUCTIONS") == "elevations"
    # the sweep's finish plans numbered I-2xx (a hospital interiors set) are plans
    assert sheetmeta.sheet_type("elevations", "FIRST FLOOR FINISH PLAN - AREA A") == "plans"
