"""The Plan Indexer's early result (owner 2026-12-11: plans read at ~25 s, not ~70 s): once the platform says a running job
has one (early_result_available), the app fetches it ONCE (GET .../result?part=early), stores the sheets (pages, graph,
titles, scales, legends) so the set reads "ready" with "search": "indexing", and keeps polling for the final result, which
it stores whole (search index, OCR words, record). Search and the Assistant say "still indexing for search" meanwhile. A
platform without it never says so, and the job runs exactly as before."""
import gzip
import hashlib
import json

import httpx
import pytest

import kentucky_ai
import plan_index
import plan_indexer_client as pic
import store
from test_ka_account import _sign_in, client, platform  # noqa: F401  (the fake platform + a signed-in local app)
from test_plan_indexer_client import RESULT, SHA, Service, project  # noqa: F401

EARLY = {"schema": pic.RESULT_SCHEMA, "schema_version": "1.2", "early": {"parts": ["drawings.pages"], "final_follows": True},
         "drawings": {k: RESULT["drawings"][k] for k in ("pages", "graph", "sheet_index", "scale_reads", "legends")}}
FINAL = {**RESULT, "search_index": {"engine": "sqlite-fts5", "units": [
    {"sheet_id": "A101.pdf", "text": "FIRST FLOOR PLAN", "kind": "sheet text"}], "searched": ["1 sheet"], "not_searched": []}}


@pytest.fixture(autouse=True)
def _the_real_client(monkeypatch):
    monkeypatch.setattr(pic, "STANDIN", None)
    monkeypatch.setattr(pic, "REFRESH_STANDIN", None)
    monkeypatch.setattr(pic, "SPEC_STANDIN", None)
    monkeypatch.setattr(pic.time, "sleep", lambda s: None)
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)


class EarlyService(Service):
    """A platform job that reads its drawings on the 2nd poll (early result offered), builds its search index for two more
    polls, then is done. ``during`` runs on each poll after the early one: what the app shows while search finishes."""

    def __init__(self, offer=True, early_body=EARLY, end="done", during=None):
        super().__init__()
        self.offer, self.early_body, self.end, self.during = offer, early_body, end, during
        self.polls = 0

    def __call__(self, feature, method, path, json_body=None, content=None, headers=None, timeout=None, files=None,
                 data=None, passthrough=()):
        req = httpx.Request(method, "https://ka.example.test/api/ka" + path)
        if path == "/v1/indexer/jobs/job_1":
            self.calls.append((method, path))
            self.polls += 1
            if self.polls >= 3 and self.during:
                self.during()
            if self.polls >= 5:
                body = {"id": "job_1", "object": "index_job", "state": self.end,
                        **({"error": {"code": "indexing_failed", "message": "The indexer could not read these files."}}
                           if self.end == "failed" else {})}
            else:
                body = {"id": "job_1", "object": "index_job", "state": "running",
                        "progress": {"stage": "search_index" if self.polls >= 2 else "drawings"},
                        "early_result_available": bool(self.offer and self.polls >= 2)}
            return httpx.Response(200, json=body, request=req)
        if path == "/v1/indexer/jobs/job_1/result?part=early":
            self.calls.append((method, path))
            if self.early_body is None:
                return httpx.Response(409, json={"error": {"code": "early_not_available"}}, request=req)
            return httpx.Response(200, json=self.early_body, request=req)
        if path == "/v1/indexer/jobs/job_1/result":
            self.calls.append((method, path))
            return httpx.Response(200, json=FINAL, request=req)
        return super().__call__(feature, method, path, json_body, content, headers, timeout, files, data, passthrough)


def _early_calls(svc):
    return [c for c in svc.calls if c[1].endswith("?part=early")]


def test_the_sheets_are_stored_at_the_early_result_and_the_search_index_at_the_final(project, monkeypatch):
    d, files = project
    seen = []

    def during():
        from project_record import storage
        seen.append({"status": pic.status(d, files), "search": pic.search_state(d),
                     "pages": plan_index._pages_for(d, SHA), "graph": (d / "index" / "g.json.gz").exists(),
                     "record": storage.load(d), "units": (d / "index" / "search_index.json.gz").exists()})
    svc = EarlyService(during=during)
    monkeypatch.setattr(kentucky_ai, "call", svc)
    st = {"progress": {"stage": "indexer"}}
    graph = pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz", context={"st": st})
    assert graph["rooms"] == [{"number": "101"}]
    assert len(_early_calls(svc)) == 1                       # fetched once, not on every poll
    early = seen[0]
    assert early["status"]["state"] == "pending" and early["status"]["sheets_ready"] is True
    assert early["status"]["search"] == "indexing" and early["search"] == "indexing"
    assert early["pages"] and early["pages"][0]["sheet_no"] == "A101" and early["graph"]
    assert not early["record"] and not early["units"]       # those come with the final result
    assert st["progress"]["step"] == "search_index"
    # the final result: stored whole, the set ready, search no longer pending
    after = pic.status(d, files)
    assert after["state"] == "ready" and "sheets_ready" not in after and pic.search_state(d) == ""
    from project_record import storage
    assert storage.load(d)["state"] == "ready"
    assert json.loads(gzip.decompress((d / "index" / "search_index.json.gz").read_bytes()))["units"][0]["text"] == "FIRST FLOOR PLAN"


