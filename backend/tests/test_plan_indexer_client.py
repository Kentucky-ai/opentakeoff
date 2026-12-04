"""The Plan Indexer client: every job carries its files' bytes under "files" (the platform's field), a set answered once
is never asked again, the set's graph and record are stored where the free readers look, a refusal is final and said in
the platform's words, a busy platform is waited out, and a locked account says so in the summary instead of indexing
less."""
import gzip
import hashlib
import json
import time

import httpx
import pytest

import kentucky_ai
import plan_indexer_client as pic


@pytest.fixture(autouse=True)
def _the_real_client(monkeypatch):
    monkeypatch.setattr(pic, "STANDIN", None)      # these tests are the client's own, against a fake platform
    monkeypatch.setattr(pic, "REFRESH_STANDIN", None)
    monkeypatch.setattr(pic, "SPEC_STANDIN", None)


@pytest.fixture
def project(tmp_path):
    d = tmp_path / "p1"
    (d / "source").mkdir(parents=True)
    (d / "index").mkdir()
    pdf = b"%PDF-1.4 fictional plan"
    (d / "source" / "A101.pdf").write_bytes(pdf)
    return d, [{"name": "A101.pdf", "sha256": hashlib.sha256(pdf).hexdigest()}]


SHA = hashlib.sha256(b"%PDF-1.4 fictional plan").hexdigest()
RESULT = {"schema": "kentucky.indexer.result.v1", "schema_version": "1.1",
          "drawings": {"pages": {SHA: {"name": "A101.pdf", "sha256": SHA, "pages": [
                           {"page": 1, "w": 1224, "h": 792, "has_text": True, "sheet_no": "A101", "scale": None,
                            "shx_labels": 0, "items": [["OFFICE", .1, .1, .2, .12]], "lines": []}]}},
                       "graph": {"version": 7, "graph": {"tables": [{"kind": "room_finish"}], "rooms": [{"number": "101"}]}},
                       "sheet_index": {SHA: [{"page": 1, "sheet_no": "A101", "title": "FIRST FLOOR PLAN"}]},
                       "scale_reads": {"reads": {f"{SHA}:1": {"label": '1/8" = 1\'-0"'}}},
                       "legends": {"version": "fictional", "files": {}},
                       "doors": {SHA: {"reader_version": 4, "read": {"pages": {}}}}},
          "record": {"schema": "opentakeoff.project_record.v1", "state": "ready", "entities": {}, "links": {}},
          "job": {"pages": {"drawings": {"native": 1, "scanned": 0, "total": 1}}}}


class Service:
    """The platform's job routes: POST /v1/indexer/jobs, GET /v1/indexer/jobs/{uid}, GET .../result. Job bodies are the
    platform's own (plan_indexer/service.body: "id" and "state"); the app read "uid"/"status" and never got a job id."""
    def __init__(self):
        self.calls, self.sent_files = [], []

    def __call__(self, feature, method, path, json_body=None, content=None, headers=None, timeout=None, files=None,
                 data=None, passthrough=()):
        self.calls.append((method, path))
        req = httpx.Request(method, "https://ka.example.test/api/ka" + path)
        if method == "POST" and path == "/v1/indexer/jobs":
            if not files:
                # the platform has no manifest-only job: "Send PDF files ... in files" (400); a re-index of a set sent
                # before carried no bytes and every one was refused (flooring trade check 2026-11-21, set 011 re-read)
                return httpx.Response(400, json={"error": {"code": "bad_request", "message": "Send PDF files"}}, request=req)
            if any(field != "files" for field, _ in (files or [])):
                # the platform reads request.FILES.getlist("files"); any other part name is "Send PDF files" (400)
                # (flooring trade check 2026-11-21: the app sent "file" and every real job was refused)
                return httpx.Response(400, json={"error": {"code": "bad_request", "message": "Send PDF files"}}, request=req)
            self.sent_files += [name for _, (name, _b, _t) in (files or [])]
            self.kind = (data or {}).get("kind")
            self.roles = json.loads((data or {}).get("roles") or "null")
            self.manifest = json.loads((data or {}).get("manifest") or "[]")
            return httpx.Response(202, json={"id": "job_1", "object": "index_job", "state": "queued"}, request=req)
        if path == "/v1/indexer/jobs/job_1":
            return httpx.Response(200, json={"id": "job_1", "object": "index_job", "state": "done"}, request=req)
        if path == "/v1/indexer/jobs/job_1/result":
            return httpx.Response(200, json=RESULT, request=req)
        return httpx.Response(404, request=req)


def test_locked_sends_nothing_and_the_summary_says_add_plan_indexer(project, monkeypatch):
    d, files = project
    calls = []
    monkeypatch.setattr(kentucky_ai, "require", lambda f: (_ for _ in ()).throw(kentucky_ai.PaidFeatureLocked(f, signed_in=False)))
    monkeypatch.setattr(kentucky_ai, "call", lambda *a, **k: calls.append(a))
    assert pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=d / "index" / "g.json.gz") is None
    st = pic.status(d, files)
    assert calls == [] and st["state"] == "locked" and st["title"] == "Add Plan Indexer"


