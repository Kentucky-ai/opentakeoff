"""Real-set check 2026-11-21: a cover sheet's drawing index split by discipline ("INDEX - STRUCTURAL" centred over its
S-numbers) was not read: the heading did not match and its column started 0.084 left of the heading, past the 0.08
window. The S-sheets then took no number from the index. Fictional lines laid out as on that sheet."""
from types import SimpleNamespace

from project_record import inventory


def _ln(i, text, x0, y0, x1, right=None):
    return SimpleNamespace(i=i, up=text.upper(), text=text, box=(x0, y0, x1, y0 + 0.007), rot=0, right=right)


def test_a_discipline_heading_is_an_index_heading():
    for head in ("INDEX - STRUCTURAL", "INDEX: FIRE PROTECTION", "LIST - CIVIL DRAWINGS", "INDEX OF DRAWINGS", "SHEET INDEX"):
        assert inventory.INDEX_HEAD.match(head), head
    for not_head in ("DRAWING INDEX SHEET", "INDEX", "INDEX - 3"):
        assert not inventory.INDEX_HEAD.match(not_head), not_head


def test_a_list_centred_under_its_heading_is_read():
    head = _ln(0, "INDEX - STRUCTURAL", 0.371, 0.050, 0.418)
    rows = [("S100", "FICTIONAL FOUNDATION PLAN"), ("S101", "FICTIONAL FIRST FRAMING PLAN"), ("S102", "FICTIONAL ROOF FRAMING")]
    lines = [head]
    for k, (num, title) in enumerate(rows):
        y = 0.112 + 0.008 * k
        lines.append(_ln(len(lines) + 1, title, 0.300, y, 0.40))
        lines.append(_ln(len(lines) + 1, num, 0.287, y, 0.298, right=len(lines)))
    got = inventory._entries_under(lines, head, "plans.pdf")
    assert [(e["number"], e["title"]) for e in got] == rows


def _entries(*nums):
    return {inventory.sheet_key(n): {"number": n, "title": f"FICTIONAL {n}"} for n in nums}


def test_the_title_blocks_own_drawing_number_beats_a_reference_bubble_in_the_bottom_strip():
    """Real set 2026-11-21: elevation reference bubbles ("A203" at y 0.88, x 0.30) on nine plan sheets were taken for
    their numbers; the true number ended the DRAWING NO line in the bottom-right title block ("...-PRJ- A100")."""
    entries = _entries("A100", "A203", "A102A", "S101", "S260")
    bubble = _ln(1, "A203", 0.302, 0.880, 0.311)
    note = _ln(2, "1. FICTIONAL SLAB NOTE. SEE SHEET S260.", 0.751, 0.352, 0.859)
    drawing_no = _ln(3, "FICT-D-PRJ- A100", 0.909, 0.959, 0.959)
    assert inventory._title_block_hit([bubble, note, drawing_no], entries)[0]["number"] == "A100"
    # a general note in the right-hand column is not the title block
    assert inventory._title_block_hit([note, _ln(4, "FICT-D-PRJ- S101", 0.909, 0.959, 0.959)], entries)[0]["number"] == "S101"
    # the page prints its own number the index does not list: no bubble is taken in its place
    assert inventory._title_block_hit([bubble, _ln(5, "FICT-D-PRJ- A102A.1", 0.909, 0.959, 0.959)], entries) is None
    # a sheet whose title block gives nothing better still reads a whole-number line in the bottom strip, as before
    assert inventory._title_block_hit([bubble], entries)[0]["number"] == "A203"
