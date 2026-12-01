"""Links the record makes before the agent sees a question, on every set and trade (fictional fixtures only):
an item type resolves to its own schedule by title, headers or kind, or says no such schedule exists (never the door
schedule); overhead / coiling openings are marked from their rows and linked to their section; hardware set items
carry their makers; the basis of design leads a section's products; a room finish row is read by column role;
products a finish legend list or a basis-of-design callout names are linked to their codes; a schedule row's note
numbers are keyed to the schedule's notes; a fraction whose slash was not read is flagged, never stated."""
import gzip
import json
import sys

import pytest

import store
from reading import source_links as L
from tests.test_project_record import SHA, _page, _table

PDF = "fictional-set.pdf"
A1, A6, S1, M6 = PDF, f"{PDF}#2", f"{PDF}#3", f"{PDF}#4"


def _book_section(number, title, clauses):
    """A fictional specification book generation with one section and its clauses (path, text)."""
    blocks = [{"id": "block-" + "1" * 64, "kind": "text", "text_raw": "x", "order": 0,
               "citations": [{"page_ordinal": 2, "bbox": {"coordinates": [0, 0, 1, 1]}, "reader": "opendataloader",
                              "reading_origin": "native", "observation_id": "o", "reader_box": [0, 0, 1, 1],
                              "reader_origin": "top_left"}]}]
    sections = [{"id": "section-1", "number": number, "title": title, "block_ids": [blocks[0]["id"]],
                 "boundary_status": "observed"}]
    ids = {tuple(path): f"clause-{i}" for i, (path, _) in enumerate(clauses)}
    rows = [{"id": f"clause-{i}", "section_id": "section-1", "path": path, "block_ids": [blocks[0]["id"]],
             "text_raw": text, "references": [], "parent_id": ids.get(tuple(path[:-1]))}
            for i, (path, text) in enumerate(clauses)]
    return {"id": "generation-" + "d" * 64, "source_sha256": "c" * 64, "blocks": blocks, "sections": sections, "clauses": rows}


def _graph():
    door = _table(A6, "DOOR SCHEDULE", ["MARK", "WIDTH", "HEIGHT", "TYPE", "HW SET", "REMARKS"],
                  [("101", ["101", "3'-0\"", "7'-0\"", "A", "1", ""]),
                   ("102", ["102", "3'-0\"", "7'-0\"", "A", "1", ""]),
                   ("110A", ["110A", "12'-0\"", "12'-0\"", "OH", "", "INSULATED OVERHEAD COILING DOOR"])],
                  [.05, .05, .6, .15], kind="reference", other_family="DOOR")
    hw = _table(A6, "HARDWARE SET #1", ["QTY", "ITEM", "MODEL/SERIES", "FINISH", "MANUF."],
                [("HINGE", ["3", "HINGE", "TA2714", "US26D", "FABRIKAM HINGE CO"]),
                 ("CLOSER", ["1", "CLOSER", "4040XP", "689", ""])], [.05, .2, .6, .3], kind="hardware")
    rooms = _table(A6, "ROOM FINISH SCHEDULE", ["ROOM NO", "ROOM NAME", "FLOOR", "BASE", "WALLS NORTH", "WALLS EAST",
                                                "WALLS SOUTH", "WALLS WEST", "CEILING", "CLG HT", "REMARKS"],
                   [("101", ["101", "OFFICE", "CPT-1", "RB-1", "PT-1", "PT-2", "PT-1", "PT-1", "ACT-1", "9'-0\"", "1"])],
                   [.05, .35, .9, .4], kind="room-finish")
    lintels = _table(S1, "LOOSE LINTEL SCHEDULE", ["MARK", "SIZE", "BEARING"],
                     [("L1", ["L1", "L4X3-1/2X1/4", "8\""])], [.05, .05, .5, .1], kind="reference")
    fans = _table(M6, "EXHAUST FAN SCHEDULE", ["MARK", "MANUFACTURER", "VOLTS/PHASE HP", "NOTES"],
                  [("EF-1", ["EF-1", "CONTOSO FANS", "208/1 34", "1"]), ("EF-2", ["EF-2", "CONTOSO FANS", "120/1 1/ 30", "2"])],
                  [.05, .05, .5, .1], kind="equipment", schedule_type="mechanical-equipment",
                  notes=["1. PROVIDE FACTORY DISCONNECT SWITCH.", "2. PROVIDE SPEED CONTROL."])
    return {"available": True,
            "sheets": [{"key": A1, "sheet_no": "A-101", "role": "plan"}, {"key": A6, "sheet_no": "A-601", "role": "schedule"},
                       {"key": S1, "sheet_no": "S-501", "role": "schedule"}, {"key": M6, "sheet_no": "M-601", "role": "schedule"}],
            "tables": [door, hw, rooms, lintels, fans], "tags": [{"sheet": A1, "text": "ACT-1", "bbox": [.4, .4, .42, .41]}],
            "rooms": [], "callouts": [], "revisions": [], "notes": []}