def test_a_set_is_asked_once_and_the_answer_is_stored_for_the_readers(project, monkeypatch):
    d, files = project
    svc = Service()
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", svc)
    g = d / "index" / "g.json.gz"
    graph = pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=g)
    assert graph["rooms"] == [{"number": "101"}]
    assert json.loads(gzip.decompress(g.read_bytes()))["graph"] == graph
    from project_record import storage
    assert storage.load(d)["state"] == "ready"
    assert pic.status(d, files)["state"] == "ready"
    assert svc.sent_files == ["A101.pdf"] and svc.kind == "auto" and svc.roles is None   # the service sorts it
    assert [c for c in svc.calls if c[0] == "POST"] == [("POST", "/v1/indexer/jobs")]
    # the same set again: nothing is sent or asked
    svc.calls.clear()
    assert pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=g) is None
    assert svc.calls == []


def test_a_changed_file_on_disk_is_never_sent_under_its_old_hash(project, monkeypatch):
    d, files = project
    (d / "source" / "A101.pdf").write_bytes(b"%PDF-1.4 something else")
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    svc = Service()
    monkeypatch.setattr(kentucky_ai, "call", svc)
    assert pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=d / "index" / "g.json.gz") is None
    assert svc.sent_files == [] and pic.status(d, files)["state"] == "error"


def test_only_platform_routes_are_called(monkeypatch):
    called = []
    monkeypatch.setattr(kentucky_ai.httpx, "request", lambda *a, **k: called.append(a))
    with pytest.raises(kentucky_ai.PaidServiceError):
        kentucky_ai.call("plan_indexer", "POST", "/v1/plan-index/sets")      # not a platform route
    assert called == [] and "company_inbox" not in kentucky_ai.FEATURES       # hidden until the platform offers it


def test_the_v1_result_lands_where_every_reader_looks(project, monkeypatch):
    """kentucky.indexer.result.v1 -> the app's own stores: pages, graph, record, titles, scales, legends, doors."""
    import plan_index
    import sheet_index
    d, files = project
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", Service())
    g = d / "index" / "g.json.gz"
    pic.index_plans("p1", d, files, index_version=1, graph_path=g)
    assert plan_index._pages_for(d, SHA)[0]["sheet_no"] == "A101"
    assert json.loads(gzip.decompress(g.read_bytes()))["graph"]["rooms"] == [{"number": "101"}]
    assert json.loads(sheet_index._cache_path(d, SHA).read_text())[0]["title"] == "FIRST FLOOR PLAN"
    assert json.loads((d / "index" / "scale_reads.json").read_text())["reads"][f"{SHA}:1"]["label"].startswith("1/8")
    assert (d / "index" / "legends.json.gz").exists() and (d / "index" / "door_reader" / f"{SHA}.v4.json").exists()
    assert pic.ledger(d)["sets"][pic.set_key(files)]["wrote"]["pages"] == 1


def test_an_answer_in_another_schema_is_refused_not_half_stored(project):
    d, _ = project
    with pytest.raises(kentucky_ai.PaidServiceError):
        pic.store_result("p1", d, {"schema": "something.else.v9", "drawings": {"graph": {"graph": {}}}})


def test_a_record_refresh_sends_the_persons_inputs_to_the_job_and_reads_nothing_again(project, monkeypatch):
    """POST /v1/indexer/jobs/{uid}/refresh with the schedule review, corrections and canvas as stored; the job's result
    then holds the new record. No file bytes, no new job."""
    d, files = project
    svc = Service()
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", svc)
    pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz")
    sent = {}

    def refresh(feature, method, path, json_body=None, **k):
        req = httpx.Request(method, "https://ka.example.test/api/ka" + path)
        if method == "POST" and path == "/v1/indexer/jobs/job_1/refresh":
            sent.update(json_body)
            return httpx.Response(200, json={"id": "job_1", "refreshed": True, "record_built_at": "b",
                                             "previous_built_at": "a"}, request=req)
        if path == "/v1/indexer/jobs/job_1/result":
            return httpx.Response(200, json={**RESULT, "record": {**RESULT["record"], "built_at": "b"}}, request=req)
        return httpx.Response(404, request=req)
    monkeypatch.setattr(kentucky_ai, "call", refresh)
    (d / "schedule_review.json").write_text(json.dumps({"rows": {"101": {"finish": "CPT-1"}}}))
    (d / "record_corrections.json").write_text(json.dumps({"version": 1, "corrections": [{"id": "c1"}]}))
    from project_record import storage
    rec = storage.build(d, parts={"derive"})
    assert rec["built_at"] == "b" and storage.load(d)["built_at"] == "b"
    assert sent == {"schedule_review": {"rows": {"101": {"finish": "CPT-1"}}},
                    "corrections": {"version": 1, "corrections": [{"id": "c1"}]}, "canvas": None}


