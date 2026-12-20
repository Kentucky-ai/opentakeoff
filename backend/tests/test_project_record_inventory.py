"""The project record's sheet inventory and the fact classes live grading found missing (2026-10-28, c5): sheets by
discipline (number designator, title, the printed drawing index, a page whose number was not read), a drawing index or
callout naming a sheet the set lacks, every row of a design criteria block (factors, totals, notes, the ASCE edition),
roof facts, project identity conflicts, bid alternates beside the base bid, per-level areas of work, the primary
source of a fact printed on several sheets, and an explicit "not found in the indexed record". Fictional fixtures only:
no customer data."""
from pathlib import Path

import pytest

from project_record import facts as F
from project_record import inventory, plans


def _page(lines, number="", page=1):
    """A plan_index page: `lines` are (text, box) or (text, box, below_index); every line is one item."""
    items, out = [], []
    for i, ln in enumerate(lines):
        text, box = ln[0], ln[1]
        below = ln[2] if len(ln) > 2 else -1
        items.append([text, *box])
        out.append([text, [[i, 0, len(text)]], below])
    return {"page": page, "w": 1000, "h": 1000, "rotation": 0, "has_text": True, "sheet_no": number, "items": items,
            "lines": out, "spans": [[t, b[0], b[1], b[2] - b[0], b[3] - b[1], 0] for t, *b in items],
            "reading": {"engines": [{"engine": "visible", "mode": "on", "status": "read", "removed_items": 0}]}}


def _facts(block, topic):
    return [f for f in block["facts"] if f["topic"] == topic]


def _rows(lines, x_label=0.10, x_value=0.30, y0=0.10, dy=0.01):
    """(label, value) rows printed as two columns: a label with its value beside it ("" = no value)."""
    out, y = [], y0
    for label, value in lines:
        if label:
            out.append((label, [x_label, y, x_label + 0.12, y + 0.006]))
        if value:
            out.append((value, [x_value, y, x_value + 0.06, y + 0.006]))
        y += dy
    return out


# ── design criteria blocks ──────────────────────────────────────────────────


# ── roofs, identity, alternates, areas of work ──────────────────────────────


# ── the inventory ───────────────────────────────────────────────────────────

def _set():
    """A fictional set: a cover with a drawing index (groups, a sheet not uploaded), two numbered sheets, a run of two
    pages whose numbers were not read, a callout to a sheet the set lacks."""
    index = [("SHEET INDEX", [.70, .10, .80, .11])]
    rows = [("General", None), ("G-001", "COVER SHEET"), ("Civil", None), ("C-101", "SITE GRADING PLAN"),
            ("C-102", "EROSION CONTROL PLAN"), ("Landscape", None), ("L-101", "PLANTING PLAN"),
            ("Architectural", None), ("A-101", "FLOOR PLAN"), ("A-201", "ROOF PLAN"), ("Structural", None),
            ("S-501", "FOUNDATION DETAILS")]
    y = 0.12
    for num, title in rows:
        index.append((num, [.70, y, .73, y + .006]))
        if title:
            index.append((title, [.75, y, .85, y + .006]))
        y += 0.01
    pages = {"set.pdf": _page(index, "G-001", 1),
             "set.pdf#2": _page([("GRADING NOTES", [.1, .1, .2, .11]), ("STORM DRAIN INLET", [.1, .2, .2, .21]),
                                 ("EROSION CONTROL", [.1, .3, .2, .31]), ("FINISH GRADE", [.1, .4, .2, .41])], "", 2),
             "set.pdf#3": _page([("SILT FENCE PER EROSION CONTROL NOTES", [.1, .1, .2, .11]), ("SEDIMENT TRAP", [.1, .2, .2, .21]),
                                 ("STORMWATER INLET PROTECTION", [.1, .3, .2, .31])], "", 3),
             "set.pdf#4": _page([("FLOOR PLAN", [.4, .9, .5, .91])], "A-101", 4),
             "set.pdf#5": _page([("ROOF PLAN", [.4, .9, .5, .91]), ("METAL ROOF PANELS", [.1, .1, .2, .11])], "A-201", 5)}
    part = plans.Part()
    info = {"discipline": {}, "number": {}, "titles": {}}
    for key, page in pages.items():
        number = page["sheet_no"]
        from project_record import sheets as sheetmeta
        meta = sheetmeta.parse_number(number)
        title = {"set.pdf": "COVER SHEET", "set.pdf#4": "FLOOR PLAN", "set.pdf#5": "ROOF PLAN"}.get(key, "SITE")
        part.entity("sheet", key, number or key, sheet_ids=[key],
                    facts={"number": number, "title": title, "view_titles": [], "discipline": meta.get("discipline", ""),
                           "levels": []})
        info["discipline"][key] = meta.get("discipline", "")
        info["number"][key] = number
        info["titles"][key] = [title]
    part.pending["callouts_missing"].append({"host": "sheet:set.pdf#4", "target": "S-501", "count": 2,
                                             "source": {"sheet_id": "set.pdf#4", "bbox_norm": None, "text": "3/S-501"},
                                             "candidates": []})
    return part, pages, info


