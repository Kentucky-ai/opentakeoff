"""The answer vs the schedule cells its own turn cited (reply_checks.py; audit 2026-10-22)."""
import reply_checks as rc
from reply_checks import citation_mismatches, mismatch_caveat, mismatch_note


def cite(row, column, text):
    return {"row_key": row, "column": column, "text": text}


ROOMS = [{"tool": "query_table", "link": {"kind": "citations", "citations": [
    cite("100", "ROOM NUMBER", "100"), cite("100", "ROOM NAME", "SECURE VESTIBULE"), cite("100", "FLOOR", "RF-1"),
    cite("100", "BASE", "WB-1"), cite("100", "CEILING FINISH", ""),
    cite("103", "ROOM NAME", "RR 2"), cite("103", "FLOOR", "RT-1"),
    cite("106", "ROOM NAME", "MAIN OPERATIONS"), cite("106", "FLOOR", "CPTT-1")]}}]
DOORS = [{"tool": "query_table", "link": {"citations": [
    cite("100A", "DOOR IDENTITY TYPE", "FG 2"), cite("100A", "DOOR IDENTITY MATL", "HM"), cite("100A", "GLASS TYPE", "GL-4, T"),
    cite("100A", "FRAME IDENTITY MATL", "HM"), cite("100A", "HARDWARE SET NO.", "1"), cite("100A", "FIRE RATIN G", "0")]}}]


def test_a_code_that_contradicts_its_citation_is_found():
    reply = ("| Room | Name | Floor | Base |\n|---|---|---|---|\n| 100 | Secure Vestibule | CPTT-1 | WB-1 |\n"
             "| 106 | Main Operations | CPTT-1 | WB-1 |")
    found = citation_mismatches(reply, ROOMS)
    assert found == [{"row": "100", "column": "FLOOR", "said": "CPTT-1", "cited": "RF-1"}]
    assert "RF-1" in mismatch_note(found) and "100" in mismatch_caveat(found)


def test_a_blank_or_not_returned_for_a_cited_cell_is_found():
    reply = "| Room | Name | Floor code |\n|---|---|---|\n| 103 | — (no name on schedule) | RT-1 |\n| **100** | (name not returned) | RF-1 |"
    assert {(m["row"], m["column"]) for m in citation_mismatches(reply, ROOMS)} == {("103", "ROOM NAME"), ("100", "ROOM NAME")}


def test_agreeing_answers_and_unjudgeable_cells_pass():
    reply = ("| Room | Name | Floor finish | Ceiling |\n|---|---|---|---|\n| 100 | **SECURE VESTIBULE** | RF-1 (rubber) | — |\n"
             "| 103 | RR 2 | **RT-1** | GYP-1 |\n| 999 | Not cited | CPTT-1 | |")
    assert citation_mismatches(reply, ROOMS) == []          # blank schedule cell, uncited row: nothing to contradict
    assert citation_mismatches("Rooms 100 and 101 are CPTT-1.", ROOMS) == []   # prose is not judged


def test_door_headers_map_to_one_column_and_spacing_does_not_count():
    good = "| Door | Door type | Frame material | HW set | Rating |\n|---|---|---|---|---|\n| 100A | F G 2 | HM | 1 | — |"
    assert citation_mismatches(good, DOORS) == []
    bad = "| Door | Door type | Frame matl | Hardware set |\n|---|---|---|---|\n| 100A | FG 2 | HM | 3 |"
    assert citation_mismatches(bad, DOORS) == [{"row": "100A", "column": "HARDWARE SET NO.", "said": "3", "cited": "1"}]
    ambiguous = "| Door | Type |\n|---|---|\n| 100A | F |"        # door type or glass type: not judged
    assert citation_mismatches(ambiguous, DOORS) == []


def test_no_citations_no_findings():
    assert citation_mismatches("| Room | Floor |\n|---|---|\n| 100 | CPTT-1 |", []) == []


def test_a_make_and_model_written_without_its_labels_agrees():
    fixtures = [{"tool": "query_table", "link": {"citations": [
        cite("WC-1", "MAKE AND MODEL", "WATER CLOSET: AMERICAN STANDARD 3641001.020 VALVE: SLOAN REGAL 111-1.6"),
        cite("FD-1", "MAKE AND MODEL", "ZURN Z415B")]}}]
    good = ("| Mark | Make and model |\n|---|---|\n| WC-1 | American Standard 3641001.020 / Sloan Regal 111-1.6 |\n"
            "| FD-1 | Zurn Z415B |")
    assert citation_mismatches(good, fixtures) == []
    bad = "| Mark | Make and model |\n|---|---|\n| WC-1 | American Standard 3641001.020 / Sloan Regal 111-1.28 |"
    assert [m["row"] for m in citation_mismatches(bad, fixtures)] == ["WC-1"]


# ── door counts tied to what they count ─────────────────────────────────────────────────────────────────────────────

_BANK = {"status": "done",
         "doors": {"scheduled": 8, "groups": [
             {"type": "A", "size": "3'-0\" x 7'-0\"", "count": 4, "hardware_sets": {"2": 1, "3": 3}},
             {"type": "A", "size": "4'-8\" x 7'-0\"", "count": 1, "hardware_sets": {"4": 1}},
             {"type": "B", "size": "3'-0\" x 6'-11\"", "count": 2, "hardware_sets": {"1": 2}},
             {"type": "B", "size": "6'-0\" x 7'-0\"", "count": 1, "hardware_sets": {"1": 1}}]},
         "hardware": {"sets": [{"set": "1", "doors": 3}, {"set": "2", "doors": 1}, {"set": "3", "doors": 3},
                               {"set": "4", "doors": 1}]},
         "windows": {"types": [{"type": "W1", "count": 4}]}}


def test_a_door_count_said_of_a_hardware_set_is_checked_against_that_set():
    """Live 2026-10-29, a bank renovation on the team site: "Set 1 — 2 doors (E100, E101)" under a takeoff that puts 3
    doors on set 1 (100E is listed twice). Every number in it occurs somewhere in the result, so nothing flagged it."""
    reply = ("**Doors by type and size**\n\n| Type | Size | Qty | Marks |\n|---|---|---|---|\n"
             "| A | 3'-0\" x 7'-0\" | 4 | 108A, E102, E104, E111 |\n| B | 3'-0\" x 6'-11\" | 2 | 100E (listed twice) |\n\n"
             "- Set 1 — 2 doors (E100, E101): exit device, closer\n- Set 3 — 3 doors (E102, E104, E111): passage lockset\n")
    found = rc.unbacked_claims(reply, rc.Evidence([_BANK]))
    assert [(f["kind"], f["said"]) for f in found] == [("count", "Set 1 — 2 doors")]
    assert "3 doors on hardware set 1" in found[0]["why"]


def test_a_type_row_is_checked_by_type_and_size_and_window_rows_are_left_alone():
    reply = ("| Type | Size | Qty |\n|---|---|---|\n| A | 3'-0\" x 7'-0\" | 5 |\n| B | 6'-0\" x 7'-0\" | 1 |\n\n"
             "| Type | Qty |\n|---|---|\n| W1 | 4 |\n| B | 3 |\n\nSet 1 → 2 tags on the hardware sheet; 8 doors in all.")
    found = rc.unbacked_claims(reply, rc.Evidence([_BANK]))
    assert [f["said"] for f in found] == ["A | 5"]                    # B (3 in all) is right, W1 a window, "tags" no doors