def test_an_expired_job_marks_the_set_for_a_reindex(project, monkeypatch):
    d, files = project
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", Service())
    pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz")
    monkeypatch.setattr(kentucky_ai, "call", lambda f, m, p, **k: httpx.Response(
        410, json={"reindex": True}, request=httpx.Request(m, "https://ka.example.test/api/ka" + p)))
    assert pic.refresh_record(d, {"derive"}, {}) is None
    assert [v["state"] for v in pic.ledger(d)["sets"].values()] == ["expired"]


@pytest.mark.parametrize("where", ["refresh", "result"])
def test_a_job_the_platform_does_not_know_is_not_asked_again(project, monkeypatch, where):
    """Live 2026-12-03: an app refreshed a job id the platform answered 404 for, every few minutes for half an hour,
    while the set still showed as indexed. A 404 marks the set expired, so it is not asked again and offers a new read."""
    d, files = project
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", Service())
    pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz")
    calls = []

    def gone(f, m, p, **k):
        calls.append((m, p))
        status = 404 if (where == "refresh" or p.endswith("/result")) else 200
        return httpx.Response(status, json={"error": {"code": "not_found"}} if status == 404 else {"id": "x"},
                              request=httpx.Request(m, "https://ka.example.test/api/ka" + p))
    monkeypatch.setattr(kentucky_ai, "call", gone)
    assert pic.refresh_record(d, {"derive"}, {}) is None
    assert [v["state"] for v in pic.ledger(d)["sets"].values()] == ["expired"]
    n = len(calls)
    assert pic.refresh_record(d, {"derive"}, {}) is None and len(calls) == n     # nothing asks that job again


def test_a_file_a_person_typed_is_sent_with_its_role_and_never_resorted(project, monkeypatch):
    d, files = project
    (d / "project.json").write_text(json.dumps({"source_files": [
        {**f, "document_role": "drawing", "document_role_origin": "human"} for f in files]}))
    svc = Service()
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", svc)
    pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=d / "index" / "g.json.gz")
    assert svc.kind == "auto" and svc.roles == {"A101.pdf": "drawing"}


class ExpiringService(Service):
    """The first job's id has expired on the service (410 on its status, or on its result); the second answers."""
    def __init__(self, where="status", expire_all=False):
        super().__init__()
        self.where, self.expire_all, self.starts = where, expire_all, 0

    def __call__(self, feature, method, path, **kw):
        req = httpx.Request(method, "https://ka.example.test/api/ka" + path)
        if method == "POST" and path == "/v1/indexer/jobs":
            self.starts += 1
            self.calls.append((method, path))
            if not kw.get("files"):
                return httpx.Response(400, json={"error": {"code": "bad_request", "message": "Send PDF files"}}, request=req)
            self.sent_files += [name for _, (name, _b, _t) in (kw.get("files") or [])]
            return httpx.Response(202, json={"id": f"job_{self.starts}", "object": "index_job", "state": "queued"}, request=req)
        expired = self.expire_all or path.startswith("/v1/indexer/jobs/job_1")
        if path.startswith("/v1/indexer/jobs/job_") and not path.endswith("/result") and expired and self.where == "status":
            return httpx.Response(410, json={"reindex": True}, request=req)
        if path.endswith("/result"):
            return httpx.Response(410, request=req) if expired and self.where == "result" else httpx.Response(200, json=RESULT, request=req)
        return httpx.Response(200, json={"id": "job_1", "state": "done"}, request=req)


@pytest.mark.parametrize("where", ["status", "result"])
def test_a_job_that_expired_mid_read_is_started_again_with_its_files(project, monkeypatch, where):
    d, files = project
    svc = ExpiringService(where)
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", svc)
    # an earlier pass already sent the file: every job carries the bytes all the same (the platform reads what it is sent)
    led = pic.ledger(d)
    led["files"][SHA] = {"name": "A101.pdf", "kinds": ["auto"]}
    pic._save_ledger(d, led)
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz") is not None
    assert svc.starts == 2, "one fresh job after the expired one, not a stuck error"
    assert svc.sent_files == ["A101.pdf", "A101.pdf"], "each job carried the file's bytes"
    assert pic.status(d, files)["state"] == "ready"


def test_a_set_whose_jobs_keep_expiring_says_so_in_plain_words(project, monkeypatch):
    d, files = project
    svc = ExpiringService("status", expire_all=True)
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", svc)
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz") is None
    assert svc.starts == 2, "restarted once, not in a loop"
    got = pic.status(d, files)
    assert got["state"] == "error" and "410" not in got["message"] and "expired" in got["message"]


def test_a_spec_job_that_expired_is_never_resumed_by_its_old_id(project, monkeypatch):
    d, files = project
    svc = ExpiringService("status", expire_all=True)
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", svc)
    got = pic.index_specs("p1", d, files)
    assert got["state"] == "error" and "expired" in got["message"]
    assert not any("specs_uid" in v for v in pic.ledger(d)["files"].values()), "the next pass starts a new job"


