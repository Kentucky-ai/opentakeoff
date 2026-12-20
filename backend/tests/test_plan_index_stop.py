"""Stop indexing (POST /api/projects/{id}/plan-index/stop): the Plan Indexer is billed per page, so a person who uploaded
the wrong set can stop its queued or running job (POST /api/ka/v1/indexer/jobs/{uid}/cancel). The set then reads
"Indexing stopped — not charged" with Index again, and nothing sends it again on its own. 409 not_cancellable (the job
already finished) shows the result; 403 cancel_not_allowed says who can stop it.

Against the fake platform's indexer job routes (tests/fake_ka_platform.py index_job_route)."""
import hashlib

import pytest

import plan_index
import plan_indexer_client as pic
import store
from test_ka_account import _sign_in, client, platform  # noqa: F401  (the fake platform + a signed-in local app)

PDF = b"%PDF-1.4 fictional wrong set"
FILES = [{"name": "WRONG-SET.pdf", "sha256": hashlib.sha256(PDF).hexdigest()}]


@pytest.fixture
def project(platform, client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pic, "STANDIN", None)            # the real client, against the fake platform
    assert _sign_in(client, platform).status_code == 200
    pid = client.post("/api/projects", json={"name": "Fictional wrong upload"}).json()["id"]
    d = store.PROJECTS_DIR / pid
    (d / "source").mkdir(parents=True, exist_ok=True)
    (d / "source" / FILES[0]["name"]).write_bytes(PDF)
    monkeypatch.setattr(plan_index, "plan_files", lambda project_dir, record: [dict(f) for f in FILES])
    scheduled = []
    monkeypatch.setattr(plan_index, "schedule", lambda project_id, *a, **k: scheduled.append(project_id) or True)
    return pid, d, scheduled


def _pending(platform, d, status="queued", owner="pat"):
    uid = f"job_{len(platform.index_jobs) + 1}"
    platform.index_jobs[uid] = {"status": status, "owner": owner}
    led = pic.ledger(d)
    led["sets"] = {pic.set_key(FILES): {"state": "pending", "uid": uid, "at": 1.0}}
    pic._save_ledger(d, led)
    return uid


@pytest.mark.parametrize("job_status", ["queued", "running"])
def test_stop_cancels_the_job_and_the_set_reads_stopped_not_charged(platform, client, project, job_status):
    pid, d, scheduled = project
    uid = _pending(platform, d, job_status)
    r = client.post(f"/api/projects/{pid}/plan-index/stop")
    assert r.status_code == 200, r.text
    assert r.json()["stop"] == "stopped" and r.json()["state"] == "stopped"
    assert platform.index_jobs[uid]["status"] == "cancelled"
    assert ("POST", f"/api/ka/v1/indexer/jobs/{uid}/cancel", 200) in platform.request_log
    st = pic.status(d, FILES)
    assert st["state"] == "stopped" and st["message"] == "Indexing stopped — not charged"
    assert client.get(f"/api/projects/{pid}/plan-index?sheets=false").json()["state"] == "stopped"
    assert scheduled == []


def test_a_job_that_already_finished_answers_409_and_its_result_is_fetched(platform, client, project):
    pid, d, scheduled = project
    uid = _pending(platform, d, "done")
    r = client.post(f"/api/projects/{pid}/plan-index/stop")
    assert r.status_code == 200 and r.json()["stop"] == "finished"
    assert ("POST", f"/api/ka/v1/indexer/jobs/{uid}/cancel", 409) in platform.request_log
    assert pic.status(d, FILES)["state"] == "pending"      # not stopped: the pass fetches the answer
    assert scheduled == [pid]


def test_someone_elses_job_says_who_can_stop_it(platform, client, project):
    pid, d, scheduled = project
    platform.users["sam"] = {**platform.users["pat"], "name": "Sam Member", "email": "sam@example.test"}
    uid = _pending(platform, d, "running", owner="sam")
    r = client.post(f"/api/projects/{pid}/plan-index/stop")
    assert r.status_code == 403
    assert r.json()["detail"] == {"code": "cancel_not_allowed", "message": "Only the person who started it or an admin can stop it."}
    assert platform.index_jobs[uid]["status"] == "running" and pic.status(d, FILES)["state"] == "pending"


def test_nothing_to_stop_is_said(platform, client, project):
    pid, d, scheduled = project
    r = client.post(f"/api/projects/{pid}/plan-index/stop")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_running"


def test_a_stopped_set_is_never_sent_again_until_index_again(platform, client, project, monkeypatch):
    pid, d, scheduled = project
    monkeypatch.setattr(pic, "SET_TIMEOUT_S", 0.1)        # the new job stays queued on the fake: the pass resumes it later
    _pending(platform, d, "queued")
    assert client.post(f"/api/projects/{pid}/plan-index/stop").status_code == 200
    record = store.get_project(pid)
    assert plan_index.is_stale(d, record) is False                      # the stale-set sweeps leave it alone
    jobs_before = len(platform.index_jobs)
    graph = d / "index" / "g.json.gz"
    assert pic.index_plans(pid, d, FILES, index_version=1, graph_path=graph) is None
    assert len(platform.index_jobs) == jobs_before                        # nothing was sent
    assert not [x for x in platform.request_log if x[:2] == ("POST", "/api/ka/v1/indexer/jobs")]
    # Index again: the stop is forgotten and the set is read
    r = client.post(f"/api/projects/{pid}/plan-index/rebuild")
    assert r.status_code == 200 and scheduled == [pid]
    assert pic.status(d, FILES)["state"] == "pending"
    pic.index_plans(pid, d, FILES, index_version=1, graph_path=graph)
    assert len(platform.index_jobs) == jobs_before + 1                    # sent again, on the person's word


def test_a_job_cancelled_while_the_pass_waits_on_it_reads_stopped_not_failed(platform, client, project, monkeypatch):
    """A teammate (or this person, from another window) stopped the job while the index pass was polling it."""
    pid, d, scheduled = project
    uid = _pending(platform, d, "running")
    platform.index_jobs[uid]["status"] = "cancelled"
    monkeypatch.setattr(pic, "SET_TIMEOUT_S", 5)
    assert pic.index_plans(pid, d, FILES, index_version=1, graph_path=d / "index" / "g.json.gz") is None
    assert pic.status(d, FILES)["state"] == "stopped"


@pytest.mark.parametrize("job_status", ["running"])
def test_a_stopped_set_offers_read_this_set_with_its_price(platform, client, project, job_status):
    """Live test 2026-12-14: nothing in a project offered to run the Plan Indexer once it had not run. A stopped set's summary
    carries this set's price for Documents' "Read this set", which reads it again through plan-index/rebuild."""
    pid, d, scheduled = project
    _pending(platform, d, job_status)
    assert client.post(f"/api/projects/{pid}/plan-index/stop").status_code == 200
    body = client.get(f"/api/projects/{pid}/plan-index?sheets=false").json()
    assert body["state"] == "stopped"
    q = body["quote"]
    assert q["pages"] == body["pages_new"] and float(q["usd"]) > 0 and q["drawing_page_usd"]
    r = client.post(f"/api/projects/{pid}/plan-index/rebuild")
    assert r.status_code == 200 and r.json()["state"] == "indexing" and "quote" not in r.json()
