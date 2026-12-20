"""The Plan Indexer job request on the wire, read the way the platform reads it, and how the client takes a refusal.

The platform's create view (POST /v1/indexer/jobs) reads ``request.FILES.getlist('files')`` and answers 400 "Send PDF files
(or a zip of PDFs) in "files"..." when that list is empty; it never reads the manifest. Live 2026-11-21 the app sent its
bytes as "file", and only the bytes a local ledger said were new, so every job was refused, and the client retried the
400 several times a second (122 rejected jobs in two minutes, then 429 for everything). These tests run the app's real
``kentucky_ai.call`` and ``_start_job``: only the network is replaced, by a stand-in that parses the real multipart body
and applies the platform's rules, so a mock of the call itself cannot hide a wrong field name again."""
import email.parser
import email.policy
import hashlib
import json

import httpx
import pytest

import kentucky_ai
import kentucky_link
import plan_indexer_client as pic

NO_FILES = 'Send PDF files (or a zip of PDFs) in "files", or a document address in "url".'


@pytest.fixture(autouse=True)
def _the_real_client(monkeypatch):
    monkeypatch.setattr(pic, "STANDIN", None)
    monkeypatch.setattr(pic, "REFRESH_STANDIN", None)
    monkeypatch.setattr(pic, "SPEC_STANDIN", None)
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)
    monkeypatch.setattr(kentucky_link, "api_key", lambda: "fictional-token")
    monkeypatch.setattr(kentucky_link, "base_url", lambda: "https://ka.example.test/api/ka")


@pytest.fixture
def project(tmp_path):
    d = tmp_path / "p1"
    (d / "source").mkdir(parents=True)
    (d / "index").mkdir()
    pdf = b"%PDF-1.4 fictional roof plan"
    (d / "source" / "R101.pdf").write_bytes(pdf)
    return d, [{"name": "R101.pdf", "sha256": hashlib.sha256(pdf).hexdigest()}]


def _form(request: httpx.Request) -> tuple[dict, list[tuple[str, bytes]]]:
    """The multipart body as Django sees it: (POST fields, FILES.getlist('files') as (name, bytes))."""
    raw = b"Content-Type: " + request.headers["content-type"].encode() + b"\r\n\r\n" + request.read()
    msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(raw)
    fields, files = {}, []
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        filename = part.get_filename()
        if filename is not None:
            if name == "files":
                files.append((filename, part.get_payload(decode=True)))
        else:
            fields[name] = part.get_content()
    return fields, files


class Platform:
    """The platform's job routes over the wire: the create view's checks, then a done job and its result."""
    def __init__(self, create_status=None, retry_after=None, message=None, job_state="done", job_error=None):
        self.posts, self.create_status, self.retry_after, self.message = [], create_status, retry_after, message
        self.job_state, self.job_error, self.jobs = job_state, job_error, {}

    def _job(self, uid, state):
        # the platform's job body (plan_indexer/service.py body()): "id" and "state", "error" {code, message} when failed
        err = {"code": "indexing_failed", "message": self.job_error} if state == "failed" else None
        return {"id": uid, "object": "index_job", "state": state, "error": err}

    def __call__(self, method, url, **kw):
        req = httpx.Request(method, url, headers=kw.get("headers"), files=kw.get("files"), data=kw.get("data"))
        path = url.split("/api/ka", 1)[1]
        if method == "POST" and path == "/v1/indexer/jobs":
            fields, files = _form(req)
            self.posts.append((fields, files))
            if self.create_status:
                h = {"Retry-After": str(self.retry_after)} if self.retry_after is not None else {}
                return httpx.Response(self.create_status, headers=h, request=req,
                                      json={"error": {"code": "x", "message": self.message or "refused"}})
            if not files:
                return httpx.Response(400, json={"error": {"code": "bad_request", "message": NO_FILES}}, request=req)
            if any(not n.lower().endswith((".pdf", ".zip")) for n, _ in files):
                return httpx.Response(400, json={"error": {"code": "bad_request", "message": "send PDF files"}}, request=req)
            idem = req.headers.get("idempotency-key") or ""
            if idem and idem in self.jobs:          # the same request again: the job it made before, 200, not billed
                return httpx.Response(200, json=self._job(self.jobs[idem], "queued"), request=req)
            uid = f"ix_{len(self.jobs) + 1}"
            self.jobs[idem or uid] = uid
            return httpx.Response(202, json=self._job(uid, "queued"), request=req)
        if path.startswith("/v1/indexer/jobs/ix_") and not path.endswith("/result"):
            return httpx.Response(200, json=self._job(path.rsplit("/", 1)[1], self.job_state), request=req)
        if path.startswith("/v1/indexer/jobs/ix_") and path.endswith("/result"):
            from test_plan_indexer_client import RESULT
            return httpx.Response(200, json=RESULT, request=req)
        return httpx.Response(404, request=req)


