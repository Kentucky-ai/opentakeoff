"""The project record (backend/project_record/): entities, links, scoping drops, near keys, conflicts, unresolved
items, correction replay, routes and a missing legend index. Fictional one-PDF set built through the real
reading.source_links builder; no customer data."""
import gzip
import json
import sys
import types

import pytest
from fastapi.testclient import TestClient

import store
from reading import source_links as L

SHA = "a" * 64
SPEC_SHA = "b" * 64
PDF = "set.pdf"
PLAN, FINISH, ELEC = PDF, f"{PDF}#2", f"{PDF}#3"


def _row(sheet, key, cells, y):
    return {"key": key, "sheet": sheet,
            "cells": {col: {"text": v, "bbox": [.1 + i * .08, y, .17 + i * .08, y + .01]} for i, (col, v) in enumerate(cells.items())}}


def _table(sheet, title, headers, rows, region, kind="finish", **extra):
    y0 = region[1] + .01
    return {"sheet": sheet, "kind": kind, "title": {"text": title, "sheet": sheet, "bbox": [region[0], region[1] - .01, region[2], region[1]]},
            "region": region, "headers": headers,
            "rows": [_row(sheet, k, dict(zip(headers, cells)), y0 + i * .015) for i, (k, cells) in enumerate(rows)], **extra}


def _page(sheet, number, words=(), page_no=1):
    items = [[text, *box] for text, box in words]
    return {"key": sheet, "source_sha256": SHA, "page": {
        "page": page_no, "w": 1000, "h": 1000, "has_text": True, "sheet_no": number,
        "scale": {"label": '1/8" = 1\'-0"', "upp": 0.0555, "multi": False} if page_no == 1 else None,
        "items": items, "lines": [[t, [[i, 0, len(t)]], -1] for i, (t, _) in enumerate(words)]}}


def _graph():
    tables = [
        _table(FINISH, "CARPET SCHEDULE", ["FINISH CODE", "MANUFACTURER", "STYLE NAME"],
               [("CPT-1", ["CPT-1", "ACME MILLS", "LOOP PILE"])], [.05, .05, .5, .1]),
        _table(FINISH, "PORCELAIN TILE AND BASE SCHEDULE", ["FINISH CODE", "MANUFACTURER", "COLOR"],
               [("PTF-2", ["PTF-2", "TILECO", "GREY"])], [.05, .15, .5, .2], kind="equipment"),
        _table(FINISH, "ROOM FINISH SCHEDULE", ["ROOM NO", "ROOM NAME", "FLOOR", "BASE", "AREA"],
               [("101", ["101", "OFFICE", "CPT-1", "RB-9", "100 SF"])], [.05, .25, .5, .3], kind="room-finish"),
        _table(FINISH, "DOOR SCHEDULE", ["MARK", "WIDTH", "HARDWARE"],
               [("101", ["101", "3'-0\"", "3"]), ("102", ["102", "3'-0\"", ""])], [.05, .35, .5, .4], kind="reference",
               other_family="DOOR"),
        _table(ELEC, "PANEL LP-1", ["CKT", "CIRCUIT DESCRIPTION"], [("11", ["11", "LIGHTING"]), ("12", ["12", "SPARE"])],
               [.05, .05, .5, .1], kind="equipment"),
        _table(ELEC, "signature must be verified on", ["MARK", "DESCRIPTION"],
               [("ISSUE DATE:", ["ISSUE DATE:", "2026"]), ("COMM. NO.:", ["COMM. NO.:", "7"]), ("DRAWN BY:", ["DRAWN BY:", "X"])],
               [.9, .9, .99, .99], kind="reference"),
    ]
    tags = [
        {"sheet": PLAN, "text": "11", "bbox": [.30, .30, .31, .31]},           # bare number → E panel row: dropped
        {"sheet": PLAN, "text": "CPT-1", "bbox": [.42, .40, .45, .41]},        # beside room 101
        {"sheet": PLAN, "text": "CPT1", "bbox": [.60, .60, .62, .61]},         # normalized key
        {"sheet": PLAN, "text": "PFT-2", "bbox": [.62, .62, .65, .63]},        # one letter from PTF-2
        {"sheet": PLAN, "text": "101", "bbox": [.40, .40, .41, .41]},          # the room tag (door 101 shares it)
        {"sheet": PLAN, "text": "COMM. NO.", "bbox": [.50, .80, .55, .81]},    # title-block word
    ]
    return {"available": True,
            "sheets": [{"key": PLAN, "sheet_no": "A-101", "role": "plan"}, {"key": FINISH, "sheet_no": "A-601", "role": "schedule"},
                       {"key": ELEC, "sheet_no": "E-601", "role": "schedule"}],
            "tables": tables, "tags": tags,
            "rooms": [{"tag": "101", "name": "OFFICE", "sheet": PLAN, "bbox": [.40, .40, .41, .41], "corroboration": "name"}],
            "callouts": [{"detail": "3", "target_sheet": "A-501", "sheet": PLAN, "bbox": [.7, .7, .72, .72]}],
            "revisions": [], "notes": []}


