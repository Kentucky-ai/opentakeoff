"""One resolved identity per sheet (project_record.inventory.identity, facts.resolved) and every label the model and
the UI see made from it: the SHEET INDEX block, the plan index rows, tool results, citations, the reply check's sheet
numbers and sheet arguments given by number. A page whose printed number the reader missed (and whose title it read
as a word of the project name) is the sheet the drawing index places there, said so. Fictional fixtures only."""
import os
import time
from pathlib import Path

import pytest

from project_record import api, inventory, plans, storage
from project_record.schema import canonical

from tests.test_project_record_inventory import _set


# ── the identity ────────────────────────────────────────────────────────────

def test_a_printed_number_keeps_the_readers_values():
    ident = inventory.identity({"number": "A-101", "title": "FLOOR PLAN", "discipline": "architectural",
                                "view_titles": ["FIRST FLOOR PLAN"]}, {"title": "FLOOR PLAN - LEVEL 1"}, 4)
    assert ident["number"] == "A-101" and ident["title"] == "FLOOR PLAN"
    assert ident["basis"] == "printed" and ident["confidence"] >= 0.9 and ident["note"] == ""
    assert ident["discipline"] == "architectural" and ident["discipline_basis"] == "sheet number"
    assert ident["levels"] == ["L1"] and ident["sheet_type"] == "plans"
    assert "read" not in ident and inventory.display_label(ident) == "A-101 — FLOOR PLAN"


def test_a_number_from_the_index_position_replaces_a_misread_title_and_keeps_the_read_values():
    facts = {"number": "", "title": "OPERATIONS", "discipline": "", "view_titles": [],
             "number_from_index": {"number": "C2.0", "title": "SITE IMPROVEMENT PLAN", "via": "index_position",
                                   "discipline": "civil", "basis": "the page sits where the drawing index lists this sheet"}}
    ident = inventory.identity(facts, None, 9)
    assert (ident["number"], ident["title"], ident["discipline"]) == ("C2.0", "SITE IMPROVEMENT PLAN", "civil")
    assert ident["basis"] == "index_position" and ident["title_basis"] == "drawing index"
    assert ident["read"] == {"number": "", "title": "OPERATIONS"}
    assert ident["sheet_type"] == "plans"                    # by its title: C2.0 is no NCS "elevations" sheet
    assert ident["confidence"] < inventory.BASIS_CONFIDENCE["printed"]
    assert inventory.display_label(ident) == "C2.0 — SITE IMPROVEMENT PLAN (number from the drawing index)"


def test_the_index_group_decides_a_number_whose_letters_name_another_discipline():
    # "ES" is an electrical level-2 designator; the drawing index lists ESC1 under its civil group
    facts = {"number": "", "title": "", "number_from_index": {"number": "ESC1", "title": "EROSION CONTROL PLAN",
                                                              "via": "index_position", "discipline": "civil"}}
    assert inventory.identity(facts)["discipline"] == "civil"


def test_each_basis_is_named_and_an_older_record_without_via_reads_its_basis_text():
    for text, via in (("its sheet number printed in the title block area (read from the page text)", "title_block"),
                      ("its title matches the drawing index entry's title", "title_match"),
                      ("the page sits where the drawing index lists this sheet", "index_position")):
        ident = inventory.identity({"number_from_index": {"number": "L-101", "title": "PLANTING PLAN", "basis": text}})
        assert ident["basis"] == via and ident["note"] == inventory.BASIS_NOTE[via]
    none = inventory.identity({"title": "OPERATIONS"}, None, 5)
    assert none["basis"] == "none" and none["number"] == "" and none["label"] == "page 5 — OPERATIONS"
    assert inventory.display_label(none) == "page 5 — OPERATIONS (sheet number not read)"


# ── the record ──────────────────────────────────────────────────────────────

