"""A Plan Indexer job that fails as it starts (local server signed in, 2026-12-15: a plan with no recorded answer): the pass
caught the start's exception, but the set's ledger never heard of it. The paid half stayed "pending" with no job, the
summary said "error" with no wait, and every status poll started another pass and answered "indexing" with that error:
the canvas kept its reading view up for good. Any failure at start (a network error, a 5xx, an exception the client did
not expect) is the set's failure: said as "error" with its retry wording, waited out, never an endless "indexing"."""
import hashlib

import pytest

import plan_index
import plan_indexer_client as pic
import store
from test_ka_account import _sign_in, client, platform  # noqa: F401  (the fake platform + a signed-in local app)

PDF = b"%PDF-1.4 fictional unrecorded plan"
FILES = [{"name": "UNRECORDED.pdf", "sha256": hashlib.sha256(PDF).hexdigest()}]


@pytest.fixture
def project(platform, client, monkeypatch):  # noqa: F811
    assert _sign_in(client, platform).status_code == 200
    pid = client.post("/api/projects", json={"name": "Fictional unrecorded plan"}).json()["id"]
    d = store.PROJECTS_DIR / pid
    (d / "source").mkdir(parents=True, exist_ok=True)
    (d / "source" / FILES[0]["name"]).write_bytes(PDF)
    monkeypatch.setattr(plan_index, "plan_files", lambda project_dir, record: [dict(f) for f in FILES])
    monkeypatch.setattr(plan_index, "running", lambda project_id: False)
    scheduled = []
    monkeypatch.setattr(plan_index, "schedule", lambda project_id, *a, **k: scheduled.append(project_id) or True)
    return pid, d, scheduled


def _no_record(*a, **k):
    raise LookupError("no recorded Plan Indexer job for files ['UNRECORDED.pdf']")


def _unreachable(*a, **k):
    raise ConnectionResetError("connection reset by peer")


def _broken(*a, **k):
    raise RuntimeError("an answer the client did not expect")


@pytest.mark.parametrize("how", ["standin", "network", "unexpected"])
def test_a_start_that_raises_reads_error_and_is_waited_out(client, project, monkeypatch, how):  # noqa: F811
    pid, d, scheduled = project
    monkeypatch.setattr(pic, "RETRY_FIRST_S", 60.0)               # the first back-off outlasts the polls below
    if how == "standin":
        monkeypatch.setattr(pic, "STANDIN", _no_record)
    else:
        monkeypatch.setattr(pic, "STANDIN", None)                  # the real client, against the fake platform
        monkeypatch.setattr(pic, "_no_card", lambda: False)
        monkeypatch.setattr(pic, "needs_cost_ok", lambda: False)
        monkeypatch.setattr(pic, "_start_job", _unreachable if how == "network" else _broken)
    plan_index._build(pid, d)
    got = pic.status(d, FILES)
    assert got["state"] == "error", got                            # never "pending" with no job behind it
    assert pic.retry_in(d, FILES) > 0
    out = plan_index.summary(pid, sheets=False)
    assert out["state"] == "error", out["state"]
    assert "It tries again in a minute" in out["error"]
    assert out.get("retry_in") and out["progress"] is None
    assert out["indexer"]["state"] == "error"
    for _ in range(3):                                             # the canvas polls: nothing starts another pass
        r = client.get(f"/api/projects/{pid}/plan-index?sheets=false").json()
        assert r["state"] == "error" and "It tries again in a minute" in r["error"]
    assert scheduled == []


def test_a_failed_start_is_tried_again_after_its_wait_and_then_reads(client, project, monkeypatch):  # noqa: F811
    pid, d, scheduled = project
    monkeypatch.setattr(pic, "STANDIN", _no_record)
    now = [1_000_000.0]
    monkeypatch.setattr(pic.time, "time", lambda: now[0])
    plan_index._build(pid, d)
    assert pic.status(d, FILES)["state"] == "error" and pic.blocked(d, FILES)
    now[0] += pic.RETRY_MAX_S + 1                                  # its back-off is over: the next pass asks again
    assert not pic.blocked(d, FILES)
    monkeypatch.setattr(pic, "STANDIN", lambda *a, **k: {"pages": {}, "graph": None})
    monkeypatch.setattr(pic, "store_result", lambda *a, **k: {})
    plan_index._build(pid, d)
    assert pic.status(d, FILES)["state"] == "ready"


def test_a_pass_that_fails_outside_the_client_is_waited_out_too(client, project, monkeypatch):  # noqa: F811
    pid, d, scheduled = project
    monkeypatch.setattr(pic, "index_plans", _broken)
    plan_index._build(pid, d)
    out = plan_index.summary(pid, sheets=False)
    assert out["state"] == "error" and out["error"] and out["progress"] is None
    assert 0 < out["retry_in"] <= plan_index.PASS_RETRY_S
    for _ in range(3):
        assert client.get(f"/api/projects/{pid}/plan-index?sheets=false").json()["state"] == "error"
    assert scheduled == []