def test_an_unreachable_platform_is_said_and_keeps_what_was_read(project, monkeypatch):
    d, files = project
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    def offline(*a, **k):
        raise kentucky_ai.PaidServiceError("Kentucky AI could not be reached (ConnectError)")
    monkeypatch.setattr(kentucky_ai, "call", offline)
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz") is None
    got = pic.status(d, files)
    assert got["state"] == "error" and "could not be reached" in got["message"]
    assert pic.status(d, files)["state"] == "error" and pic.blocked(d, files), "waits out its back-off, no retry storm"
    monkeypatch.setattr(kentucky_ai, "call", Service())          # back online
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz") is None
    led = pic.ledger(d)                                           # the back-off has passed
    led["sets"] = {k: {**v, "retry_at": 0} for k, v in led["sets"].items()}
    pic._save_ledger(d, led)
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz") is not None
    assert pic.status(d, files)["state"] == "ready"


def test_a_set_found_expired_by_a_page_read_is_sent_again_with_its_files(project, monkeypatch):
    d, files = project
    svc = Service()
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", svc)
    graph = d / "index" / "g.json.gz"
    pic.index_plans("p1", d, files, index_version=1, graph_path=graph)
    assert svc.sent_files == ["A101.pdf"]
    led = pic.ledger(d)                                   # served_reading met a 410 and marked the set expired
    led["sets"] = {k: {**v, "state": "expired"} for k, v in led["sets"].items()}
    pic._save_ledger(d, led)
    assert pic.status(d, files)["state"] == "pending"     # so the index pass asks again
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=graph) is not None
    assert svc.sent_files == ["A101.pdf", "A101.pdf"], "the new job carries the file: the expired job's bytes are gone"
    assert pic.status(d, files)["state"] == "ready"


def test_a_rate_limited_set_waits_the_retry_after_before_another_job(project, monkeypatch):
    # flooring trade check 2026-11-21: on a 429 every status read started another job at once, which kept the company
    # over its jobs-per-minute limit (22 refusals in a minute while the app was being read)
    d, files = project
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "access_token", lambda *a, **k: "t")
    posts = []

    def limited(method, url, **k):
        posts.append(url)
        return httpx.Response(429, headers={"Retry-After": "40"}, json={"error": {"code": "rate_limited"}},
                              request=httpx.Request(method, url))
    monkeypatch.setattr(kentucky_ai.httpx, "request", limited)
    args = dict(index_version=1, graph_path=d / "index" / "graph.json")
    assert pic.index_plans("p1", d, files, **args) is None
    sent = len(posts)
    assert sent >= 1
    assert pic.index_plans("p1", d, files, **args) is None
    assert len(posts) == sent, "no new job inside the Retry-After window"
    clock = pic.time.time() + 41
    monkeypatch.setattr(pic.time, "time", lambda: clock)
    pic.index_plans("p1", d, files, **args)
    assert len(posts) > sent, "the set is asked again once the wait is over"


def test_a_failed_job_says_the_platforms_own_message(project, monkeypatch):
    d, files = project
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)

    def svc(feature, method, path, **k):
        req = httpx.Request(method, "https://ka.example.test/api/ka" + path)
        if method == "POST":
            return httpx.Response(202, json={"id": "job_9", "state": "queued"}, request=req)
        return httpx.Response(200, json={"id": "job_9", "state": "failed",
                                         "error": {"code": "unreadable", "message": "These files could not be read."}}, request=req)
    monkeypatch.setattr(kentucky_ai, "call", svc)
    pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=d / "index" / "g.json.gz")
    # the platform's own message, in the canonical client's words (roofing 228fc599; test_plan_indexer_wire says the same)
    assert pic.status(d, files) == {"state": "error", "feature": pic.FEATURE,
                                    "message": "The Plan Indexer could not read this set: These files could not be read."}


def test_a_set_read_again_carries_its_file_again(project, monkeypatch):
    # flooring trade check 2026-11-21: set 011 re-read on the local stack, the ledger said its file had been sent, the
    # job went with no bytes and the platform refused it 400 "Send PDF files ... in files"
    d, files = project
    svc = Service()
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", svc)
    led = pic.ledger(d)
    led["files"][SHA] = {"name": "A101.pdf", "kinds": ["auto"]}
    pic._save_ledger(d, led)
    assert pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=d / "index" / "g.json.gz") is not None
    assert svc.sent_files == ["A101.pdf"] and pic.status(d, files)["state"] == "ready"


class _Refusing:
    """A platform that refuses every new job with a 400 and its reason."""

    def __init__(self):
        self.posts = 0

    def __call__(self, feature, method, path, **kw):
        assert (method, path) == ("POST", "/v1/indexer/jobs")
        self.posts += 1
        return httpx.Response(400, json={"error": {"code": "bad_request", "message": "Send PDF files in \"files\"."}},
                              request=httpx.Request(method, "http://ka.invalid" + path))


