"""Project information read off the plans (title_block.py). owner 2026-10-20: "people can input the project info if
they want or they can have ai do it/ wouldnt the indexer do this??". All names, addresses and dates here are fictional."""
import json

import pdf_fixtures as fitz
import pytest

import store
import title_block


def _cover(path, lines):
    doc = fitz.open()
    page = doc.new_page(width=1224, height=792)
    for (x, y), text in lines:
        page.insert_text((x, y), text, fontsize=8)
    doc.save(path)
    doc.close()


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1" / "source").mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Sample Clinic"}))
    _cover(tmp_path / "p1" / "source" / "set.pdf", [
        ((80, 60), "ARCHITECTURAL SITE PLAN"),                         # a heading, not the ARCHITECT label
        ((80, 80), "OWNER'S SIGNAGE VENDOR SHALL PROVIDE ALL SIGNS."),  # a sentence, not the OWNER label
        ((900, 600), "ARCHITECT:"), ((900, 612), "SAMPLE DESIGN STUDIO"),
        ((900, 640), "OWNER"), ((900, 652), "STRUCTURAL ENGINEER"), ((900, 664), "SAMPLE HOLDINGS LLC"),
        ((900, 690), "PROJECT ADDRESS: 300 CENTER AVE, SPRINGFIELD, IL 62701"),
        ((900, 720), "ISSUE DATE"), ((980, 720), "06/26/2026"),
        ((80, 700), "ADDRESS: 12 OFFICE PARK DR, ELSEWHERE, OH 45202"),  # a bare ADDRESS: a candidate only
    ])
    return tmp_path


def test_labeled_title_block_fields_are_read_with_their_sheet(project):
    got = title_block.for_project(project / "p1")
    assert got["architect"]["value"] == "SAMPLE DESIGN STUDIO" and got["architect"]["strong"]
    assert got["building_owner"]["value"] == "SAMPLE HOLDINGS LLC"            # the discipline line under OWNER is skipped
    assert got["address"]["value"] == "300 CENTER AVE, SPRINGFIELD, IL 62701" and got["address"]["strong"]
    assert got["plan_date"]["value"] == "06/26/2026" and got["plan_date"]["sheet"] == "set.pdf#1"


def test_fill_writes_only_empty_fields_and_never_a_weak_read(project):
    store.update_project("p1", architect="Typed Architect")
    out = title_block.fill("p1")
    assert out["filled"] == ["address", "building_owner", "plan_date"]
    rec = store.get_project("p1")
    assert rec["architect"] == "Typed Architect"                           # a typed value wins
    assert rec["address"] == "300 CENTER AVE, SPRINGFIELD, IL 62701"
    assert rec["project_info_source"]["plan_date"]["sheet"] == "set.pdf#1"
    assert title_block.fill("p1")["filled"] == []                          # idempotent


def test_a_bare_address_is_a_candidate_only(project):
    _cover(project / "p1" / "source" / "set.pdf", [((80, 700), "ADDRESS: 12 OFFICE PARK DR, ELSEWHERE, OH 45202")])
    got = title_block.for_project(project / "p1")
    assert got["address"]["strong"] is False
    assert title_block.fill("p1")["filled"] == [] and not store.get_project("p1").get("address")
