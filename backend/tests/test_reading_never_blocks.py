"""Reading never blocks working (time-to-value 2026-12-15). A new 40-sheet set was viewable at 30 s, but its scale chip,
its schedule offers and its door counts only came once the whole set was read (113 s), so the scale was set at 202 s.

A scale the person sets while the set is read stays theirs when the read lands. (The free reader's page-by-page read
that came with this was taken out again: no app-side improvement of the free path that stands in for the Plan Indexer.)"""

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import kentucky_ai
import main
import os_reading
import plan_reading
import store

QUARTER, EIGHTH = '1/4" = 1\'-0"', '1/8" = 1\'-0"'


def _set(path, pages=7):
    """A fictional set: every page prints its sheet number; the odd pages (1, 3, 5, 7) print 1/4" = 1'-0"."""
    doc = fitz.open()
    for i in range(pages):
        p = doc.new_page(width=1224, height=792)
        p.insert_text((1080, 760), f"A-10{i + 1}", fontsize=18)
        if i % 2 == 0:
            p.insert_text((1000, 735), 'SCALE: 1/4" = 1\'-0"', fontsize=8)
        p.insert_text((200, 300), "OFFICE", fontsize=8)
    doc.save(path)
    return path


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "0")
    monkeypatch.setattr(kentucky_ai, "me", lambda force=False: {"signed_in": False, "account": None,
        "features": {n: False for n in kentucky_ai.FEATURES}, "teams": None, "error": None})
    plan_reading.forget()
    c = TestClient(main.app)
    c.pid = store.create_project("Reading never blocks", "", "", "")["id"]
    with open(_set(tmp_path / "set-src.pdf"), "rb") as fh:
        assert c.post(f"/api/projects/{c.pid}/upload", files={"files": ("set.pdf", fh, "application/pdf")}).status_code == 200
    return c


def _rows(client):
    return {r["sheet_id"]: r for r in client.get(f"/api/projects/{client.pid}/plan-index").json()["sheets"]}


@pytest.mark.plan_reading_locked
def test_a_read_that_lands_later_leaves_the_scale_a_person_set_alone(client):
    """The person picks 1/8" on a sheet that prints 1/4" while the set is still read. When the read lands (the free
    reader's, then a Plan Indexer result with its scale reads) nothing replaces it: the printed scale is only offered,
    an agent's verified read keeps off it, and the sheet list shows the person's scale."""
    pid = client.pid
    origin = {"actor": "human", "via": "standard_select", "confirmed": True, "selected_label": EIGHTH, "units_per_px": 1 / 18}
    main._set_sheet_scale(pid, "set.pdf#3", 1 / 18, origin)
    before = next(s for s in main._read_annotations(pid)["sheets"] if s["sheet_id"] == "set.pdf#3")
    # the free reader's read lands
    f = os_reading.files(pid)[0]
    os_reading.file_pages(pid, f)
    # a Plan Indexer result lands later with its scale reads (the printed 1/4" on page 3)
    import plan_indexer_client
    import scale_labels
    plan_indexer_client.store_result(pid, store.PROJECTS_DIR / pid, {"drawings": {"scale_reads": {"reads": {
        "set.pdf#3": {"label": QUARTER, "printed": True, "verified": True, "source": "plan"}}}}})
    # an agent's takeoff asks for the sheet's verified scale: the person's scale is kept, nothing is set
    assert main.ensure_verified_scale(pid, "set.pdf#3") is None
    assert main.set_verified_scale(pid, "set.pdf#3", {"label": QUARTER, "printed": True, "verified": True, "source": "plan"}) is None
    after = next(s for s in main._read_annotations(pid)["sheets"] if s["sheet_id"] == "set.pdf#3")
    assert after["units_per_px"] == before["units_per_px"] == 1 / 18
    assert after["scale_origin"] == before["scale_origin"]
    # the printed scale is still offered (the chip's mismatch note), never applied
    offer = client.get(f"/api/projects/{pid}/canvas/plan-scale", params={"sheet_id": "set.pdf#3"}).json()["suggestion"]
    assert offer["label"] == QUARTER
    assert next(s for s in main._read_annotations(pid)["sheets"] if s["sheet_id"] == "set.pdf#3")["units_per_px"] == 1 / 18
    row = _rows(client)["set.pdf#3"]
    assert row["scale"]["label"] == EIGHTH and row["scale"]["set_by"] == "hand"
