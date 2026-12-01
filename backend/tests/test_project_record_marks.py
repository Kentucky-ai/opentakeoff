"""Cross-discipline mark families, named-sheet schedules, schedule row completeness and printed abbreviations, made
in the record before the agent sees a question (fictional fixtures only):

* the architect's fixture marks (WC-3, LAV-1) against the plumbing schedule's (WC-2, L-1): each mark one discipline has
  and the other's schedule lacks is a mark_mismatch review item naming the probable equivalent, with sources;
* a question naming a sheet is answered from that sheet's own schedules, never another discipline's;
* a schedule the table reader missed inside a sheet-wide grid is read from the page's ruled grid with every row; two
  rows printed with one key stay two rows; the table reader's row count is checked against the grid's;
* a term a schedule uses (CFCI) carries the expansion the set's abbreviation list prints, and only a set printing no
  list falls back to the labelled standard table."""
import gzip
import json
import sys

import pytest

import store
from reading import source_links as L
from tests.test_project_record import SHA, _page, _table

PDF = "fictional-marks.pdf"
A1, A4, P6, FP, G0 = PDF, f"{PDF}#2", f"{PDF}#3", f"{PDF}#4", f"{PDF}#5"


def _cells(rows, x0=100.0, y0=100.0, w=60.0, h=10.0):
    """A ruled grid's cells from {row: {col: text}} (page points, 1000 x 1000 page)."""
    out = []
    for r, cols in rows.items():
        for c, text in cols.items():
            out.append({"row": r, "col": c, "text": text, "bbox": [x0 + c * w, y0 + r * h, x0 + (c + 1) * w, y0 + (r + 1) * h]})
    return out


def _grid(*tables):
    return {"pageWidth": 1000, "pageHeight": 1000, "space": "pdf-points-topleft",
            "tables": [{"bbox": [100, 100, 900, 600], "cells": cells} for cells in tables]}


EQUIPMENT_GRID = _cells({
    0: {0: "K10", 1: "INTERIOR ELEVATION - BREAK ROOM"},                       # another drawing's title in the grid
    1: {2: "EQUIPMENT SCHEDULE - ANNEX"},
    2: {2: "TYPE MARK", 3: "DESCRIPTION", 4: "MANUFACTURER", 5: "PROVIDED/ INSTALLED", 6: "REMARKS"},
    3: {2: "E-01", 3: "MICROWAVE OVEN", 4: "CONTOSO", 5: "CFCI", 6: "BREAK ROOM"},
    4: {2: "E-02", 3: "COFFEE MAKER", 4: "FABRIKAM", 5: "OFOI", 6: "MOUNT 48\" AFF UON"},
    5: {0: "3' - 6\"", 1: "PTL-2 QTZ-1"},                                         # elevation text printed across
    6: {2: "E-03", 3: "AUTO WINDOW SHADE", 4: "NORTHWIND", 5: "CFCI", 6: "FLEXIBLE SUN CONTROL WITH"},
    7: {6: "TABLET APP"},                                                          # its remarks wrapped
    8: {2: "NOTE: FURNITURE BY OTHERS"},
})
SPRINKLER_GRID = _cells({
    0: {0: "SPRINKLER HEAD SCHEDULE"},
    1: {0: "SYMBOL", 1: "ORF", 2: "TEMP", 3: "STYLE", 4: "MFG.", 5: "REMARKS"},
    2: {1: "1/2\"", 2: "155", 3: "UPRIGHT", 4: "CONTOSO", 5: "SEE NOTE 1"},
    3: {1: "1/2\"", 2: "155", 3: "CONCEALED", 4: "CONTOSO", 5: "SEE NOTE 2"},
    4: {1: "1/2\"", 2: "200", 3: "SIDEWALL", 4: "CONTOSO", 5: ""},
    5: {0: "NOTES: 1. GUARDS IN MECHANICAL ROOMS. 2. COVER PLATES WHITE."},
}, x0=300, y0=700)


def _abbreviation_list():
    """A printed two-column abbreviation list under its heading, and one definition printed on a line."""
    pairs = [("AFF", "ABOVE FINISHED FLOOR"), ("CFCI", "CONTRACTOR FURNISHED CONTRACTOR INSTALLED"), ("EQ", "EQUAL"),
             ("NIC", "NOT IN CONTRACT"), ("TYP", "TYPICAL"), ("ACOUS", "ACOUSTICAL"), ("ALUM", "ALUMINUM"),
             ("M501", "MECHANICAL DETAILS")]       # a sheet number in an index column is no abbreviation
    words = [("ABBREVIATIONS", [.05, .03, .12, .036])]
    for i, (a, e) in enumerate(pairs):
        y = .05 + i * .007
        words += [(a, [.05, y, .05 + .006 * len(a), y + .006]), (e, [.09, y, .09 + .005 * len(e), y + .006])]
    words.append(("B. OFOI (O.F.O.I.) = OWNER FURNISHED OWNER INSTALLED", [.4, .05, .7, .056]))
    return words