def test_index_again_asks_a_refused_set_at_once(project, monkeypatch):
    # a 4xx is final, so polls never ask again; a person's "Index again" / "Re-read" must still be able to (live
    # 2026-11-21: a rebuild after a refusal asked nothing)
    d, files = project
    svc = _Refusing()
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", svc)
    g = d / "index" / "g.json.gz"
    pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=g)
    pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=g)
    assert svc.posts == 1 and pic.blocked(d, files)
    assert pic.clear_wait(d) is True and pic.clear_wait(d) is False
    assert not pic.blocked(d, files)
    pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=g)
    assert svc.posts == 2


def test_the_rebuild_and_reread_routes_drop_the_wait():
    import inspect
    import main
    import plan_index
    assert "plan_indexer_client.clear_wait(" in inspect.getsource(main.rebuild_plan_index)
    assert "plan_indexer_client.clear_wait(" in inspect.getsource(plan_index.reread)


def test_a_ready_set_whose_pages_are_gone_fetches_its_result_again_without_a_new_job(project, monkeypatch):
    # live 2026-11-21: after an app update the stored pages no longer matched the reader's key; the set stayed "ready"
    # in the ledger, every pass returned at once and the project read "indexing, 0 pages" for good
    import plan_index
    d, files = project
    svc = Service()
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", svc)
    led = pic.ledger(d)
    led["files"][SHA] = {"name": "A101.pdf", "kinds": ["auto"]}
    pic._save_ledger(d, led)
    assert pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=d / "index" / "g.json.gz") is not None
    assert svc.sent_files == ["A101.pdf"] and pic.status(d, files)["state"] == "ready"
def test_files_go_under_the_platforms_files_field_every_job_and_a_refusal_says_why(project, monkeypatch):
    """Plumbing trade check 2026-11-21, the local full stack (platform + real Plan Indexer): every job was refused 400
    "Send PDF files (or a zip of PDFs) in "files"": the app sent its bytes as "file", and after the first job sent none
    at all (the platform keeps no bytes by hash, so a job without them can never start). The app said only "refused the
    job (400)" and asked again on every status read."""
    d, files = project
    fields, svc = [], Service()

    def call(feature, method, path, **kw):
        if method == "POST" and path == "/v1/indexer/jobs":
            fields.extend(field for field, _ in (kw.get("files") or []))
        return svc(feature, method, path, **kw)
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", call)
    pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=d / "index" / "g.json.gz")
    assert fields == ["files"]
    # a later job of the same file (an expired job, a new set around it) carries the bytes again
    led = pic.ledger(d)
    led["sets"] = {}
    pic._save_ledger(d, led)
    fields.clear()
    pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=d / "index" / "g2.json.gz")
    assert fields == ["files"]

    def refuse(feature, method, path, **kw):
        req = httpx.Request(method, "https://ka.example.test/api/ka" + path)
        return httpx.Response(400, json={"error": {"code": "bad_request", "message": "These files have no pages."}}, request=req)
    monkeypatch.setattr(kentucky_ai, "call", refuse)
    led["sets"] = {}
    pic._save_ledger(d, led)
    pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=d / "index" / "g3.json.gz")
    st = pic.status(d, files)
    assert st["state"] == "error" and "These files have no pages." in st["message"]
    # a refused set is not sent again on every status read: after a while, or when the person asks again
    assert pic.refused_recently(d, files)
    led = pic.ledger(d)
    led["sets"][pic.set_key(files)]["at"] -= pic.REFUSED_RETRY_S + 1
    pic._save_ledger(d, led)
    assert not pic.refused_recently(d, files)


def test_the_platforms_job_body_is_read_as_it_answers_id_and_state(project, monkeypatch):
    """The platform answers a job as service.body: "id" and "state" (not "uid" / "status"), and a failed job's error is
    {"code", "message"}. Live 2026-11-21 against the local full stack: "the Plan Indexer sent no job id"."""
    d, files = project
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)

    def platform(fail=False):
        def call(feature, method, path, **kw):
            req = httpx.Request(method, "https://ka.example.test/api/ka" + path)
            if method == "POST":
                return httpx.Response(202, json={"id": "ij_1", "object": "index_job", "state": "queued"}, request=req)
            if path == "/v1/indexer/jobs/ij_1":
                return httpx.Response(200, json={"id": "ij_1", "state": "failed" if fail else "done",
                                                 "error": {"code": "unreadable", "message": "The PDF could not be opened."} if fail else None},
                                      request=req)
            if path == "/v1/indexer/jobs/ij_1/result":
                return httpx.Response(200, json=RESULT, request=req)
            return httpx.Response(404, request=req)
        return call
    monkeypatch.setattr(kentucky_ai, "call", platform())
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz") is not None
    assert pic.status(d, files)["state"] == "ready"
    led = pic.ledger(d)
    led["sets"] = {}
    pic._save_ledger(d, led)
    monkeypatch.setattr(kentucky_ai, "call", platform(fail=True))
    pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g2.json.gz")
    # the platform's own message in the canonical client's words (roofing 228fc599)
    assert pic.status(d, files)["message"] == "The Plan Indexer could not read this set: The PDF could not be opened."