def test_the_inventory_writes_facts_resolved_on_every_sheet_with_its_label_and_alias():
    part, pages, info = _set()
    inventory.build(part, pages, info)
    e2 = part.entities["sheet:set.pdf#2"]
    r = e2["facts"]["resolved"]
    assert (r["number"], r["title"], r["discipline"], r["basis"]) == ("C-101", "SITE GRADING PLAN", "civil", "index_position")
    assert r["read"]["title"] == "SITE" and e2["facts"]["title"] == "SITE" and e2["facts"]["number"] == ""   # raw kept
    assert e2["label"] == "C-101 — SITE GRADING PLAN" and canonical("C-101") in e2["facts"]["aliases"]
    a = part.entities["sheet:set.pdf#4"]["facts"]["resolved"]
    assert a["basis"] == "printed" and a["number"] == "A-101" and "read" not in a
    assert all(isinstance(e["facts"].get("resolved"), dict) for e in part.entities.values() if e["kind"] == "sheet")


@pytest.fixture()
def project(tmp_path):
    """A record on disk (index/record.json.gz) built from the fictional set's sheets."""
    part, pages, info = _set()
    inventory.build(part, pages, info)
    d = tmp_path / "proj"
    (d / "index").mkdir(parents=True)
    rec = {"schema": storage.SCHEMA, "key": {"version": storage.RECORD_VERSION}, "state": "ready",
           "entities": part.entities, "links": {}, "conflicts": [], "unresolved": []}
    storage._write(d, rec)
    return d


def test_a_record_built_before_identities_were_stored_computes_them(tmp_path):
    d = tmp_path / "old"
    (d / "index").mkdir(parents=True)
    storage._write(d, {"schema": storage.SCHEMA, "key": {"version": "2026-10-27.c5.0"}, "state": "ready", "links": {},
                       "conflicts": [], "unresolved": [], "entities": {"sheet:a.pdf#7": {
                           "id": "sheet:a.pdf#7", "kind": "sheet", "key": "a.pdf#7", "label": "OPERATIONS",
                           "facts": {"number": "", "title": "OPERATIONS", "discipline_inferred": "civil",
                                     "number_from_index": {"number": "C2.0", "title": "SITE IMPROVEMENT PLAN",
                                                           "basis": "the page sits where the drawing index lists this sheet"}}}}})
    ident = api.sheet_identity("p", "a.pdf#7", project_dir=d)
    assert (ident["number"], ident["discipline"], ident["basis"]) == ("C2.0", "civil", "index_position")


# ── what the model and the UI see ───────────────────────────────────────────

def _rows():
    return [{"sheet_id": "set.pdf", "file": "set.pdf", "page": 1, "sheet_no": "G-001", "title": "COVER SHEET",
             "scale": None, "has_text": True},
            {"sheet_id": "set.pdf#2", "file": "set.pdf", "page": 2, "sheet_no": "", "title": "SITE", "scale": None,
             "has_text": True},
            {"sheet_id": "set.pdf#4", "file": "set.pdf", "page": 4, "sheet_no": "A-101", "title": "FLOOR PLAN",
             "scale": {"label": "1/8\" = 1'-0\""}, "has_text": True}]


@pytest.fixture()
def wired(project, monkeypatch):
    real = api.sheet_identities
    monkeypatch.setattr(api, "sheet_identities", lambda pid, project_dir=None, **kw: real(pid, project_dir=project, **kw))
    import plan_index
    rows = _rows()
    plan_index._resolved_identities("p", rows)
    monkeypatch.setattr(plan_index, "summary", lambda pid, sheets=True: {
        "state": "ready", "pages_indexed": 3, "pages_total": 3, "sheets": [dict(r) for r in rows]})
    return rows


def test_a_title_the_record_corrected_names_the_sheet_though_its_number_was_printed(monkeypatch):
    # flooring trade check 2026-11-21: set 011 read the title block's "Administration" on all 14 sheets; the record
    # resolved AE-102 to its view title, and the Documents tab still said "Administration"
    import plan_index
    ident = {"number": "AE-102", "title": "LEVEL 2 - FLOOR PLAN - FLOOR FINISH", "basis": "printed", "title_basis": "view title",
             "discipline": "architectural", "label": "AE-102 \u2014 LEVEL 2 - FLOOR PLAN - FLOOR FINISH",
             "read": {"number": "AE-102", "title": "Administration"}}
    monkeypatch.setattr(api, "sheet_identities", lambda pid, project_dir=None, **kw: {"set.pdf#8": ident})
    rows = [{"sheet_id": "set.pdf#8", "page": 8, "sheet_no": "AE-102", "title": "Administration"}]
    plan_index._resolved_identities("p", rows)
    assert rows[0]["title"] == "LEVEL 2 - FLOOR PLAN - FLOOR FINISH" and rows[0]["title_read"] == "Administration"
    # a printed title stays the reader's
    monkeypatch.setattr(api, "sheet_identities", lambda pid, project_dir=None, **kw: {"set.pdf#8": {**ident, "title_basis": "printed", "title": "X"}})
    rows = [{"sheet_id": "set.pdf#8", "page": 8, "sheet_no": "AE-102", "title": "FLOOR FINISH PLAN"}]
    plan_index._resolved_identities("p", rows)
    assert rows[0]["title"] == "FLOOR FINISH PLAN"