def _graph():
    arch = _table(A4, "TOILET ACCESSORY SCHEDULE", ["MARK", "DESCRIPTION", "MANUFACTURER"],
                  [("WC-1", ["WC-1", "WATER CLOSET", "REFER TO PLUMBING DRAWINGS"]),
                   ("WC-3", ["WC-3", "ACCESSIBLE WATER CLOSET", "REFER TO PLUMBING DRAWINGS"]),
                   ("LAV-1", ["LAV-1", "UNDER COUNTER MTD LAVATORY", "REFER TO PLUMBING DRAWINGS"]),
                   ("LAV-2", ["LAV-2", "HC LAVATORY", "REFER TO PLUMBING DRAWINGS"]),
                   ("T-1", ["T-1", "GRAB BAR - 42 INCH", "FABRIKAM WASHROOM"])],
                  [.05, .05, .5, .15], kind="reference")
    plumb = _table(P6, "PLUMBING FIXTURE SCHEDULE", ["MARK", "FIXTURE TYPE", "DESCRIPTION / SPECIFICATIONS"],
                   [("WC-1", ["WC-1", "WATER CLOSET", "FLOOR MOUNTED, FLUSH VALVE, VITREOUS CHINA"]),
                    ("WC-2", ["WC-2", "WATER CLOSET (ACCESSIBLE)", "FLOOR MOUNTED, FLUSH VALVE, 18 INCH RIM"]),
                    ("L-1", ["L-1", "UNDERMOUNT LAVATORY", "VITREOUS CHINA, RECTANGULAR"]),
                    ("L-2", ["L-2", "LAVATORY (ACCESSIBLE)", "WALL HUNG, CONCEALED ARM SUPPORT"]),
                    ("SA-A", ["SA-A", "SHOCK ARRESTOR", "SIZE A"])],
                   [.05, .05, .5, .15], kind="reference")
    sprinkler = _table(FP, "SPRINKLER HEAD SCHEDULE", ["SYMBOL", "ORF", "TEMP", "STYLE", "MFG.", "REMARKS"],
                       [("1/2\"", ["", "1/2\"", "155", "UPRIGHT", "CONTOSO", "SEE NOTE 1"]),
                        ("1/2\"", ["", "1/2\"", "155", "CONCEALED", "CONTOSO", "SEE NOTE 2"])],
                       [.3, .7, .7, .76], kind="reference",
                       notes=["1. PROVIDE HEAD GUARDS IN MECHANICAL ROOMS.", "2. COVER PLATE FINISH WHITE."])
    return {"available": True,
            "sheets": [{"key": A1, "sheet_no": "A-101", "role": "plan"}, {"key": A4, "sheet_no": "A-401", "role": "plan"},
                       {"key": P6, "sheet_no": "P-601", "role": "schedule"}, {"key": FP, "sheet_no": "FP-001", "role": "schedule"},
                       {"key": G0, "sheet_no": "G-001", "role": "general"}],
            "tables": [arch, plumb, sprinkler], "tags": [], "rooms": [], "callouts": [], "revisions": [], "notes": []}


def _make(tmp_path, monkeypatch, abbreviations=True):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("OTP_RECORD_REFRESH", "sync")
    monkeypatch.setitem(sys.modules, "legend_index", None)
    rec = store.create_project("Mark family fixture", "", "", "")
    pid = rec["id"]
    d = tmp_path / pid
    data = json.loads((d / "project.json").read_text())
    data["source_files"] = [{"name": PDF, "sha256": SHA, "kind": "plan", "document_role": "drawing", "pages": 5}]
    (d / "project.json").write_text(json.dumps(data))
    graph = _graph()
    pages = [_page(A1, "A-101", [("FIRST FLOOR PLAN", [.4, .9, .6, .92]), ("E-01", [.30, .30, .32, .31]),
                                 ("E-03", [.50, .30, .52, .31])]),
             _page(A4, "A-401", [("ENLARGED TOILET PLAN", [.4, .9, .6, .92])], page_no=2),
             _page(P6, "P-601", page_no=3), _page(FP, "FP-001", page_no=4),
             _page(G0, "G-001", _abbreviation_list() if abbreviations else [("GENERAL NOTES", [.1, .1, .2, .11])], page_no=5)]
    pages[1]["page"]["grid_reply"] = _grid(EQUIPMENT_GRID)
    pages[3]["page"]["grid_reply"] = _grid(SPRINKLER_GRID)
    graph["source_links"] = L.build(graph, pages)
    (d / "index").mkdir(exist_ok=True)
    (d / "index" / "graph.v1.json.gz").write_bytes(gzip.compress(json.dumps({"version": 1, "graph": graph}).encode()))
    (d / "index" / "pages").mkdir()
    (d / "index" / "pages" / f"{SHA}.v1.json.gz").write_bytes(
        gzip.compress(json.dumps({"version": 1, "pages": [p["page"] for p in pages]}).encode()))
    from project_record import storage
    storage.build(d)
    return pid, d


@pytest.fixture
def marks(tmp_path, monkeypatch):
    return _make(tmp_path, monkeypatch)


def _record(d):
    from project_record import storage
    return storage.load(d)


# ── cross-discipline mark families ──────────────────────────────────────────


# ── named-sheet schedules ───────────────────────────────────────────────────


# ── schedule rows ───────────────────────────────────────────────────────────


# ── abbreviations ───────────────────────────────────────────────────────────


def test_abbreviation_reading_rules():
    from project_record import abbreviations as ab
    assert ab.spelled_by("AFF", "ABOVE FINISHED FLOOR") and ab.spelled_by("ACOUS", "ACOUSTICAL")
    assert not ab.spelled_by("XYZ", "ABOVE FINISHED FLOOR")
    assert not ab.spelled_by("NIC", "NOT")              # an expansion no longer than its abbreviation
    assert ab.terms_in("PROVIDE TS 13 AT 42\" AFF, TYP.", {"TS", "AFF", "TYP"}) == ["AFF", "TYP"]     # TS 13 is a mark
