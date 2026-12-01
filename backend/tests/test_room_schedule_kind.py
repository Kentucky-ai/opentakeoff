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
