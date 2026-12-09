"""Addendum items (revisions plan 1.6 / 4.1): the one item schema and the FREE regex suggestions over an addendum's own
page text. Fictional text only ("Maple Street Clinic")."""
import pytest

import addendum_items as ai

CLINIC_ADD2 = """ADDENDUM NO. 2
Project: Maple Street Clinic - Tenant Fit-Out
Date: 2026-11-16
ITEM 1 - SHEET A1.1 FLOOR PLAN: REVISED (DELTA 2). The wall between 104 and 105 moves 6'-0" east; new door 112B.
ITEM 2 - SHEET A2.1 ENLARGED PLAN - EXAM SUITE: REVISED (DELTA 2). Room 109 is split; new room 111 IT.
ITEM 3 - SHEET E1.1 LIGHTING PLAN: REVISED (DELTA 2). Add four type A fixtures in 111.
ITEM 4 - NEW SHEET A2.2 ENLARGED TOILET PLAN AND ELEVATIONS. Added. Supersedes no sheet.
"""

# the Missouri-style structure (research §3.1), re-created with fictional content
SPEC_STYLE = """CHANGES TO THE PROJECT MANUAL
Section 088000 – GLAZING
a. ADD Article 2.3(A)(7): laminated glass at the reception window.
CHANGES TO THE DRAWINGS
A-111 – Revised Keynote 6.
"""


def test_missouri_style_text_prefills_the_section_and_the_sheet():
    got = ai.suggest(SPEC_STYLE)
    assert [s["section"] for s in got["spec_sections"]] == ["08 80 00"]
    assert [s["number"] for s in got["sheets"]] == ["A-111"]
    assert got["sheets"][0]["norm"] == "A111" and got["sheets"][0]["known"] is None


def test_clinic_addendum_names_its_four_sheets_and_no_rooms_doors_or_dates():
    got = ai.suggest(CLINIC_ADD2, known_sheets=["A0.1", "A1.1", "A2.1", "A5.1", "E1.1", "S1.1"])
    assert [s["number"] for s in got["sheets"]] == ["A1.1", "A2.1", "E1.1", "A2.2"]
    assert [s["known"] for s in got["sheets"]] == [True, True, True, False]      # A2.2 is a new sheet
    assert got["spec_sections"] == []


@pytest.mark.parametrize("text", [
    "Align with grid A-3 and column B-2.", "ROOM A101 gets a new finish.", "See detail A1 and note 3.",
    "Article 2.3(A)(7) is added.", "Door type A2 changes.", "Call 502-555-0100 or send zip 40202.",
    "Job number 260411 is unchanged.", "Delivered by 2026-11-20.",
])
def test_things_that_are_not_sheets_or_sections_are_not_suggested(text):
    got = ai.suggest(text)
    assert got["sheets"] == [] and got["spec_sections"] == [], got


@pytest.mark.parametrize("raw,want", [("088000", "08 80 00"), ("08 80 00", "08 80 00"), ("08-80-00", "08 80 00"),
                                      ("08 8000", "08 80 00"), ("09 29 00.13", "09 29 00.13"), ("508000", ""), ("1234", "")])
def test_sections_normalize_to_masterformat(raw, want):
    assert ai.norm_section(raw) == want


def test_spaced_sections_need_no_keyword_bare_ones_do():
    assert [s["section"] for s in ai.spec_sections("Revise 09 29 00 and 096513 as noted.")] == ["09 29 00"]
    assert [s["section"] for s in ai.spec_sections("Revise SECTION 096513 as noted.")] == ["09 65 13"]


def test_split_items_cuts_at_item_headings_and_guesses_kinds():
    items = ai.split_items(CLINIC_ADD2 + "ITEM 5 - BID DATE. The bid date moves to 2026-12-18.\n"
                           "ITEM 6 - Q1: Is the vestibule heated? A: Yes, see M1.1.\n"
                           "ITEM 7 - Section 09 65 13 - RESILIENT BASE: revised color.\n"
                           "ITEM 8 - BID FORM: add Alternate 2.\n", page="addendum_02.pdf")
    assert [i["kind"] for i in items] == ["drawing", "drawing", "drawing", "drawing", "date_change", "qa", "spec_section", "bid_form"]
    assert items[0]["sheets"] == ["A1.1"] and items[0]["impacts_takeoff"] and items[0]["source"] == "regex"
    assert items[6]["spec_sections"] == ["09 65 13"] and items[0]["page"] == "addendum_02.pdf"
    assert all(i["priced"] is False for i in items)
    assert "ADDENDUM NO. 2" not in " ".join(i["text"] for i in items)       # the header is not an item


def test_a_record_without_headings_is_one_item():
    items = ai.split_items("Addendum 3 - the bid date moved to 12/18.")
    assert len(items) == 1 and items[0]["kind"] == "date_change" and items[0]["sheets"] == []


def test_clean_item_refuses_bad_kinds_sheets_and_sections():
    with pytest.raises(ai.ItemError):
        ai.clean_item({"kind": "drawings"})
    with pytest.raises(ai.ItemError):
        ai.clean_item({"kind": "drawing", "sheets": ["A2.1; DROP"]})
    with pytest.raises(ai.ItemError):
        ai.clean_item({"kind": "spec_section", "spec_sections": ["8800"]})
    with pytest.raises(ai.ItemError):
        ai.clean_item({"kind": "general", "text": "x" * (ai.MAX_TEXT + 1)})


def test_clean_items_normalizes_dedupes_and_makes_ids_unique():
    out = ai.clean_items([{"id": "a", "kind": "spec_section", "spec_sections": ["088000", "08 80 00"], "sheets": ["a-111", "A111"],
                           "source": "nonsense", "verb": "zap", "extra": 1},
                          {"id": "a", "kind": "general"}])
    assert out[0]["spec_sections"] == ["08 80 00"] and out[0]["sheets"] == ["A-111"]
    assert out[0]["source"] == "person" and out[0]["verb"] == "" and "extra" not in out[0]
    assert [i["id"] for i in out] == ["a", "a-2"]
    assert set(out[1]) == {"id", "kind", "sheets", "spec_sections", "text", "priced", "impacts_takeoff", "source", "verb"}


def test_grounded_drops_sheet_numbers_and_sections_the_text_does_not_print():
    item = {"id": "i1", "kind": "drawing", "sheets": ["A1.1", "A9.9"], "spec_sections": ["08 80 00", "09 29 00"], "text": "x"}
    kept, dropped = ai.grounded(item, CLINIC_ADD2 + "\nSection 088000 GLAZING")
    assert kept["sheets"] == ["A1.1"] and kept["spec_sections"] == ["08 80 00"]
    assert dropped == ["sheet A9.9: not in the addendum's text", "section 09 29 00: not in the addendum's text"]


def test_the_attachments_list_closes_the_last_item():
    items = ai.split_items(CLINIC_ADD2 + "ATTACHED DRAWINGS:\nA1.1 FLOOR PLAN (REV 2)\nAcknowledge receipt of this addendum on the bid form.\n")
    assert len(items) == 4 and "ATTACHED" not in items[-1]["text"] and items[-1]["sheets"] == ["A2.2"]