def _pages():
    return [_page(PLAN, "A-101", [("FIRST FLOOR FINISH PLAN", [.4, .9, .6, .92])]), _page(FINISH, "A-601", page_no=2),
            _page(ELEC, "E-601", page_no=3)]


def _spec_generation():
    blocks = [{"id": "block-" + "1" * 64, "kind": "text", "text_raw": "x", "order": 0,
               "citations": [{"page_ordinal": 4, "bbox": {"coordinates": [0, 0, 1, 1]}, "reader": "opendataloader",
                              "reading_origin": "native", "observation_id": "o", "reader_box": [0, 0, 1, 1],
                              "reader_origin": "top_left"}]}]
    sections = [{"id": "section-carpet", "number": "09 68 13", "title": "TILE CARPETING", "block_ids": [blocks[0]["id"]],
                 "boundary_status": "observed"},
                {"id": "section-hw", "number": "08 71 00", "title": "DOOR HARDWARE", "block_ids": [blocks[0]["id"]],
                 "boundary_status": "observed"}]
    clauses = [{"id": "clause-1", "section_id": "section-carpet", "path": ["PART 2", "2.1"], "block_ids": [blocks[0]["id"]],
                "text_raw": "2.1 CPT-1 CARPET TILE A. Basis of design: Fabrikam Floors, Harbor collection.", "references": []},
               {"id": "clause-2", "section_id": "section-hw", "path": ["PART 2", "2.2"], "block_ids": [blocks[0]["id"]],
                "text_raw": "Hardware Set 3: hinges, lockset, closer.", "references": []}]
    return {"id": "generation-" + "c" * 64, "source_sha256": SPEC_SHA, "blocks": blocks, "sections": sections,
            "clauses": clauses}


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("OTP_RECORD_REFRESH", "sync")
    monkeypatch.setitem(sys.modules, "legend_index", None)     # not built: the record says so
    rec = store.create_project("Record fixture", "", "", "")
    pid = rec["id"]
    d = tmp_path / pid
    data = json.loads((d / "project.json").read_text())
    data["source_files"] = [{"name": PDF, "sha256": SHA, "kind": "plan", "document_role": "drawing", "pages": 3},
                            {"name": "manual.pdf", "sha256": SPEC_SHA, "kind": "spec", "document_role": "specification"}]
    (d / "project.json").write_text(json.dumps(data))
    graph = _graph()
    graph["source_links"] = L.build(graph, _pages())
    (d / "index").mkdir(exist_ok=True)
    (d / "index" / "graph.v1.json.gz").write_bytes(gzip.compress(json.dumps({"version": 1, "graph": graph}).encode()))
    (d / "index" / "pages").mkdir()
    pages = [p["page"] for p in _pages()]
    (d / "index" / "pages" / f"{SHA}.v1.json.gz").write_bytes(gzip.compress(json.dumps({"version": 1, "pages": pages}).encode()))
    spec_root = d / "specifications"
    gen = _spec_generation()
    (spec_root / "generations" / SPEC_SHA).mkdir(parents=True)
    (spec_root / "generations" / SPEC_SHA / f"{gen['id']}.json").write_text(json.dumps({"sha256": "x", "generation": gen}))
    (spec_root / "active.json").write_text(json.dumps({SPEC_SHA: {"generation_id": gen["id"], "coverage": {"source_read_complete": True}}}))
    (d / "takeoff_canvas").mkdir()
    (d / "takeoff_canvas" / "annotations.json").write_text(json.dumps({"rev": 3, "sheets": [], "conditions": [
        {"id": "cnd-cpt", "finish_tag": "CPT-1", "buildup": [{"role": "finish", "unit": "sf"}]},
        {"id": "cnd-idle", "finish_tag": "VCT-9"}],
        "shapes": [{"id": "s1", "sheet_id": PLAN, "condition_id": "cnd-cpt", "measure_role": "floor_area",
                    "verts_norm": [[.35, .35], [.47, .35], [.47, .47], [.35, .47]], "computed": {"area_sf": 150.0}},
                   {"id": "s2", "sheet_id": PLAN, "condition_id": "cnd-ghost", "measure_role": "count", "verts_norm": [[.1, .1]],
                    "computed": {}}]}))
    from project_record import storage
    storage.build(d)
    return pid, d


@pytest.mark.anonymous
def test_routes_refuse_an_anonymous_caller(project):
    import main
    pid, _ = project
    c = TestClient(main.app)
    for method, url in (("get", f"/api/projects/{pid}/record/code:CPT1"), ("get", f"/api/projects/{pid}/record?search=x"),
                        ("get", f"/api/projects/{pid}/record-review")):
        assert getattr(c, method)(url).status_code == 401
    assert c.post(f"/api/projects/{pid}/record/correct", json={"entity_id": "code:CPT1", "field": "x", "value": "1"}).status_code == 401