def test_the_job_carries_every_file_under_files_as_the_platform_reads_it(project, monkeypatch):
    d, files = project
    plat = Platform()
    monkeypatch.setattr(kentucky_ai.httpx, "request", plat)
    led = pic.ledger(d)
    led["files"][files[0]["sha256"]] = {"name": "R101.pdf", "kinds": ["auto"]}    # "sent before" never skips the bytes
    uid = pic._start_job(d, "auto", files, led)
    assert uid == "ix_1" and len(plat.posts) == 1, "the platform's job id is read from its own body"
    fields, sent = plat.posts[0]
    assert sent == [("R101.pdf", b"%PDF-1.4 fictional roof plan")]
    assert fields["kind"] == "auto"


def test_a_refused_job_is_asked_once_and_says_the_platforms_reason(project, monkeypatch):
    d, files = project
    plat = Platform(create_status=400, message='Send PDF files <b>in</b> "files".\x07')
    monkeypatch.setattr(kentucky_ai.httpx, "request", plat)
    g = d / "index" / "g.json.gz"
    for _ in range(5):                              # the app polls the set's status: a refusal is never sent again
        assert pic.index_plans("p1", d, files, index_version=1, graph_path=g) is None
    assert len(plat.posts) == 1, "a 400 makes exactly one request"
    st = pic.status(d, files)
    assert st["state"] == "error" and pic.blocked(d, files)
    assert st["message"].startswith("The Plan Indexer refused this file: ") and "<b>" not in st["message"]
    assert '"files"' in st["message"] and "\x07" not in st["message"]


def test_a_busy_platform_is_waited_out_as_it_asks(project, monkeypatch):
    d, files = project
    plat = Platform(create_status=429, retry_after=60)
    monkeypatch.setattr(kentucky_ai.httpx, "request", plat)
    g = d / "index" / "g.json.gz"
    now = [1_000_000.0]
    monkeypatch.setattr(pic.time, "time", lambda: now[0])
    monkeypatch.setattr(pic.time, "sleep", lambda s: None)
    pic.index_plans("p1", d, files, index_version=1, graph_path=g)
    entry = next(iter(pic.ledger(d)["sets"].values()))
    assert entry["retry_at"] == pytest.approx(now[0] + 60) and not entry["final"]
    now[0] += 59
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=g) is None
    assert len(plat.posts) == 1, "nothing is sent before the platform's Retry-After"
    plat.create_status = None                        # the platform has room again
    now[0] += 2
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=g) is not None
    assert len(plat.posts) == 2 and pic.status(d, files)["state"] == "ready"


def test_a_failing_platform_backs_off_doubling_and_gives_up(project, monkeypatch):
    d, files = project
    plat = Platform(create_status=503)
    monkeypatch.setattr(kentucky_ai.httpx, "request", plat)
    monkeypatch.setattr(pic.random, "uniform", lambda a, b: 1.0)
    g = d / "index" / "g.json.gz"
    now = [1_000_000.0]
    monkeypatch.setattr(pic.time, "time", lambda: now[0])
    waits = []
    for _ in range(pic.RETRY_ATTEMPTS + 3):
        pic.index_plans("p1", d, files, index_version=1, graph_path=g)
        entry = next(iter(pic.ledger(d)["sets"].values()))
        if entry.get("final"):
            break
        waits.append(entry["retry_at"] - now[0])
        now[0] = entry["retry_at"] + 0.01
    assert waits[:4] == [2.0, 4.0, 8.0, 16.0] and max(waits) <= pic.RETRY_MAX_S
    assert len(plat.posts) == pic.RETRY_ATTEMPTS, "a capped number of tries, then it stops"
    assert entry["final"] and "gave up" in pic.status(d, files)["message"]


def test_retry_wait_honours_retry_after_and_caps_it():
    assert pic.retry_wait(1, 30) == 30
    assert pic.retry_wait(1, 10_000) == pic.RETRY_MAX_S
    assert 1.6 <= pic.retry_wait(1) <= 2.4 and pic.retry_wait(40) <= pic.RETRY_MAX_S


def test_a_set_read_on_the_platform_lands_ready_and_a_resend_is_the_same_job(project, monkeypatch):
    """The platform answers {"id", "state"}: the app follows that job to its result (live 2026-11-21 the app read "uid"
    and "status", lost the job the platform took, and would have started a new billed job on every back-off)."""
    d, files = project
    plat = Platform()
    monkeypatch.setattr(kentucky_ai.httpx, "request", plat)
    g = d / "index" / "g.json.gz"
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=g) is not None
    assert pic.status(d, files)["state"] == "ready"
    led = pic.ledger(d)
    pic._start_job(d, "auto", files, led)            # sent again (a lost answer): the platform's job it made before
    assert len(plat.jobs) == 1 and len(plat.posts) == 2
    pic.forget_set(d)                                 # a re-read the person asked for is a new job
    pic._start_job(d, "auto", files, pic.ledger(d))
    assert len(plat.jobs) == 2


