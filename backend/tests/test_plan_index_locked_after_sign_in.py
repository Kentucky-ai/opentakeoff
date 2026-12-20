"""A set the Plan Indexer's ledger calls "locked" (local server, 2026-12-15: a plan uploaded before sign-in, or right after
it while the account was still being read). The index pass noted "locked" in the set's ledger; after sign-in the account
had the Plan Indexer, so the summary was not locked, yet the client kept answering "locked" from that note. The files were
unread with no error: "stale", so every status poll ran a pass that read nothing and answered "indexing" for good.

A note that no longer holds is dropped (the next pass asks the Plan Indexer, once); a refusal that still holds is
"locked", with the free reader's results, and no poll runs a pass for it."""
import hashlib
import time

import pytest

import plan_index
import plan_indexer_client as pic
import store
from test_ka_account import _sign_in, client, platform  # noqa: F401  (the fake platform + a signed-in local app)

PDF = b"%PDF-1.4 fictional plan uploaded before sign-in"
FILES = [{"name": "BEFORE-SIGN-IN.pdf", "sha256": hashlib.sha256(PDF).hexdigest()}]


@pytest.fixture
def project(platform, client, monkeypatch):  # noqa: F811
    assert _sign_in(client, platform).status_code == 200
    pid = client.post("/api/projects", json={"name": "Fictional early upload"}).json()["id"]
    d = store.PROJECTS_DIR / pid
    (d / "source").mkdir(parents=True, exist_ok=True)
    (d / "source" / FILES[0]["name"]).write_bytes(PDF)
    monkeypatch.setattr(plan_index, "plan_files", lambda project_dir, record: [dict(f) for f in FILES])
    monkeypatch.setattr(plan_index, "running", lambda project_id: False)
    scheduled = []
    monkeypatch.setattr(plan_index, "schedule", lambda project_id, *a, **k: scheduled.append(project_id) or True)
    monkeypatch.setattr(pic, "RETRY_FIRST_S", 60.0)
    return pid, d, scheduled


def _locked(d, **note):
    led = pic.ledger(d)
    led["locked"] = {"signed_in": False, "at": time.time(), **note}
    pic._save_ledger(d, led)
    st = plan_index.state(d)
    st.update({"state": "locked", "progress": {"stage": "locked", "done": 0, "total": 0}})
    plan_index._save_state(d, st)


def _no_record(*a, **k):
    raise LookupError("no recorded Plan Indexer job for files ['BEFORE-SIGN-IN.pdf']")


@pytest.mark.parametrize("note", [{"source": "account"}, {}], ids=["account", "older-note"])
def test_a_lock_from_before_sign_in_is_asked_once_then_reads_terminal(client, project, monkeypatch, note):  # noqa: F811
    pid, d, scheduled = project
    _locked(d, **note)
    assert pic.status(d, FILES)["state"] == "pending"          # the note no longer holds: signed in with the Plan Indexer
    assert plan_index.free_reading(d, FILES)                   # the free reader answers until the Plan Indexer does
    client.get(f"/api/projects/{pid}/plan-index?sheets=false")
    assert scheduled and set(scheduled) == {pid}               # a pass, which asks the Plan Indexer
    scheduled.clear()
    monkeypatch.setattr(pic, "STANDIN", _no_record)
    plan_index._build(pid, d)
    assert "locked" not in pic.ledger(d)
    for _ in range(3):
        r = client.get(f"/api/projects/{pid}/plan-index?sheets=false").json()
        assert r["state"] == "error" and r.get("retry_in"), r
    assert scheduled == [], "no poll runs another pass"


@pytest.mark.parametrize("how", ["platform-refusal", "client-says-locked"])
def test_a_lock_that_holds_reads_locked_and_runs_no_pass(client, project, monkeypatch, how):  # noqa: F811
    pid, d, scheduled = project
    if how == "platform-refusal":
        _locked(d, source="platform", signed_in=True)          # the platform refused it a moment ago
    else:
        monkeypatch.setattr(pic, "status", lambda project_dir, files: {
            "state": "locked", "feature": "plan_indexer", "title": "Add Plan Indexer", "message": "", "signed_in": True})
    assert not plan_index.is_stale(d, {"source_files": FILES})
    for _ in range(3):
        r = client.get(f"/api/projects/{pid}/plan-index").json()
        assert r["state"] == "locked", r["state"]
        assert r["progress"] is None and r.get("locked")
        assert r["free_reading"]["source"] == "open_source_reader"
    assert scheduled == []