def _legend_items():
    """A finish legend printed as a material list (one run per word, as a plan index reads it) and a basis-of-design
    callout whose phrase wraps onto the next line."""
    rows = [(0.70, "FLOORING"), (0.71, "CPT-1 CONTOSO MILLS HARBOR 24X24 TILE"), (0.72, "VCT-1 FABRIKAM STANDARD 12X12 GREY"),
            (0.73, "RB-1 FABRIKAM 4\" RUBBER BASE"), (0.75, "CEILING TILE"),
            (0.76, "ACT-1 CONTOSO LUNA 2X2 ON CONTOSO PRELUDE GRID (BASIS OF"), (0.77, "DESIGN)")]
    items = []
    for y, text in rows:
        x = 0.70
        for word in text.split():
            w = 0.0045 * len(word)
            items.append((word, [x, y, x + w, y + 0.006]))
            x += w + 0.003
    return items


def _make(tmp_path, monkeypatch, book=None):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("OTP_RECORD_REFRESH", "sync")
    monkeypatch.setitem(sys.modules, "legend_index", None)
    rec = store.create_project("Item link fixture", "", "", "")
    pid = rec["id"]
    d = tmp_path / pid
    data = json.loads((d / "project.json").read_text())
    data["source_files"] = [{"name": PDF, "sha256": SHA, "kind": "plan", "document_role": "drawing", "pages": 4}]
    if book:
        data["source_files"].append({"name": "manual.pdf", "sha256": book["source_sha256"], "kind": "spec",
                                     "document_role": "specification"})
    (d / "project.json").write_text(json.dumps(data))
    graph = _graph()
    pages = [_page(A1, "A-101", [("FIRST FLOOR PLAN", [.4, .9, .6, .92]), ("ACT-1", [.4, .4, .42, .41]),
                                 *_legend_items()]),
             _page(A6, "A-601", page_no=2), _page(S1, "S-501", page_no=3), _page(M6, "M-601", page_no=4)]
    graph["source_links"] = L.build(graph, pages)
    (d / "index").mkdir(exist_ok=True)
    (d / "index" / "graph.v1.json.gz").write_bytes(gzip.compress(json.dumps({"version": 1, "graph": graph}).encode()))
    (d / "index" / "pages").mkdir()
    (d / "index" / "pages" / f"{SHA}.v1.json.gz").write_bytes(
        gzip.compress(json.dumps({"version": 1, "pages": [p["page"] for p in pages]}).encode()))
    if book:
        root = d / "specifications"
        (root / "generations" / book["source_sha256"]).mkdir(parents=True)
        (root / "generations" / book["source_sha256"] / f"{book['id']}.json").write_text(json.dumps({"sha256": "x", "generation": book}))
        (root / "active.json").write_text(json.dumps({book["source_sha256"]: {"generation_id": book["id"],
                                                                             "coverage": {"source_read_complete": True}}}))
    from project_record import storage
    storage.build(d)
    return pid, d


SECTIONAL = _book_section("08 36 13", "SECTIONAL DOORS", [
    (["PART 2", "2.1"], "2.1 MANUFACTURERS"),
    (["PART 2", "2.1", "A"], "A. Basis-of-Design Product: Contoso Door Co., Model 400."),
    (["PART 2", "2.1", "B"], "B. Manufacturers: Subject to compliance, provide products by one of the following:"),
    (["PART 2", "2.1", "B", "1"], "1. Fabrikam Doors."),
    (["PART 2", "2.1", "B", "2"], "2. Northwind Overhead, or approved equal.")])


@pytest.fixture
def item_project(tmp_path, monkeypatch):
    return _make(tmp_path, monkeypatch, book=SECTIONAL)


def test_item_types_are_named_most_specific_first():
    from project_record.resolve import item_types
    assert item_types("What lintels are over door 101?") == ["lintel"]
    assert item_types("what are the toilet partitions") == ["toilet partition"]
    assert item_types("list the partition types") == ["partition type"]
    assert item_types("which overhead coiling doors are there") == ["overhead door"]
    assert item_types("what are the headers on the door schedule") == []        # table headers are no item
    assert item_types("what's in the remarks column") == []


def test_an_item_listed_inside_a_broader_schedule_is_found_by_its_rows():
    """Toilet accessories printed as rows of a RESTROOM FIXTURE SCHEDULE: those rows, not a plain no."""
    from project_record.resolve import schedules_for_item
    sched = {"id": "schedule:t1", "facts": {"title": "RESTROOM FIXTURE SCHEDULE", "kind": "material", "headers": ["MARK", "PRODUCT"]}}
    door = {"id": "schedule:t2", "facts": {"title": "DOOR SCHEDULE", "kind": "door", "headers": ["MARK", "TYPE"]}}
    rows = {"schedule:t1": [("r1", {"PRODUCT": "GRAB BAR"}), ("r2", {"PRODUCT": "SOAP DISPENSER"}), ("r3", {"PRODUCT": "LAVATORY"})],
            "schedule:t2": [("r4", {"TYPE": "A"})]}
    found, how, picked = schedules_for_item([sched, door], "toilet accessory", lambda s: rows[s["id"]])
    assert [s["id"] for s in found] == ["schedule:t1"] and how == "rows" and picked == {"schedule:t1": ["r1", "r2"]}
    assert schedules_for_item([door], "toilet accessory", lambda s: rows[s["id"]])[1] == "none"
