"""Sheet titles that are title-block text, not the sheet's (live test 2026-12-14 on a public multifamily set, re-made
here as a fictional set): a field label ("View Name"), a callout ("SEE A-402"), a legend's title ("UNIT C DOOR
LEGEND"), a title printed on many sheets ("PROTOTYPES" on every structural sheet) and the project name read on a few
sheets that every sheet prints ("FICTIONAL FLATS" on two code sheets) are passed over; the cover sheet's drawing index
names those sheets instead, and real titles, repeated on two or three sheets at most, stay."""
from project_record import inventory, plans


def _line(text):
    return [text, []]


def _build(sheets, extra_lines=None, index=None):
    """sheets: (key, number, title); every page prints the project name in its title block."""
    part = plans.Part()
    for key, number, title in sheets:
        part.entity("sheet", key, f"{number} — {title}", sheet_ids=[key],
                    facts={"number": number, "title": title, "view_titles": [], "discipline": "", "levels": []})
    pages = {key: {"page": n + 1, "lines": [_line("FICTIONAL FLATS"), _line("123 EXAMPLE AVE")] + [_line(t) for t in (extra_lines or {}).get(key, [])],
                   "items": []} for n, (key, *_r) in enumerate(sheets)}
    return part, pages


def _r(part, key):
    return part.entities[f"sheet:{key}"]["facts"]["resolved"]


SET = [("s.pdf", "G-001", "COVER SHEET"), ("s.pdf#2", "G-102", "View Name"), ("s.pdf#3", "G-201", "FICTIONAL FLATS"),
       ("s.pdf#4", "G-202", "FICTIONAL FLATS"), ("s.pdf#5", "AE-101", "SEE A-402"), ("s.pdf#6", "A-101", "UNIT A FLOOR PLAN"),
       ("s.pdf#7", "A-102", "UNIT B FLOOR PLAN"), ("s.pdf#8", "A-403", "UNIT C DOOR LEGEND"),
       ("s.pdf#9", "A-501", "WALL SECTIONS"), ("s.pdf#10", "A-502", "WALL SECTIONS"),
       *[(f"s.pdf#{11 + i}", f"S-{101 + i}", "PROTOTYPES") for i in range(5)]]


def test_labels_callouts_legends_and_repeated_text_are_no_sheet_titles():
    part, pages = _build(SET)
    inventory.build(part, pages, {"discipline": {}, "number": {}, "titles": {}})
    for key in ("s.pdf#2", "s.pdf#3", "s.pdf#4", "s.pdf#5", "s.pdf#8", "s.pdf#11", "s.pdf#15"):
        r = _r(part, key)
        assert r["title"] == "", (key, r["title"])
        assert r.get("title_note") and r["confidence"] <= inventory.REPEATED_TITLE_CONFIDENCE, key
    # real titles stay, a title on two sheets included
    assert _r(part, "s.pdf")["title"] == "COVER SHEET"
    assert _r(part, "s.pdf#6")["title"] == "UNIT A FLOOR PLAN"
    assert _r(part, "s.pdf#9")["title"] == "WALL SECTIONS" and _r(part, "s.pdf#10")["title"] == "WALL SECTIONS"


def test_the_label_rules():
    for t in ("View Name", "SHEET TITLE", "Drawing Title:", "Project Name", "SEE A-402", "See sheet S-201 for details",
              "REFER TO DETAIL 4/A-501", "UNIT C DOOR LEGEND", "Symbols Legend", "DRAWN BY"):
        assert inventory.is_generic_title(t), t
    for t in ("FLOOR PLAN", "UNIT A FLOOR PLAN", "ABBREVIATIONS & SYMBOLS", "SITE PLAN", "PLAY AREA PLAN",
              "DOOR SCHEDULE", "VIEW TERRACE ELEVATIONS", "LEGEND HALL FINISH PLAN"):
        assert not inventory.is_generic_title(t), t