def test_a_revision_question_groups_the_sheets_past_their_issue_by_revision():
    """Round 5, 2026-10-28: "which sheets got revised after the permit set" listed every sheet with revision null, and
    the reply missed a sheet whose rev 1 had another purpose and date. Each sheet carries its title block's latest
    revision; a revision question gets the groups (number, purpose, date) and the sheets still at issue."""
    from project_record import answers
    rows = [{"sheet": "A-101", "revision": answers._sheet_revision({"issue_revision": {"rev": "1", "purpose": "PERMIT REVISIONS", "date": "2026-08-19"}})},
            {"sheet": "E-101", "revision": answers._sheet_revision({"issue": {"latest_revision": {"rev": "1", "purpose": "PERMIT COMMENTS", "date": "2026-07-06"}}})},
            {"sheet": "M-101", "revision": answers._sheet_revision({"issue": {"latest": {"rev": "0", "purpose": "PERMIT SET"}}})}]
    got = answers._revision_groups(rows)
    assert [(g["purpose"], g["sheets"]) for g in got["revised"]] == [("PERMIT COMMENTS", ["E-101"]), ("PERMIT REVISIONS", ["A-101"])]
    assert got["at_issue"] == ["M-101"] and got["revised_count"] == 2
    assert answers._REVISION_ASK.search("which sheets got revised after the permit set?")
    assert not answers._REVISION_ASK.search("which sheets show the roof plan?")


def test_a_sheet_and_its_drawing_index_entry_naming_different_zones_is_a_conflict_stated():
    """Round 6, 2026-10-28: S1.3A prints ROOF FRAMING PLAN - ZONE 'A' while the index lists it as Zone 'B'."""
    from project_record import answers
    assert answers._qualifier_conflict("ROOF FLOOR FRAMING PLAN - ZONE 'A'", "Roof Framing Plan - Zone 'B'") == ("zone", "A", "B")
    assert answers._qualifier_conflict("SECOND FLOOR PLAN", "Second Floor Plan") is None
    assert answers._qualifier_conflict("FIRST FLOOR PLAN", "SECOND FLOOR PLAN")[0] == "floor"


def test_a_question_naming_a_sheet_number_is_about_the_sheet_not_a_mark_inside_it(monkeypatch):
    from agent_v2 import record
    monkeypatch.setattr(record, "_is_sheet_not_entity", lambda pid, tok: tok == "S1.3A")
    monkeypatch.setattr(record, "scheduled_mark", lambda pid, text, c: "S1")
    got = record.classify("S1.3A - is that the zone A or zone B roof framing?", [], project_id="p")
    assert got["op"] == "sheet_facts"


def test_a_one_page_files_canvas_id_is_not_cut_to_the_records_key(monkeypatch):
    """The record keys a one-page file "plan.pdf"; the canvas keys it "plan.pdf#1". The canvas id stays (export_dxf
    answered "unknown sheet 'plan.pdf'" for "plan.pdf#1", found driving the MCP server 2026-11-20)."""
    import agent_tools
    from project_record import api as record_api
    monkeypatch.setattr(record_api, "sheet_identities", lambda pid, **kw: {"plan.pdf": {"number": "A-101"}})
    monkeypatch.setattr(record_api, "sheet_ref", lambda pid, text, **kw: "plan.pdf")
    args = {"sheet": "plan.pdf#1", "sheet_ids": ["plan.pdf#1", "A-101"]}
    agent_tools._sheet_refs("p", args)
    assert args == {"sheet": "plan.pdf#1", "sheet_ids": ["plan.pdf#1", "plan.pdf"]}