class PlatformService(Service):
    """The platform's own job answers (kentucky plan_indexer.service.body): "id", "state", error as {code, message}."""
    def __init__(self, fail=False):
        super().__init__()
        self.fail = fail

    def __call__(self, feature, method, path, **k):
        self.calls.append((method, path))
        req = httpx.Request(method, "https://ka.example.test/api/ka" + path)
        if method == "POST" and path == "/v1/indexer/jobs":
            return httpx.Response(202, json={"id": "ix_3f2a9c0b1d4e5f67", "object": "index_job", "state": "queued"}, request=req)
        if path == "/v1/indexer/jobs/ix_3f2a9c0b1d4e5f67":
            if self.fail:
                return httpx.Response(200, json={"id": "ix_3f2a9c0b1d4e5f67", "state": "failed",
                                                 "error": {"code": "indexing_failed", "message": "Fictional: the file is not a PDF."}}, request=req)
            return httpx.Response(200, json={"id": "ix_3f2a9c0b1d4e5f67", "state": "done", "outcome": "ok"}, request=req)
        if path == "/v1/indexer/jobs/ix_3f2a9c0b1d4e5f67/result":
            return httpx.Response(200, json=RESULT, request=req)
        return httpx.Response(404, request=req)


def test_the_platforms_job_answers_are_read_and_one_job_serves_the_set(project, monkeypatch):
    """Local full-stack check 2026-11-21: the platform names a job "id" and its progress "state"; the app read "uid" and
    "status", called every accepted job id-less ("sent no job id") and started a new one on each poll: 595 jobs for one
    set. One job is started, its result is read, and the next pass sends nothing."""
    d, files = project
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    svc = PlatformService()
    monkeypatch.setattr(kentucky_ai, "call", svc)
    g = d / "index" / "g.json.gz"
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=g) is not None
    assert pic.status(d, files)["state"] == "ready"
    pic.index_plans("p1", d, files, index_version=1, graph_path=g)
    assert [c for c in svc.calls if c[0] == "POST"] == [("POST", "/v1/indexer/jobs")]


def test_a_failed_platform_job_says_the_platforms_own_words(project, monkeypatch):
    d, files = project
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", PlatformService(fail=True))
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz") is None
    assert "Fictional: the file is not a PDF." in pic.status(d, files)["message"]


def test_an_indexing_jobs_record_does_not_hide_a_drawn_canvas(project, monkeypatch):
    """Real-set check 2026-11-21: a project drawn before it was indexed (17 conditions, 58 shapes) got the indexing job's
    record, built without this machine's canvas, stamped with the current canvas revision: its canvas part was never
    refreshed and the Assistant answered "nothing is taken off". The job's record reads canvas-stale; a refresh, which is
    sent the canvas, does not; a project with no canvas is not refreshed for nothing."""
    from project_record import storage
    d, files = project
    record = {"schema": "opentakeoff.project_record.v1", "state": "ready", "entities": {}, "links": {}}
    pic.store_result("p1", d, {"record": record})
    assert storage.stale_parts(storage.load(d), storage.current_key(d)) == []          # nothing drawn: nothing to send
    (d / "takeoff_canvas").mkdir()
    (d / "takeoff_canvas" / "annotations.json").write_text(json.dumps({"rev": 170, "conditions": [], "shapes": []}))
    pic.store_result("p1", d, {"record": record})                                         # an indexing job's answer
    assert "canvas" in storage.stale_parts(storage.load(d), storage.current_key(d))
    pic._store_refreshed(d, {"schema": RESULT["schema"], "record": record})               # a refresh: the canvas was sent
    assert "canvas" not in storage.stale_parts(storage.load(d), storage.current_key(d))


def test_a_refused_job_is_asked_again_after_a_minute_not_on_every_pass(project, monkeypatch):
    # drywall trade test 2026-11-21: a 429 ("limit 30 new jobs/min") left the set unread, every pass started a new job at
    # once (~200 a minute against the platform), the limit never drained and the page said "Reading sheets" throughout
    d, files = project
    refused = []
    def busy(feature, method, path, **kw):
        refused.append((method, path))
        raise kentucky_ai.PaidServiceError("Kentucky AI answered 429")
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", busy)
    g = d / "index" / "g.json.gz"
    for _ in range(5):
        assert pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=g) is None
    assert refused == [("POST", "/v1/indexer/jobs")]                 # one ask, not five
    # the canonical back-off (plan_indexer_client.blocked / retry_at), which drywall's own copy duplicated
    assert pic.status(d, files)["state"] == "error" and pic.blocked(d, files)
    # once the wait is over it is asked again, and answered
    led = pic.ledger(d)
    led["sets"][pic.set_key(files)]["retry_at"] = 0
    pic._save_ledger(d, led)
    svc = Service()
    monkeypatch.setattr(kentucky_ai, "call", svc)
    assert pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=g)["rooms"] == [{"number": "101"}]


