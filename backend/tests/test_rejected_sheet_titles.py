"""Titles the reader took that are not the sheet's own, twinned with the Plan Indexer (service fixes 10, 10c and the
entity-label change): one title printed on every sheet with no index or view title is no title (resolved.title "" with a
title_note); a title that is a table's title or column header on that sheet, whole or each " / " part, or a generic
label of a part of a sheet ("GENERAL NOTES", "KEY PLAN") is not the sheet's title and its view title wins; an unnumbered
sheet's entity label is its view title, never the rejected title. Fictional fixtures only."""
from project_record import inventory, plans


def _part(sheets, tables=()):
    """sheets: (key, number, title, view_titles); tables: (sheet key, title, headers)."""
    part = plans.Part()
    for key, number, title, views in sheets:
        part.entity("sheet", key, " — ".join(x for x in (number, title) if x) or key, sheet_ids=[key],
                    facts={"number": number, "title": title, "view_titles": list(views), "discipline": "", "levels": []})
    for i, (sheet, title, headers) in enumerate(tables):
        part.entity("schedule", f"t{i}", title, sheet_ids=[sheet],
                    facts={"title": title, "headers": list(headers), "sheet": sheet, "kind": "door"})
    pages = {key: {"page": n + 1, "lines": [], "items": []} for n, (key, *_rest) in enumerate(sheets)}
    return part, pages, {"discipline": {}, "number": {}, "titles": {}}


def _resolved(part, key):
    return part.entities[f"sheet:{key}"]["facts"]["resolved"]


def test_a_title_printed_on_every_sheet_with_no_index_or_view_title_is_no_title():
    part, pages, info = _part([("set.pdf", "A-101", "FICTIONAL CIVIC ANNEX", []),
                               ("set.pdf#2", "A-102", "FICTIONAL CIVIC ANNEX", []),
                               ("set.pdf#3", "A-103", "FICTIONAL CIVIC ANNEX", ["ENLARGED TOILET PLAN"])])
    inventory.build(part, pages, info)
    r = _resolved(part, "set.pdf")
    assert r["title"] == "" and r["title_note"] == inventory.REPEATED_TITLE_NOTE
    assert r["label"] == "A-101" and r["read"]["title"] == "FICTIONAL CIVIC ANNEX"
    assert r["confidence"] == inventory.REPEATED_TITLE_CONFIDENCE
    # a view title on the sheet is its title, said why the title block's was passed over
    r3 = _resolved(part, "set.pdf#3")
    assert r3["title"] == "ENLARGED TOILET PLAN" and r3["title_basis"] == "view title"
    assert r3["title_note"] == "the title block's 'FICTIONAL CIVIC ANNEX' is the same on all 3 sheets of this file: not a sheet title"


def test_different_titles_or_a_short_set_keep_their_titles():
    part, pages, info = _part([("set.pdf", "A-101", "FLOOR PLAN", []), ("set.pdf#2", "A-102", "ROOF PLAN", []),
                               ("set.pdf#3", "A-103", "FLOOR PLAN", [])])
    inventory.build(part, pages, info)
    assert _resolved(part, "set.pdf")["title"] == "FLOOR PLAN" and "title_note" not in _resolved(part, "set.pdf")
    part, pages, info = _part([("set.pdf", "A-101", "FLOOR PLAN", []), ("set.pdf#2", "A-102", "FLOOR PLAN", [])])
    inventory.build(part, pages, info)
    assert _resolved(part, "set.pdf#2")["title"] == "FLOOR PLAN"


def test_a_tables_title_or_header_read_as_the_title_gives_way_to_the_view_title():
    part, pages, info = _part(
        [("set.pdf", "A-601", "DOOR SCHEDULE / HARDWARE GROUPS", ["DOOR ELEVATIONS"]),
         ("set.pdf#2", "A-602", "FRAME TYPE", []),
         ("set.pdf#3", "A-101", "FLOOR PLAN / DOOR SCHEDULE", [])],
        [("set.pdf", "DOOR SCHEDULE", ["MARK", "FRAME TYPE"]), ("set.pdf", "HARDWARE GROUPS", ["SET", "ITEMS"]),
         ("set.pdf#2", "DOOR SCHEDULE", ["MARK", "FRAME TYPE"]), ("set.pdf#3", "DOOR SCHEDULE", ["MARK"])])
    inventory.build(part, pages, info)
    r = _resolved(part, "set.pdf")
    assert r["title"] == "DOOR ELEVATIONS" and r["title_basis"] == "view title"
    assert r["title_note"] == ("the title block's 'DOOR SCHEDULE / HARDWARE GROUPS' is a table's title on this sheet: "
                               "not a sheet title")
    r2 = _resolved(part, "set.pdf#2")          # a column header, whole, with no view title: untitled, said why
    assert r2["title"] == "" and r2["title_note"] == "title not read (the title block's 'FRAME TYPE' is a table's title on this sheet)"
    # only one part is a table's title: a real title (a floor plan with its door schedule beside it)
    assert _resolved(part, "set.pdf#3")["title"] == "FLOOR PLAN / DOOR SCHEDULE"


def test_an_unnumbered_sheets_label_is_its_view_title_not_the_rejected_title():
    part, pages, info = _part([("set.pdf", "", "FICTIONAL CIVIC ANNEX", ["SITE PLAN"]),
                               ("set.pdf#2", "", "FICTIONAL CIVIC ANNEX", []),
                               ("set.pdf#3", "", "FICTIONAL CIVIC ANNEX", ["WALL SECTIONS"])])
    inventory.build(part, pages, info)
    assert part.entities["sheet:set.pdf"]["label"] == "SITE PLAN"
    assert part.entities["sheet:set.pdf#3"]["label"] == "WALL SECTIONS"
    assert part.entities["sheet:set.pdf#2"]["label"] == "set.pdf#2"     # nothing to name it by: its key
    assert "FICTIONAL CIVIC ANNEX" not in part.entities["sheet:set.pdf#2"]["label"]


def test_a_generic_label_is_no_sheet_title_nor_a_view_title():
    part, pages, info = _part([("set.pdf", "A-501", "GENERAL NOTES", ["KEY PLAN", "WALL SECTIONS"]),
                               ("set.pdf#2", "A-502", "TYP. DETAILS", []),
                               ("set.pdf#3", "A-503", "STAIR DETAILS", [])])
    inventory.build(part, pages, info)
    r = _resolved(part, "set.pdf")
    assert r["title"] == "WALL SECTIONS"          # KEY PLAN is a generic label: never the view title either
    assert r["title_note"] == "the title block's 'GENERAL NOTES' labels a part of the sheet: not a sheet title"
    r2 = _resolved(part, "set.pdf#2")
    assert r2["title"] == "" and r2["title_note"] == "title not read (the title block's 'TYP. DETAILS' labels a part of the sheet)"
    assert _resolved(part, "set.pdf#3")["title"] == "STAIR DETAILS"     # a named detail sheet is a title
    for t in ("NOTES", "Legend", "GRAPHIC SCALE(S)", "KEYNOTES", "SYMBOLS LEGEND", "NORTH ARROW", "ABBREVIATIONS:"):
        assert inventory.is_generic_title(t), t
    for t in ("FLOOR PLAN", "DOOR DETAILS AND SCHEDULE", "ROOF PLAN / NOTES ON ROOFING"):
        assert not inventory.is_generic_title(t), t
