"""served_reading: plan text comes from the Plan Indexer's query routes on the job that indexed the file, once per
page and question, and every failure is said (not indexed, expired, offline, locked), never answered as an empty page.
The app never imports the stand-in. Fictional fixtures."""
import ast
import hashlib
import json
from pathlib import Path

import httpx
import pytest

import kentucky_ai
import plan_indexer_client as pic
import served_reading as sr

PDF = b"%PDF-1.4 fictional served plan"
SHA = hashlib.sha256(PDF).hexdigest()


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(sr, "STANDIN", None)            # the real client, not the test stand-in
    sr._MEM.clear()
    sr._NOT_INDEXED.clear()
    d = tmp_path / "p1"
    (d / "source").mkdir(parents=True)
    (d / "source" / "set.pdf").write_bytes(PDF)
    (d / "project.json").write_text(json.dumps({"source_files": [{"name": "set.pdf", "sha256": SHA}]}))
    led = pic.ledger(d)
    led["sets"] = {"k": {"state": "ready", "uid": "job_7"}}
    pic._save_ledger(d, led)
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    return d


def _service(calls, status=200, reply=None):
    def call(feature, method, path, json_body=None, **k):
        calls.append((method, path, json_body))
        req = httpx.Request(method, "https://ka.example.test/api/ka" + path)
        return httpx.Response(status, json=reply if reply is not None else
                              {"results": [[{"text": "OFFICE", "bbox": [.1, .1, .2, .12]}]]}, request=req)
    return call


def test_a_page_query_goes_to_the_indexing_job_once(project, monkeypatch):
    calls = []
    monkeypatch.setattr(kentucky_ai, "call", _service(calls))
    path = project / "source" / "set.pdf"
    assert sr.native_words(path, 1) == [{"text": "OFFICE", "bbox": [.1, .1, .2, .12]}]
    assert calls == [("POST", "/v1/indexer/jobs/job_7/query/page-text",
                      {"sha256": SHA, "page": 2, "sheet_id": "set.pdf#2", "calls": [{"fn": "native_words"}]})]
    sr._MEM.clear()
    assert sr.native_words(path, 1)[0]["text"] == "OFFICE"        # kept on disk: not asked again
    assert len(calls) == 1


@pytest.mark.parametrize("status, says", [(402, "has not indexed"), (404, "expired"), (410, "expired"), (500, "answered 500")])
def test_a_failed_query_is_said(project, monkeypatch, status, says):
    monkeypatch.setattr(kentucky_ai, "call", _service([], status, {"detail": "x"}))
    with pytest.raises(kentucky_ai.PaidServiceError, match=says):
        sr.native_words(project / "source" / "set.pdf", 0)
    if status in (404, 410):     # a job the platform does not know (404) is as gone as an expired one: never asked again
        assert [v["state"] for v in pic.ledger(project)["sets"].values()] == ["expired"]


def test_offline_says_kentucky_ai_cannot_be_reached(project, monkeypatch):
    def offline(*a, **k):
        raise kentucky_ai.PaidServiceError("connection refused")
    monkeypatch.setattr(kentucky_ai, "call", offline)
    with pytest.raises(kentucky_ai.PaidServiceError, match="could not be reached"):
        sr.extract_sheet_text(project / "source" / "set.pdf", 0)


def test_not_indexed_and_locked_are_said(project, monkeypatch):
    led = pic.ledger(project)
    led["sets"] = {}
    pic._save_ledger(project, led)
    monkeypatch.setattr(kentucky_ai, "call", _service([]))
    with pytest.raises(sr.NotIndexed, match="not indexed yet"):
        sr.find_tags(project / "source" / "set.pdf", 0, ["D1"])
    monkeypatch.setattr(kentucky_ai, "require",
                        lambda f: (_ for _ in ()).throw(kentucky_ai.PaidFeatureLocked(f, signed_in=False)))
    with pytest.raises(kentucky_ai.PaidFeatureLocked):
        sr.native_words(project / "source" / "set.pdf", 0)


def test_page_blocks_come_from_the_result_and_are_fetched_once_when_missing(project, monkeypatch):
    calls = []

    def call(feature, method, path, **k):
        calls.append(path)
        req = httpx.Request(method, "https://ka.example.test/api/ka" + path)
        return httpx.Response(200, json={"schema": "kentucky.indexer.result.v1", "drawings": {"page_blocks": {
            SHA: [[[10, 10, 90, 20, "GENERAL NOTES\n", 0, 0]], [[5, 5, 50, 9, "ROOF PLAN\n", 0, 0]]]}}}, request=req)
    monkeypatch.setattr(kentucky_ai, "call", call)
    path = project / "source" / "set.pdf"
    assert sr.plain_text(path, 1) == "ROOF PLAN\n" and sr.page_count(path) == 2
    assert calls == ["/v1/indexer/jobs/job_7/result"]