def test_a_job_the_platform_failed_says_its_reason_and_is_not_sent_again(project, monkeypatch):
    d, files = project
    plat = Platform(job_state="failed", job_error="These files have no readable pages.")
    monkeypatch.setattr(kentucky_ai.httpx, "request", plat)
    g = d / "index" / "g.json.gz"
    for _ in range(3):
        assert pic.index_plans("p1", d, files, index_version=1, graph_path=g) is None
    assert len(plat.posts) == 1
    assert pic.status(d, files)["message"] == "The Plan Indexer could not read this set: These files have no readable pages."


def test_a_file_added_to_a_read_set_names_what_was_read_so_only_its_pages_are_read_again(project, monkeypatch):
    """Live test 2026-12-14: a 1-page file added to a read 45-sheet set re-read (and billed) the whole set. Every file's
    bytes still go (the platform builds the set's graph from what it is sent), but the job says which files an earlier
    job read, which are new, and that job, so only the new pages are read and billed; the app's own quote counts only
    the new pages."""
    d, files = project
    plat = Platform()
    monkeypatch.setattr(kentucky_ai.httpx, "request", plat)
    monkeypatch.setattr(pic, "_pages_stored", lambda project_dir, sha: sha == files[0]["sha256"])
    g = d / "index" / "g.json.gz"
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=g) is not None
    first = json.loads(plat.posts[0][0].get("options") or "{}")
    assert "read_before" not in first, "a first read names nothing read before"
    added = b"%PDF-1.4 fictional enlarged plan"
    (d / "source" / "A501.pdf").write_bytes(added)
    both = files + [{"name": "A501.pdf", "sha256": hashlib.sha256(added).hexdigest()}]
    assert [f["name"] for f in pic.new_files(d, both)] == ["A501.pdf"]
    pic.index_plans("p1", d, both, index_version=1, graph_path=g)
    fields, sent = plat.posts[-1]
    assert sorted(n for n, _ in sent) == ["A501.pdf", "R101.pdf"], "the platform still gets every file's bytes"
    opts = json.loads(fields["options"])
    assert opts["read_before"] == [{"name": "R101.pdf", "sha256": files[0]["sha256"]}]
    assert opts["new_files"] == [both[1]["sha256"]]
    assert opts["previous_job"] == "ix_1"


def test_the_quote_for_an_added_file_is_its_pages_only(project, monkeypatch, tmp_path):
    import plan_index
    d, files = project
    added = {"name": "A501.pdf", "sha256": "b" * 64, "pages": 1}
    monkeypatch.setattr(pic, "new_files", lambda project_dir, fs: [added])
    assert plan_index._new_pages(d, files + [added], 46) == 1
    monkeypatch.setattr(pic, "new_files", lambda project_dir, fs: list(fs))
    assert plan_index._new_pages(d, files + [added], 46) == 46, "nothing read before: the whole set"


def test_a_file_taken_out_of_a_read_set_leaves_it_read_with_no_new_job(project, monkeypatch):
    """Live test r30 (item 13c): removing a file from a read set gave the files left a new set key the ledger had never
    seen: "pending", so the set read stale and the Documents banner said it was reading (or asked for a card, or for the
    price of 0 new pages) and stayed. Every file left was read by a ready job: it is ready, and nothing is sent."""
    d, files = project
    plat = Platform()
    monkeypatch.setattr(kentucky_ai.httpx, "request", plat)
    monkeypatch.setattr(pic, "_pages_stored", lambda project_dir, sha: True)
    other = b"%PDF-1.4 fictional wrong job"
    (d / "source" / "Wrong.pdf").write_bytes(other)
    both = files + [{"name": "Wrong.pdf", "sha256": hashlib.sha256(other).hexdigest()}]
    g = d / "index" / "g.json.gz"
    assert pic.index_plans("p1", d, both, index_version=1, graph_path=g) is not None
    assert pic.status(d, both)["state"] == "ready" and len(plat.posts) == 1
    # Remove "Wrong.pdf": the file left was read, so the set is read
    assert pic.read_already(d, files)
    assert pic.status(d, files)["state"] == "ready"
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=g) is None
    assert len(plat.posts) == 1, "no job for a set with nothing new"
    # a file nobody read is new: sent as before
    added = b"%PDF-1.4 fictional enlarged plan"
    (d / "source" / "A501.pdf").write_bytes(added)
    plus = files + [{"name": "A501.pdf", "sha256": hashlib.sha256(added).hexdigest()}]
    assert not pic.read_already(d, plus)
    assert pic.status(d, plus)["state"] == "pending"
