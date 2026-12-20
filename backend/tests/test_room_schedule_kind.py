"""The Plan Indexer's fix 12 in the project record: the graph's schedule_type "room" (a room list: numbers, names, areas)
is the record's kind room_schedule. Its rows define no code or opening, the finish and door readers never take it, and
it is not an item. A discipline's own index ("INDEX - FIRE PROTECTION", typed drawing-index) is a sheet index."""
from project_record import classify


def test_a_room_list_is_a_room_schedule_never_a_finish_or_door_schedule():
    kind = classify.classify_schedule("ROOM SCHEDULE", ["ROOM NO.", "ROOM NAME", "AREA"], ["101", "102"], "room-finish",
                                      "", "room")
    assert kind == "room_schedule"
    assert classify.DEFINES.get(kind) is None                      # no room-finish, opening or code rows from it
    assert kind not in ("room_finish", "door", "material")


def test_a_discipline_index_is_a_sheet_index_not_fire_sprinkler():
    assert classify.classify_schedule("INDEX - FIRE PROTECTION", ["SHEET", "TITLE"], ["FP-101"], "reference", "",
                                      "drawing-index") == "sheet_index"


def test_the_record_lists_skip_it():
    from project_record import answers
    assert "room_schedule" in answers._NOT_ITEM_KINDS


def test_a_door_schedule_with_detail_columns_is_a_door_schedule_not_an_elevation():
    """Stress test 2026-12-15: A-601 "DOOR SCHEDULE" (the Plan Indexer typed it door) was filed non_schedule because its
    DETAIL HEAD / DETAIL JAMB / DETAIL THRESHOLD columns read like elevation titles, so its doors got no "Add to
    conditions?". An elevation title read as headers is still non_schedule (Office Building A251A)."""
    from project_record.classify import classify_schedule
    heads = ["NO.", "TYPE", "DOOR WIDTH", "DOOR HEIGHT", "DOOR THICKNESS", "DOOR MATERIAL", "DETAIL HEAD", "DETAIL JAMB",
             "DETAIL THRESHOLD", "REMARKS"]
    keys = ["01", "02", "03", "04"]
    assert classify_schedule("DOOR SCHEDULE", heads, keys, "reference", "", "door") == "door"
    assert classify_schedule("DOOR SCHEDULE", heads, keys, "reference", "", "") == "door"       # the title says so
    assert classify_schedule("", heads, keys, "reference", "", "door") == "door"                # the indexer's type says so
    win = ["MARK", "WIDTH", "HEIGHT", "DETAIL HEAD", "DETAIL SILL", "DETAIL JAMB"]
    assert classify_schedule("WINDOW SCHEDULE", win, ["W1", "W2"], "reference", "", "window") == "window"
    # elevation titles read as headers stay out, typed or not
    elev = ["1 NORTH ELEVATION", "2 SOUTH ELEVATION", "3 WALL SECTION"]
    assert classify_schedule("EQUIPMENT SCHEDULE - AOB", elev, ["A", "B"], "reference", "", "") == "non_schedule"
    assert classify_schedule("", ["DETAIL 1", "DETAIL 2", "SECTION A"], ["x"], "reference", "", "door") == "non_schedule"
