"""A Scope-tab citation ("demo-arch.pdf p.2") opens the canvas framed on where the
tag is DEFINED: its finish-schedule row or legend line on the cited page
(doc_locate.locate_scope_item, served on GET /provenance as ``location``).

Pinned here, on a real (fictional) PDF read through the same text layer the
canvas and find_text use:
- a schedule row frames the whole row (tag cell through its product/color cells),
  never the neighbouring LVT-10 row;
- a legend line that carries the tag and its description frames that line;
- a tag with no row or legend on the cited page falls back to the tag's own text;
- nothing on the page = sheet only (the page still opens, no box); no file = nothing;
- a cited page that never shows the tag (a subset page index) finds the row elsewhere.
"""
import pytest
from fastapi.testclient import TestClient

import config
import main
import pdf_fixtures as fitz
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.doc_locate import Locator, locate_scope_item
from modules.estimator_guide.model import (
    FinishScheduleRow, FlooringType, ProductRef, ScopeItem, SourceInput, WorksheetModel,
)

PDF = "demo-arch.pdf"


def _make_pdf(path):
    doc = fitz.open()
    plan = doc.new_page(width=792, height=612)                  # p.1 — floor plan, tags in rooms
    for x, room, tag in ((100, "LOBBY 101", "LVT-1"), (300, "CORRIDOR 102", "LVT-1"), (500, "OFFICE 103", "CPT-1")):
        plan.insert_text(fitz.Point(x, 200), room, fontsize=9)
        plan.insert_text(fitz.Point(x, 230), tag, fontsize=9)
    sched = doc.new_page(width=792, height=612)                 # p.2 — finish schedule
    sched.insert_text(fitz.Point(60, 60), "FINISH SCHEDULE", fontsize=12)
    for y, cells in ((100, ("LVT-1", "LUXURY VINYL TILE", "ACME FLOORS", "OAK GROVE 2240", "NATURAL")),
                     (130, ("LVT-10", "LUXURY VINYL PLANK", "ACME FLOORS", "MESA 7710", "ASH"))):
        for x, t in zip((60, 140, 300, 420, 540), cells):
            sched.insert_text(fitz.Point(x, y), t, fontsize=9)
    legend = doc.new_page(width=792, height=612)                # p.3 — finish legend
    legend.insert_text(fitz.Point(60, 60), "FINISH LEGEND", fontsize=12)
    legend.insert_text(fitz.Point(60, 100), "RB-1 RUBBER BASE 4 IN. COVE, BASECO", fontsize=9)
    legend.insert_text(fitz.Point(60, 116), "TR-1 TRANSITION STRIP, ANODIZED ALUMINUM", fontsize=9)   # "IN" is no match
    doc.save(str(path))


def _model():
    m = WorksheetModel(project_id="p1", project_name="Demo Clinic")
    m.source_inputs = [SourceInput(path=PDF)]
    m.finish_schedule = [FinishScheduleRow(id="FS-LVT-1", tag="LVT-1", description="LUXURY VINYL TILE",
                                           manufacturer="ACME FLOORS", product="OAK GROVE 2240", color="NATURAL",
                                           source_sheet="A-601 Finish Schedule", source_page=2, source_file=PDF)]
    m.products = [ProductRef(id="P-RB", role="base", finish_tag="RB-1", name="RUBBER BASE 4 IN. COVE",
                             manufacturer="BASECO", source_sheet="A-101 Finish Legend")]
    return m


def _si(tag, page, file=PDF):
    return ScopeItem(id=f"SI-{tag}", finish_tag=tag, flooring_type=FlooringType.lvt,
                     source_file=file, source_page=page)


@pytest.fixture
def loc(tmp_path):
    _make_pdf(tmp_path / PDF)
    return Locator(tmp_path, [PDF])