def test_a_job_the_platform_refuses_as_bad_waits_too_and_the_files_go_in_the_files_field(project, monkeypatch):
    # drywall trade test 2026-11-21: the app sent each PDF as "file", the platform reads "files", so every real upload
    # was a 400 — and a 400 did not wait, so the index pass started a new job on every loop
    d, files = project
    asked = []
    def bad(feature, method, path, files=None, **kw):
        asked.append([field for field, _ in (files or [])])
        return httpx.Response(400, request=httpx.Request(method, "https://ka.example.test/api/ka" + path))
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", bad)
    g = d / "index" / "g.json.gz"
    for _ in range(3):
        assert pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=g) is None
    assert asked == [["files"]], "one ask, its PDF in the platform's field"
    assert pic.status(d, files)["state"] == "error" and pic.blocked(d, files)


def test_a_cancelled_job_says_the_platforms_message(project, monkeypatch):
    # the platform's job: {"id", "state": queued|running|done|failed|cancelled, "error": {"code", "message"}}
    d, files = project
    def svc(feature, method, path, **kw):
        req = httpx.Request(method, "https://ka.example.test/api/ka" + path)
        if method == "POST":
            return httpx.Response(202, json={"id": "job_9", "state": "queued"}, request=req)
        return httpx.Response(200, json={"id": "job_9", "state": "cancelled",
                                         "error": {"code": "cancelled", "message": "The job was cancelled."}}, request=req)
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "call", svc)
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz") is None
    # a cancelled job is stopped (Stop indexing, here or by a teammate): not a failure, not charged, never resent alone
    got = pic.status(d, files)
    assert got["state"] == "stopped" and got["message"] == pic.STOPPED_MESSAGE
def test_a_refused_job_says_why_and_a_status_read_does_not_resend_it(project, monkeypatch):
    """Doors trade check 2026-11-21, on the real platform: the app sent its PDFs as "file", the platform answered 400
    and the log said only "refused the job (400)". The Documents page's poll then re-sent the set every second (then 429s),
    each pass starting a prewarm process pool, until the container ran out of memory."""
    import plan_index
    import plan_reading
    d, files = project
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(plan_reading, "allowed", lambda: True)
    def refuses(*a, **k):
        req = httpx.Request("POST", "https://ka.example.test/api/ka/v1/indexer/jobs")
        return httpx.Response(429, json={"error": {"code": "rate_limited", "message": "Too many requests: wait 30 s."}}, request=req)
    monkeypatch.setattr(kentucky_ai, "call", refuses)
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz") is None
    got = pic.status(d, files)
    # the canonical client's words with the platform's own (roofing 228fc599 + doors)
    assert got["state"] == "error" and "busy (429): Too many requests: wait 30 s." in got["message"]
    assert 0 < pic.retry_in(d, files) <= pic.RETRY_MAX_S
    record = {"source_files": [{"name": "A101.pdf", "kind": "plans"}]}
    monkeypatch.setattr(plan_index, "plan_files", lambda pd, rec: files)
    assert plan_index.is_stale(d, record) is False          # a status read does not send it again
    # after the wait it may: the next poll retries once
    led = pic.ledger(d); led["sets"][pic.set_key(files)]["at"] -= 301; led["sets"][pic.set_key(files)]["retry_at"] = 0
    pic._save_ledger(d, led)
    assert pic.retry_in(d, files) == 0 and plan_index.is_stale(d, record) is True


def test_a_set_answered_before_whose_pages_are_gone_is_asked_again(project, monkeypatch):
    """Doors trade check 2026-11-21: after an update the stored pages files carried an older reader suffix, so the readers
    found no pages; the ledger said "ready" and the graph was there, so the client asked nothing and every status poll ran
    another pass that changed nothing."""
    import plan_index
    d, files = project
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    service = Service()
    monkeypatch.setattr(kentucky_ai, "call", service)
    graph = d / "index" / "g.json.gz"
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=graph) is not None
    assert plan_index._pages_for(d, files[0]["sha256"]) is not None
    jobs = service.calls.count(("POST", "/v1/indexer/jobs"))
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=graph) is None    # answered: nothing asked
    assert service.calls.count(("POST", "/v1/indexer/jobs")) == jobs
    for p in (d / "index" / "pages").glob("*"):
        p.rename(p.with_name(p.name.replace(".json", ".old-reader.json")))           # the readers no longer find them
    plan_index._PAGES_CACHE.clear()
    assert plan_index._pages_for(d, files[0]["sha256"]) is None
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=graph) is not None
    # asked again by its job's result (painting's rule): no new job, nothing billed again
    assert service.calls.count(("POST", "/v1/indexer/jobs")) == jobs
    assert service.calls.count(("GET", "/v1/indexer/jobs/job_1/result")) >= 2
    assert plan_index._pages_for(d, files[0]["sha256"]) is not None