def test_inventory_reads_the_drawing_index_and_places_unnumbered_pages():
    part, pages, info = _set()
    inv = inventory.build(part, pages, info)
    idx = inv["index"]
    assert idx["entries_total"] == 7
    assert {x["number"]: x["discipline"] for x in idx["entries"]}["C-101"] == "civil"
    # the two unread pages sit between G-001 and A-101 where the index lists C-101, C-102: matched by position
    got = {u["sheet_id"]: u.get("number_from_index") for u in inv["unnumbered"]}
    assert got == {"set.pdf#2": "C-101", "set.pdf#3": "C-102"}
    assert part.entities["sheet:set.pdf#2"]["facts"]["number_from_index"]["basis"].startswith("the page sits where")
    assert inv["disciplines"]["civil"]["count"] == 2
    assert {m["number"] for m in idx["missing_from_set"]} == {"L-101", "S-501"}
    assert "roof plan" in inv["plan_types"] and inv["plan_types"]["roof plan"] == ["A-201"]


@pytest.fixture()
def record(monkeypatch, tmp_path):
    from project_record import api, derive, storage
    part, pages, info = _set()
    status = {}
    block = plans._inventory(part, pages, info, status)
    fblock = F.build(pages, info)
    parts = {"plans": {"entities": part.entities, "links": {}, "pending": dict(part.pending), "inventory": block,
                       "facts": fblock, "sheet_specs": {"sections": [], "clauses": [], "sheets": []}}}
    composed = derive.compose(parts, None, [])
    rec = {"state": "ready", "parts": parts, "entities": composed["entities"], "links": composed["links"],
           "conflicts": composed["conflicts"], "unresolved": composed["unresolved"]}
    monkeypatch.setattr(storage, "ensure", lambda d: rec)
    monkeypatch.setattr(api, "_dir", lambda pid, d=None: Path(tmp_path))
    return rec


def test_erosion_control_and_roof_sheets_file_under_their_discipline():
    """e2e round 4: ESC1 (Erosion & Sediment Control) was filed under Electrical — "ES" is the electrical site designator
    — and the sample's R1.01 ROOF PLAN under "Resource"."""
    from agent_v2.record import _prefix_discipline
    from project_record import sheets as sheetmeta
    assert sheetmeta.parse_number("ESC1")["discipline"] == "civil"
    assert sheetmeta.parse_number("ESC-2.0")["discipline"] == "civil"
    assert sheetmeta.parse_number("EC1.0")["discipline"] == "civil"
    assert sheetmeta.parse_number("ES1.1")["discipline"] == "electrical"
    assert sheetmeta.parse_number("E1.01")["discipline"] == "electrical"
    assert _prefix_discipline("ESC1") == "civil" and _prefix_discipline("E101") == "electrical"
    ident = lambda no, title, disc=None: inventory.identity({"number": no, "title": title, "discipline": disc})
    assert ident("ESC1", "EROSION & SEDIMENT CONTROL PLAN", sheetmeta.parse_number("ESC1")["discipline"])["discipline"] == "civil"
    assert ident("R1.01", "ROOF PLAN", "resource")["discipline"] == "architectural"
    assert ident("R1.01", "RESOURCE INVENTORY", "resource")["discipline"] == "resource"
    assert ident("E1.4", "SWPPP NOTES", "electrical")["discipline"] == "civil"
    assert ident("E1.01", "POWER PLAN", "electrical")["discipline"] == "electrical"


def test_title24_energy_sheets_are_not_telecommunications():
    """Live e2e: T24-1/T24-2/T24-3 (Title 24 energy compliance) were filed under Telecommunications."""
    from project_record import sheets as sheetmeta
    for no in ("T24-1", "T24-2", "T24-3", "T-24.1", "T24.1"):
        assert sheetmeta.parse_number(no)["discipline"] == "general", no
    for no in ("T-101", "T1.01", "TN-001", "T0.01"):
        assert sheetmeta.parse_number(no)["discipline"] == "telecommunications", no