def test_the_canvas_reads_its_words_from_the_plan_indexer(tmp_path, monkeypatch):
    """/canvas/sheet-words: the room engine's placed words come from the served sheet_words (the stand-in in tests),
    in page fractions; the browser never reads the PDF text."""
    import pdf_fixtures as fitz
    import store
    from fastapi.testclient import TestClient
    import main
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    pid = store.create_project("Words", "", "", "")["id"]
    doc = fitz.open()
    doc.new_page(width=1000, height=500).insert_text((100, 100), "OFFICE 104", fontsize=10)
    (tmp_path / pid / "source").mkdir(exist_ok=True)
    doc.save(tmp_path / pid / "source" / "set.pdf")
    r = TestClient(main.app).get(f"/api/projects/{pid}/canvas/sheet-words", params={"sheet": "set.pdf"})
    assert r.status_code == 200, r.text
    words = r.json()["words"]
    assert [w["str"] for w in words] == ["OFFICE", "104"] and 0.09 < words[0]["x0"] < 0.11 and words[0]["y1"] < 0.21


def test_placed_walls_come_from_the_stored_result_by_1_based_page(project, monkeypatch):
    """open_area's walls: the result's drawings.walls[sha] as store_result keeps it (index/wall_reader/<sha>.v<N>.json,
    page keys 1-based, newest version); a skipped page and a file the service read no walls on are no read."""
    calls = []
    monkeypatch.setattr(kentucky_ai, "call", _service(calls))
    path = project / "source" / "set.pdf"
    folder = project / "index" / "wall_reader"
    folder.mkdir(parents=True)
    run = {"p_norm": [.1, .2], "q_norm": [.5, .2], "thickness_in": 6, "openings": []}
    (folder / f"{SHA}.v3.json").write_text(json.dumps({"version": 3, "pages": {"1": {"runs": []}}}))
    (folder / f"{SHA}.v21.json").write_text(json.dumps({"version": 21, "pages": {
        "2": {"runs": [run], "fpp": 0.0556, "page_pt": [1000, 500]}, "3": {"skipped": "400000 drawing items"}}}))
    assert sr.placed(path, 1, "walls")["runs"] == [run]          # page index 1 is the result's page "2"
    assert sr.placed(path, 2, "walls") is None and sr.placed(path, 0, "walls") is None
    assert calls == []                                             # stored: nothing asked

    def result(feature, method, p, **k):
        calls.append(p)
        return httpx.Response(200, json={"schema": "kentucky.indexer.result.v1", "drawings": {}},
                              request=httpx.Request(method, "https://ka.example.test/api/ka" + p))
    monkeypatch.setattr(kentucky_ai, "call", result)
    assert sr.placed(path, 0, "doors") is None                    # no floor-plan sheet: the service read no doors
    assert calls == ["/v1/indexer/jobs/job_7/result"]


def test_a_page_the_job_did_not_index_is_asked_once(project, monkeypatch):
    """402 page_not_indexed is said as NotIndexed (never "locked"), remembered per (job, file, page): every other reader
    of that page is answered here, without a request (2026-12: a 402 storm, page after page)."""
    sr._NOT_INDEXED.clear()
    calls = []
    monkeypatch.setattr(kentucky_ai, "call", _service(calls, 402, {"error": {"code": "page_not_indexed", "message": "x"}}))
    path = project / "source" / "set.pdf"
    for read in (lambda: sr.native_words(path, 3), lambda: sr.sheet_words(path, 3), lambda: sr.extract_sheet_text(path, 3)):
        with pytest.raises(sr.NotIndexed, match="has not indexed set.pdf#4"):
            read()
    assert len(calls) == 1
    monkeypatch.setattr(kentucky_ai, "call", _service(calls))
    assert sr.native_words(path, 0)[0]["text"] == "OFFICE"          # another page still asks
    assert len(calls) == 2


def test_a_money_refusal_on_a_query_is_said_as_locked_with_its_code(project, monkeypatch):
    """A spending-limit or card refusal is the platform's (PaidFeatureLocked with its code), not "not indexed"."""
    kentucky_ai.clear_refusals()
    monkeypatch.setattr(kentucky_ai, "call", _service([], 402, {"error": {"code": "payment_required", "message": "Your card was declined."}}))
    with pytest.raises(kentucky_ai.PaidFeatureLocked) as e:
        sr.native_words(project / "source" / "set.pdf", 0)
    assert e.value.code == "payment_required" and "declined" in e.value.message
    assert kentucky_ai._REFUSED.get("plan_indexer")
    kentucky_ai.clear_refusals()