def test_schedule_row_on_the_cited_page_frames_the_row(loc):
    r = locate_scope_item(loc, _model(), _si("LVT-1", 2))
    assert r["kind"] == "schedule" and r["sheet_id"] == f"{PDF}#2"
    x0, y0, x1, y1 = r["bbox_norm"]
    assert x0 < 0.08 and x1 > 0.6                      # tag cell through the product / color cells
    assert y1 < 0.19                                   # this row only — LVT-10's row starts at ~0.197
    assert len(r["highlights"]) >= 3


def test_legend_line_on_the_cited_page(loc):
    r = locate_scope_item(loc, _model(), _si("RB-1", 3))
    assert r["kind"] == "legend" and r["sheet_id"] == f"{PDF}#3"
    x0, y0, x1, y1 = r["bbox_norm"]
    assert x0 < 0.08 and x1 > 0.29 and y0 > 0.13 and y1 < 0.18   # the whole legend line, not the title


def test_bare_tag_falls_back_to_its_text_on_the_cited_page(loc):
    r = locate_scope_item(loc, _model(), _si("CPT-1", 1))
    assert r["kind"] == "tag" and r["sheet_id"] == PDF   # page 1 is the bare file name
    assert len(r["highlights"]) == 1
    x0, y0, x1, y1 = r["bbox_norm"]
    assert 0.6 < x0 < 0.65 and 0.35 < y0 < 0.38


def test_not_found_opens_the_page_without_a_box(loc):
    assert locate_scope_item(loc, _model(), _si("WC-9", 2)) == {"sheet_id": f"{PDF}#2", "kind": "sheet"}
    assert locate_scope_item(loc, _model(), _si("WC-9", 9)) == {}          # no such page
    assert locate_scope_item(loc, _model(), _si("WC-9", 2, file="")) == {}  # nothing cited
    assert locate_scope_item(loc, _model(), _si("WC-9", 2, file="other.pdf")) == {}
    assert locate_scope_item(loc, _model(), _si("WC-9", 1, file=f"{PDF}, b.pdf")) == {}   # no one page cited


def test_a_page_without_the_tag_finds_the_row_elsewhere(loc):
    # the legend page never shows LVT-1: its stated page is a subset index
    r = locate_scope_item(loc, _model(), _si("LVT-1", 3))
    assert r["kind"] == "schedule" and r["sheet_id"] == f"{PDF}#2"
    assert r["bbox_norm"][2] > 0.6 and r["bbox_norm"][3] < 0.19     # the whole row, as on its own page
    # a canvas item traced across two plansets cites no one page: same search
    r = locate_scope_item(loc, _model(), _si("LVT-1", 1, file=f"{PDF}, b.pdf"))
    assert r["kind"] == "schedule" and r["sheet_id"] == f"{PDF}#2"


def test_a_tag_on_the_cited_page_is_never_traded_for_another_page(loc):
    # the plan page shows LVT-1 in two rooms: the page wins, with every occurrence painted
    r = locate_scope_item(loc, _model(), _si("LVT-1", 1))
    assert r["kind"] == "tag" and r["sheet_id"] == PDF and len(r["highlights"]) == 2


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    return TestClient(main.app)


def test_provenance_serves_the_location(client):
    pid = client.post("/api/projects", json={"name": "Demo Clinic scope locate"}).json()["id"]
    src = store.PROJECTS_DIR / pid / "source"
    src.mkdir(parents=True, exist_ok=True)
    _make_pdf(src / PDF)
    m = _model()
    m.project_id = pid
    m.scope_items = [_si("LVT-1", 2), _si("WC-9", 2), _si("CPT-2", None, file="")]
    pipeline.save_model(pid, m)
    got = client.get(f"/api/projects/{pid}/provenance", params={"scope_item": "SI-LVT-1"}).json()
    assert got["location"]["kind"] == "schedule" and got["location"]["sheet_id"] == f"{PDF}#2"
    got = client.get(f"/api/projects/{pid}/provenance", params={"scope_item": "SI-WC-9"}).json()
    assert got["location"] == {"sheet_id": f"{PDF}#2", "kind": "sheet"}
    got = client.get(f"/api/projects/{pid}/provenance", params={"scope_item": "SI-CPT-2"}).json()
    assert got["location"] is None