def test_a_failed_job_says_the_platforms_message(project, monkeypatch):
    """The platform's failed job carries {"error": {"code", "message"}}; the person reads its message, not a dict."""
    d, files = project
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    def platform(feature, method, path, **kw):
        req = httpx.Request(method, "https://ka.example.test/api/ka" + path)
        if method == "POST":
            return httpx.Response(202, json={"id": "ix_1", "state": "queued"}, request=req)
        return httpx.Response(200, json={"id": "ix_1", "state": "failed", "outcome": "failed",
                                         "error": {"code": "unreadable", "message": "These files have no pages."}}, request=req)
    monkeypatch.setattr(kentucky_ai, "call", platform)
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz") is None
    assert pic.status(d, files)["message"] == "The Plan Indexer could not read this set: These files have no pages."   # canonical words


SPEND = ("This would go over your monthly limit of $10.00: $7.10 is already used or set aside this month, and this needs "
         "up to $4.65. Raise the limit on the Billing page to go ahead.")


def _over_the_limit(monkeypatch):
    """The platform's real answer for a job over the company's monthly limit (402 spend_limit), through kentucky_ai.call."""
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_ai, "_off", lambda f: False)
    monkeypatch.setattr(kentucky_ai, "access_token", lambda: "tok")
    monkeypatch.setattr(kentucky_ai, "forget", lambda: None)
    sent = []

    def request(method, url, **kw):
        sent.append((method, url))
        return httpx.Response(402, json={"error": {"code": "spend_limit", "message": SPEND}}, request=httpx.Request(method, url))
    monkeypatch.setattr(kentucky_ai.httpx, "request", request)
    return sent


def test_a_set_over_the_monthly_limit_says_so_in_the_platforms_words_not_add_the_plan_indexer(project, monkeypatch):
    """App + local platform e2e 2026-11-25: the company HAD the Plan Indexer; a set over its $10 limit read "Needs the
    Plan Indexer · Reading your plans is the Plan Indexer ..." with nothing about the limit."""
    d, files = project
    sent = _over_the_limit(monkeypatch)
    assert pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=d / "index" / "g.json.gz") is None
    st = pic.status(d, files)
    assert sent and st["state"] == "error" and st["message"] == SPEND
    assert pic.blocked(d, files)                       # not sent again on every pass: "Index again" once the limit is raised
    assert "locked" not in pic.ledger(d)


def test_a_spec_book_over_the_monthly_limit_says_so_in_the_platforms_words(project, monkeypatch):
    d, files = project
    _over_the_limit(monkeypatch)
    got = pic.index_specs("p1", d, files)
    assert got["state"] == "error" and got["message"] == SPEND and got["code"] == "spend_limit"
    assert "Plan Indexer on your Kentucky AI account" not in got["message"]


def test_a_refusal_that_is_not_about_money_still_reads_as_locked(project, monkeypatch):
    d, files = project
    _over_the_limit(monkeypatch)
    monkeypatch.setattr(kentucky_ai.httpx, "request", lambda method, url, **kw: httpx.Response(
        402, json={"error": {"code": "paid_feature_locked", "message": "Add the Plan Indexer first."}}, request=httpx.Request(method, url)))
    assert pic.index_specs("p1", d, files)["state"] == "locked"
    pic.index_plans("p1", d, files, lambda sha: None, index_version=1, graph_path=d / "index" / "g.json.gz")
    assert pic.status(d, files)["state"] == "locked"


def test_the_drawings_pass_and_a_spec_job_saving_the_ledger_never_undo_each_other(project):
    """App + local platform e2e 2026-11-25: the spec book's job read the ledger while the drawings were "pending", saved
    it minutes later, and turned the drawings' "ready" set back to "pending" (the next pass fetched the result again)."""
    d, files = project
    key = pic.set_key(files)
    start = pic.ledger(d)
    start["sets"][key] = {"state": "pending", "uid": "ix_d"}
    pic._save_ledger(d, start)
    drawings, spec = pic.ledger(d), pic.ledger(d)              # both read while the set is pending
    drawings["sets"] = {key: {"state": "ready", "uid": "ix_d"}}
    pic._save_ledger(d, drawings)
    spec["files"]["s" * 64] = {"name": "specs.pdf", "kinds": ["specs"], "specs_uid": "ix_s"}
    pic._save_ledger(d, spec)
    spec["files"]["s" * 64]["specs_published"] = 2.0
    pic._save_ledger(d, spec)
    now = pic.ledger(d)
    assert now["sets"] == {key: {"state": "ready", "uid": "ix_d"}}
    assert now["files"]["s" * 64]["specs_published"] == 2.0 and spec["sets"][key]["state"] == "ready"
    # what a caller removes is removed; what it never touched stays
    drawings = pic.ledger(d)
    drawings["sets"] = {}
    drawings["generation"] = 1
    pic._save_ledger(d, drawings)
    assert pic.ledger(d)["sets"] == {} and pic.ledger(d)["generation"] == 1 and "s" * 64 in pic.ledger(d)["files"]