@pytest.mark.parametrize("offer, early_body", [(False, EARLY), (True, None), (True, RESULT)])
def test_without_an_early_result_the_job_runs_as_before(project, monkeypatch, offer, early_body):
    # no offer (an older platform), an offer whose fetch answers 409, or a platform that ignored ?part and sent a full
    # result: nothing is stored early, and the final result is stored as before
    d, files = project
    seen = []
    svc = EarlyService(offer=offer, early_body=early_body, during=lambda: seen.append(
        (pic.status(d, files), plan_index._pages_for(d, SHA))))
    monkeypatch.setattr(kentucky_ai, "call", svc)
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz")["rooms"]
    assert all(s["state"] == "pending" and "sheets_ready" not in s and pages is None for s, pages in seen)
    assert len(_early_calls(svc)) == (0 if not offer else 3)   # asked on each of the 3 polls that offer it: never stored
    assert pic.status(d, files)["state"] == "ready" and pic.search_state(d) == ""


def test_a_job_that_fails_after_its_early_result_keeps_the_sheets_and_says_search_is_unavailable(project, monkeypatch):
    d, files = project
    monkeypatch.setattr(kentucky_ai, "call", EarlyService(end="failed"))
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz") is None
    assert pic.status(d, files)["state"] == "error"
    assert plan_index._pages_for(d, SHA)                     # what was read stays on screen
    assert pic.search_state(d) == "unavailable"


def test_a_resumed_pass_does_not_fetch_the_early_result_again(project, monkeypatch):
    d, files = project
    svc = EarlyService()
    monkeypatch.setattr(kentucky_ai, "call", svc)
    # a pass that stored the early result and then stopped (an app restart): the ledger says so, the pages are stored
    pic.store_result("p1", d, EARLY, graph_path=d / "index" / "g.json.gz", index_version=1)
    led = pic.ledger(d)
    led["sets"] = {pic.set_key(files): {"state": "pending", "uid": "job_1", "at": 1.0, "early": {"uid": "job_1", "at": 1.0}}}
    pic._save_ledger(d, led)
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz")["rooms"]
    assert _early_calls(svc) == [] and pic.status(d, files)["state"] == "ready"


# ── the summary the canvas reads, and the search that must not claim a full index ──────────────────────────────

PDF = b"%PDF-1.4 fictional early set"
FILES = [{"name": "EARLY-SET.pdf", "sha256": hashlib.sha256(PDF).hexdigest()}]


@pytest.fixture
def app_project(platform, client, monkeypatch):  # noqa: F811
    assert _sign_in(client, platform).status_code == 200
    pid = client.post("/api/projects", json={"name": "Fictional early read"}).json()["id"]
    d = store.PROJECTS_DIR / pid
    (d / "source").mkdir(parents=True, exist_ok=True)
    (d / "source" / FILES[0]["name"]).write_bytes(PDF)
    monkeypatch.setattr(plan_index, "plan_files", lambda project_dir, record: [dict(f) for f in FILES])
    monkeypatch.setattr(plan_index, "schedule", lambda project_id, *a, **k: True)
    sha = FILES[0]["sha256"]
    early = {"schema": pic.RESULT_SCHEMA, "early": {"final_follows": True}, "drawings": {
        "pages": {sha: {"pages": [{"page": 1, "w": 1224, "h": 792, "has_text": True, "sheet_no": "A101", "lines": []}]}},
        "graph": {"graph": {"tables": [{"kind": "room_finish"}], "rooms": []}},
        "sheet_index": {sha: [{"page": 1, "sheet_no": "A101", "title": "FIRST FLOOR PLAN"}]}}}
    pic.store_result(pid, d, early, graph_path=plan_index._graph_path(d), index_version=plan_index.INDEX_VERSION)
    return pid, d


def _ledger(d, **entry):
    led = pic.ledger(d)
    led["sets"] = {pic.set_key(FILES): {"state": "pending", "uid": "job_9", "at": 1.0, **entry}}
    pic._save_ledger(d, led)


def test_the_summary_reads_ready_with_search_still_finishing(client, app_project):  # noqa: F811
    pid, d = app_project
    _ledger(d, early={"uid": "job_9", "at": 1.0})
    got = client.get(f"/api/projects/{pid}/plan-index?sheets=true").json()
    assert got["state"] == "ready" and got["search"] == "indexing"
    assert got["sheets"][0]["sheet_no"] == "A101" and got["sheets"][0]["title"] == "FIRST FLOOR PLAN"
    assert got["indexer"]["sheets_ready"] is True


def test_without_the_early_mark_a_pending_job_still_reads_as_reading(client, app_project):  # noqa: F811
    pid, d = app_project
    _ledger(d)
    got = client.get(f"/api/projects/{pid}/plan-index?sheets=false").json()
    assert got["state"] in ("indexing", "stale") and "search" not in got


def test_search_says_still_indexing_rather_than_not_found(client, app_project):  # noqa: F811
    pid, d = app_project
    _ledger(d, early={"uid": "job_9", "at": 1.0})
    from agent_v2 import retrieval
    got = retrieval.search(pid, {"text": "carpet tile CPT-2", "words": ["carpet"], "common": [], "aliases": {}},
                           project_dir=d, rec={})
    assert got["partial"] is True and got["still_indexing"] == "indexing"
    assert got["not_searched"][0].startswith("the plan set's search index: still indexing for search")
    if not got["passages"]:
        assert got["say"].startswith("still indexing for search")
    import plan_search
    assert plan_search.search_plan_set(d, {}, "A101").get("still_indexing") is True
    # the final result in: said no more
    _ledger(d)
    led = pic.ledger(d)
    led["sets"][pic.set_key(FILES)] = {"state": "ready", "uid": "job_9", "at": 2.0}
    pic._save_ledger(d, led)
    got = retrieval.search(pid, {"text": "carpet tile CPT-2", "words": ["carpet"], "common": [], "aliases": {}},
                           project_dir=d, rec={})
    assert "still_indexing" not in got and not got["partial"]
    assert "still_indexing" not in plan_search.search_plan_set(d, {}, "A101")
