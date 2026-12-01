"""Specifications printed in a drawing set (a project manual bound into the drawing PDF, sections on sheets): the
section reader tolerates the plan index's split runs, titles on the line below the number and running headers; the
coverage names the sheets and sections; "which sheets have the specs" answers from the coverage, not the sheet index;
the spec evidence guard never says "no specification book" when the drawings print sections. Fictional pages only."""
import pytest


BOOK = "fictional-manual.pdf"


def _key(n):
    return BOOK if n == 1 else f"{BOOK}#{n}"


def _page(n, lines, sheet_no=None):
    """lines: (text, x0, y) one run each; marker runs ("A.") are separate runs on the same y."""
    items = []
    for text, x0, y in lines:
        items.append([text, x0, y, min(x0 + 0.0075 * len(text), 0.88), y + 0.009])
    return {"page": n, "w": 612, "h": 792, "has_text": True, "sheet_no": sheet_no, "items": items, "lines": []}


def _header(title_and_number):
    return [("FICTIONAL CLINIC - Remodel", 0.118, 0.045), (title_and_number, 0.6, 0.045)]


def _manual():
    p1 = _page(1, _header("SECTIONAL O VERHEAD DOORS – 08361 0") + [
        ("SECTION 08 361 0", 0.43, 0.095), ("SECTIONAL OVERH EAD DOORS", 0.37, 0.115),
        ("PART 1 GENERAL", 0.118, 0.152), ("1.01 SECTION INCLUDES", 0.118, 0.172),
        ("A.", 0.157, 0.191), ("Overhead sectional doors, electrically operated.", 0.18, 0.191),
        ("B.", 0.157, 0.211), ("Operating hardware and supports.", 0.18, 0.211),
        ("1.02 RELATED REQUIREMENTS", 0.118, 0.25), ("A.", 0.157, 0.27),
        ("Section 087100 - Door Hardware: Lock cylinders.", 0.18, 0.27), ("Page 1 of 2", 0.8, 0.94)])
    # the next page prints few markers and no structure line except its running header: still the open section
    p2 = _page(2, _header("SECTIONAL O VERHEAD DOORS – 08361 0") + [
        ("2.01 MANUFACTURERS", 0.118, 0.09), ("A.", 0.157, 0.11),
        ("Basis of Design: Fabrikam Door Co., Model 400.", 0.18, 0.11), ("B.", 0.157, 0.13),
        ("Substitutions: Not permitted.", 0.18, 0.13), ("END OF SECTION", 0.43, 0.2), ("Page 2 of 2", 0.8, 0.94)])
    # a Division 00 document: a heading over article titles, no PART 1; the title on the line below the number
    p3 = _page(3, [("SECTION 004100", 0.43, 0.095), ("BID FORM", 0.45, 0.11), ("1.1 BID SUBMISSION", 0.118, 0.15),
                   ("A.", 0.153, 0.17), ("Submit the bid on this form.", 0.18, 0.17),
                   ("1.2 ACKNOWLEDGEMENT OF ADDENDA", 0.118, 0.2), ("A.", 0.153, 0.22),
                   ("List each addendum received.", 0.18, 0.22)])
    # "SECTIO N" and "G ENERAL": the index split the words
    p4 = _page(4, [("SECTIO N 047200", 0.40, 0.10), ("CAST STONE MASONRY", 0.40, 0.12),
                   ("PART 1 - G ENERAL", 0.117, 0.15), ("1.01 SUMMARY", 0.117, 0.17), ("A.", 0.14, 0.19),
                   ("Cast stone lintels and sills.", 0.18, 0.19), ("PART 2 - PRODUCTS", 0.117, 0.22),
                   ("2.01 MATERIALS", 0.117, 0.24), ("A.", 0.14, 0.26), ("Basis-of-Design: Contoso Stone.", 0.18, 0.26),
                   ("END OF SECTION 047200", 0.40, 0.30)])
    # a drawing sheet with section view titles is never a specification page
    p5 = _page(5, [("SECTION", 0.2, 0.3), ("BUILDING SECTION", 0.2, 0.5), ("SECTION A", 0.6, 0.5),
                   ("1. SEE STRUCTURAL", 0.1, 0.8)], sheet_no="A-301")
    return {_key(n): p for n, p in ((1, p1), (2, p2), (3, p3), (4, p4), (5, p5))}


def test_sheet_lists_name_numbers_or_page_ranges_never_first_and_last_alone():
    from project_record.specs import sheet_label, sheet_list
    numbers = {"set.pdf#3": "G-201", "set.pdf#4": "G-202"}
    assert sheet_list(["set.pdf#3", "set.pdf#4"], numbers) == "G-201, G-202"
    keys = [_key(n) for n in (1, 2, 3, 7, 8, 12)]
    assert sheet_list(keys, {}) == f"{BOOK} pages 1–3, 7–8, 12"
    assert sheet_label(_key(9), {}) == f"{BOOK} p.9"


