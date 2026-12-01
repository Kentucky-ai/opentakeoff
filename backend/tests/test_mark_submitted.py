"""'I sent it: record the bid as submitted' respects the client-document gate (redesign v2 §4, audit S1).

Before, one click set Submitted, locked the estimate and froze "Bid #1" with three blockers open and no confirmation.
Now POST /mark-submitted runs bid_gate.for_project: open blockers refuse (only an admin with a typed reason records it,
and the reason is logged), open warnings must be acknowledged, and an already-sent bid is refused."""
import pytest
from fastapi.testclient import TestClient

import bid_gate
import main
import store
import users


@pytest.fixture
def client(tmp_path, monkeypatch):
    import config
    import plan_index
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    (tmp_path / "projects").mkdir()
    monkeypatch.setattr(plan_index, "schedule", lambda pid: None)
    return TestClient(main.app)


def _gate(monkeypatch, blockers=(), warnings=()):
    item = lambda key, sev: {"key": key, "severity": sev, "label": key, "detail": key, "fix": {"tab": "estimate"}}
    monkeypatch.setattr(bid_gate, "for_project", lambda pid, **kw: {
        "blockers": [item(k, "block") for k in blockers], "warnings": [item(k, "warn") for k in warnings]})


def _pid():
    return store.create_project("Fictional Clinic", gc="Fictional Builders")["id"]


def test_open_blockers_refuse_and_nothing_changes(client, monkeypatch):
    _gate(monkeypatch, blockers=["placeholder_prices", "unpriced"])
    pid = _pid()
    r = client.post(f"/api/projects/{pid}/mark-submitted", json={})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "not_ready"
    assert r.json()["detail"]["blockers"] == ["placeholder_prices", "unpriced"]
    assert store.get_project(pid).get("status") != "submitted"


def test_only_an_admin_with_a_reason_records_it_over_blockers_and_it_is_logged(client, monkeypatch):
    _gate(monkeypatch, blockers=["unpriced"])
    pid = _pid()
    estimator = TestClient(main.app)
    estimator.cookies.set("spline_session", users.make_token("Sam Estimator"))
    no = estimator.post(f"/api/projects/{pid}/mark-submitted", json={"override_reason": "The GC took the number by phone"})
    assert no.status_code == 403 and store.get_project(pid).get("status") != "submitted"
    short = client.post(f"/api/projects/{pid}/mark-submitted", json={"override_reason": "ok"})
    assert short.status_code == 422
    ok = client.post(f"/api/projects/{pid}/mark-submitted", json={"override_reason": "The GC took the number by phone"})
    assert ok.status_code == 200, ok.text
    rec = store.get_project(pid)
    assert rec["status"] == "submitted"
    assert rec["readiness_overrides"][-1]["purpose"] == "mark_submitted"
    assert rec["readiness_overrides"][-1]["blockers"] == ["unpriced"]
    assert rec["submission_check"]["override"] is True


def test_warnings_must_be_acknowledged(client, monkeypatch):
    _gate(monkeypatch, warnings=["header_fields"])
    pid = _pid()
    r = client.post(f"/api/projects/{pid}/mark-submitted", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "warnings_unacknowledged"
    assert r.json()["detail"]["warnings"] == ["header_fields"]
    ok = client.post(f"/api/projects/{pid}/mark-submitted", json={"acknowledge_warnings": True})
    assert ok.status_code == 200
    rec = store.get_project(pid)
    assert rec["status"] == "submitted" and rec["submission_check"]["acknowledged"] == ["header_fields"]


def test_a_clear_bid_records_and_a_sent_bid_is_not_sent_twice(client, monkeypatch):
    _gate(monkeypatch)
    pid = _pid()
    assert client.post(f"/api/projects/{pid}/mark-submitted", json={}).status_code == 200
    assert store.get_project(pid)["status"] == "submitted"
    again = client.post(f"/api/projects/{pid}/mark-submitted", json={"acknowledge_warnings": True})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "already_submitted"


def test_unknown_project_404(client, monkeypatch):
    _gate(monkeypatch)
    assert client.post("/api/projects/ghost/mark-submitted", json={}).status_code == 404


def test_the_fictional_sample_cannot_be_recorded_sent_won_or_lost(client, monkeypatch):
    # e2e round 4: the tour's sample (is_demo) is never one of the company's bids
    _gate(monkeypatch)
    pid = _pid()
    store.update_project(pid, is_demo=True)
    for path, body in (("mark-submitted", {}), ("status", {"status": "submitted"}), ("status", {"status": "won"}),
                       ("status", {"status": "lost"}), ("accept-bid", {"award_total": 1000})):
        r = client.post(f"/api/projects/{pid}/{path}", json=body)
        assert r.status_code == 409, (path, body, r.text)
        assert r.json()["detail"]["code"] == "sample_project"
    assert store.get_project(pid).get("status") not in ("submitted", "won", "lost")
    # its ordinary working statuses still change
    assert client.post(f"/api/projects/{pid}/status", json={"status": "in_review"}).status_code == 200
