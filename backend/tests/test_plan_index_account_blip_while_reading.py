"""A Plan Indexer job the platform is reading, while the app's own account check fails for a moment (timed run
2026-12-15: Foreman said "Your company doesn't have the Plan Indexer on" while the set was being read).

The check (kentucky_ai.require, also inside each call that polls the job) is the app's, not a refusal from the platform.
Noted as the platform's, one failed check held the set "locked" for REFUSED_RETRY_S after the account answered again:
the job unpolled, the summary "locked" while the platform read it. It is noted as the account's ("account"), which stands
only while the account says so, and never over a job the platform is reading: that set is "pending" with its job (read
there), and the next pass resumes it once the account answers."""
import hashlib
import time

import pytest

import kentucky_ai
import plan_index
import plan_indexer_client as pic
import plan_reading
import store
from test_ka_account import _sign_in, client, platform  # noqa: F401  (the fake platform + a signed-in local app)

PDF = b"%PDF-1.4 fictional plan read while the account blinks"
FILES = [{"name": "READING.pdf", "sha256": hashlib.sha256(PDF).hexdigest()}]


@pytest.fixture
def reading(platform, client, monkeypatch):  # noqa: F811
    assert _sign_in(client, platform).status_code == 200
    pid = client.post("/api/projects", json={"name": "Fictional blinking account"}).json()["id"]
    d = store.PROJECTS_DIR / pid
    (d / "source").mkdir(parents=True, exist_ok=True)
    (d / "source" / FILES[0]["name"]).write_bytes(PDF)
    monkeypatch.setattr(plan_index, "plan_files", lambda project_dir, record: [dict(f) for f in FILES])
    monkeypatch.setattr(plan_index, "running", lambda project_id: False)
    monkeypatch.setattr(plan_index, "schedule", lambda project_id, *a, **k: True)
    monkeypatch.setattr(pic, "STANDIN", None)
    led = pic.ledger(d)
    led["sets"] = {pic.set_key(FILES): {"state": "pending", "uid": "job_reading", "at": time.time()}}
    pic._save_ledger(d, led)
    return pid, d


def _blink(monkeypatch):
    """The account check answers "no Plan Indexer" (an account read that failed) until the returned stop() is called."""
    real_me, on = kentucky_ai.me, [True]

    def me(force=False):
        v = real_me(force)
        return {**v, "features": {**v["features"], "plan_indexer": False}} if on else v
    monkeypatch.setattr(kentucky_ai, "me", me)
    plan_reading.forget()
    return lambda: (on.clear(), plan_reading.forget())


@pytest.mark.plan_reading_locked   # the account is asked (no grant): it says the Plan Indexer is on, but for the blink
@pytest.mark.parametrize("where", ["pass-start", "job-poll"])
def test_a_failed_account_check_while_the_job_reads_is_not_a_platform_refusal(client, reading, monkeypatch, where):  # noqa: F811
    pid, d = reading
    if where == "job-poll":
        # the check fails inside the call that polls the job (kentucky_ai.call runs require() first)
        def run_job(*a, **k):
            stop = _blink(monkeypatch)
            run_job.stop = stop
            kentucky_ai.call(pic.FEATURE, "GET", "/v1/indexer/jobs/job_reading")
        monkeypatch.setattr(pic, "_run_job", run_job)
        assert pic.index_plans(pid, d, FILES, index_version=1, graph_path=d / "graph.json.gz") is None
        stop = run_job.stop
    else:
        stop = _blink(monkeypatch)
        monkeypatch.setattr(pic, "_run_job", lambda *a, **k: pytest.fail("nothing is asked while the account check fails"))
        assert pic.index_plans(pid, d, FILES, index_version=1, graph_path=d / "graph.json.gz") is None
    note = pic.ledger(d)["locked"]
    assert note["source"] == "account", note
    assert pic.ledger(d)["sets"][pic.set_key(FILES)]["uid"] == "job_reading", "the job is kept"
    # the platform is still reading the job it was sent: the set's Plan Indexer state says so (the summary is "locked"
    # while the account says so; the canvas tells Foreman it is reading: lib/indexWalk.js guideIndexState)
    got = pic.status(d, FILES)
    assert got["state"] == "pending" and got.get("job") == "job_reading", got
    r = client.get(f"/api/projects/{pid}/plan-index?sheets=false").json()
    assert r["state"] == "locked" and r["indexer"]["state"] == "pending" and r["indexer"]["job"] == "job_reading", r

    # the account answers again a moment later: the set is the job the platform is reading, never "locked"
    stop()
    assert plan_reading.allowed()
    got = pic.status(d, FILES)
    assert got["state"] == "pending" and got.get("job") == "job_reading", got
    assert client.get(f"/api/projects/{pid}/plan-index?sheets=false").json()["state"] != "locked"


@pytest.mark.plan_reading_locked
def test_a_refusal_from_the_platform_still_stands(client, reading, monkeypatch):  # noqa: F811
    pid, d = reading

    def refused(*a, **k):
        raise kentucky_ai.PaidFeatureLocked(pic.FEATURE, "Refused by the platform.", signed_in=True)
    monkeypatch.setattr(pic, "_run_job", refused)
    assert pic.index_plans(pid, d, FILES, index_version=1, graph_path=d / "graph.json.gz") is None
    assert pic.ledger(d)["locked"]["source"] == "platform"
    assert pic.status(d, FILES)["state"] == "locked", "the platform's refusal stands, job or not"


@pytest.mark.plan_reading_locked
def test_an_account_note_with_no_job_still_reads_locked(client, reading, monkeypatch):  # noqa: F811
    pid, d = reading
    led = pic.ledger(d)
    led["sets"] = {}
    pic._save_ledger(d, led)
    _blink(monkeypatch)
    assert pic.index_plans(pid, d, FILES, index_version=1, graph_path=d / "graph.json.gz") is None
    assert pic.ledger(d)["locked"]["source"] == "account"
    assert pic.status(d, FILES)["state"] == "locked"
