"""Anonymous product events for the platform's funnel (app_events.py): sent only from the desktop app while "What OpenTakeoff sends"
is on (the same choice and install ID as the update check), only the event name and day, batched, kept on disk while offline, and
gone when the choice is turned off."""
import json
import uuid

import pytest
from fastapi.testclient import TestClient

import app_events
import main


class _Resp:
    def __init__(self, status):
        self.status_code = status


@pytest.fixture
def desk(monkeypatch, tmp_path):
    """A desktop app with sending on, and a fake platform that records what it is sent (nothing leaves the machine)."""
    iid = str(uuid.uuid4())
    (tmp_path / "desktop.json").write_text(json.dumps({"install_id": iid, "workspace": "/w"}))
    monkeypatch.setenv("OTP_DESKTOP_SETTINGS", str(tmp_path / "desktop.json"))
    monkeypatch.setattr(app_events, "flush_soon", lambda delay=0: None)     # tests flush by hand
    sent, answer = [], {"status": 200}

    def post(url, headers, body):
        if answer["status"] == "offline":
            raise OSError("network down")
        sent.append({"url": url, "headers": dict(headers), "body": body})
        return _Resp(answer["status"])
    monkeypatch.setattr(app_events, "_post", post)
    monkeypatch.setattr(app_events, "_token", lambda: "")
    return {"iid": iid, "sent": sent, "answer": answer, "dir": tmp_path}


def _queue(d):
    p = d["dir"] / app_events.QUEUE_NAME
    return json.loads(p.read_text()) if p.exists() else None


def test_nothing_outside_the_desktop_app_or_with_sending_off(monkeypatch, tmp_path):
    monkeypatch.delenv("OTP_DESKTOP_SETTINGS", raising=False)
    assert app_events.track("project_created") is False and app_events.flush().get("off")
    (tmp_path / "desktop.json").write_text(json.dumps({"send_install_id": False}))
    monkeypatch.setenv("OTP_DESKTOP_SETTINGS", str(tmp_path / "desktop.json"))
    assert app_events.track("project_created") is False
    assert not (tmp_path / app_events.QUEUE_NAME).exists()


def test_once_a_day_first_ones_once_ever_and_only_known_names(desk):
    assert app_events.track("project_created") is True
    assert app_events.track("project_created") is False                     # the same day again: nothing new
    assert app_events.track("first_launch") is True and app_events.track("first_launch") is False
    assert app_events.track("opened Smith Residence.pdf") is False          # not on the list: never queued
    q = _queue(desk)
    assert [e["event"] for e in q["pending"]] == ["project_created", "first_launch"] and q["once"] == ["first_launch"]
    q["last"] = {}                                                          # a new day: project_created again, first_launch never
    (desk["dir"] / app_events.QUEUE_NAME).write_text(json.dumps(q))
    assert app_events.track("project_created") is True and app_events.track("first_launch") is False


def test_a_batch_carries_the_install_id_and_event_names_only(desk, monkeypatch):
    monkeypatch.setattr(app_events, "_token", lambda: "app-token-1")
    for e in ("first_launch", "project_created", "assistant_used"):
        app_events.track(e)
    out = app_events.flush()
    assert out == {"sent": 3, "pending": 0}
    (req,) = desk["sent"]
    assert req["url"].endswith("/v1/app/events")
    assert req["headers"]["X-OT-Install"] == desk["iid"] and req["headers"]["Authorization"] == "Bearer app-token-1"
    assert [set(e) for e in req["body"]["events"]] == [{"event", "day"}] * 3 and set(req["body"]) == {"events"}
    assert "/w" not in json.dumps(req)                                      # nothing from the workspace


def test_offline_keeps_the_queue_until_the_platform_takes_it(desk):
    app_events.track("project_created")
    desk["answer"]["status"] = "offline"
    assert app_events.flush()["pending"] == 1
    desk["answer"]["status"] = 503
    assert app_events.flush() == {"sent": 0, "pending": 1, "error": "503"}
    desk["answer"]["status"] = 429
    assert app_events.flush()["pending"] == 1
    desk["answer"]["status"] = 200
    assert app_events.flush() == {"sent": 1, "pending": 0}
    app_events.track("assistant_used")
    desk["answer"]["status"] = 400                                          # a batch it will never take is dropped, not resent forever
    assert app_events.flush()["pending"] == 0


def test_old_events_are_dropped_and_the_queue_is_bounded(desk):
    p = desk["dir"] / app_events.QUEUE_NAME
    p.write_text(json.dumps({"pending": [{"event": "project_created", "day": "2020-01-01"}], "once": [], "last": {}}))
    app_events.track("assistant_used")
    assert [e["event"] for e in _queue(desk)["pending"]] == ["assistant_used"]
    assert len(app_events._fresh([{"event": "assistant_used", "day": "2999-01-01"}] * 500)) == app_events.MAX_QUEUE


def test_turning_sending_off_deletes_the_queue(desk):
    app_events.track("project_created")
    assert _queue(desk)
    client = TestClient(main.app)
    client.post("/api/desktop/usage", json={"send_install_id": False})
    assert _queue(desk) is None and app_events.track("project_created") is False


def test_the_app_sends_them_from_where_they_happen(desk):
    """Creating a project, freezing an estimate version and the first launch queue their event (and nothing about the project)."""
    client = TestClient(main.app)
    app_events.on_start()
    r = client.post("/api/projects", json={"name": "Smith Residence", "gc": "Acme GC", "market": "Austin"})
    assert r.status_code == 200, r.text
    events = [e["event"] for e in _queue(desk)["pending"]]
    assert events[:2] == ["first_launch", "project_created"]
    assert "Smith" not in json.dumps(_queue(desk)) and "Acme" not in json.dumps(_queue(desk))


def test_funnel_events_carry_only_a_fixed_feature_and_go_once(desk, monkeypatch):
    monkeypatch.setattr(app_events, "_shown", set())
    monkeypatch.setattr(app_events, "_got", set())
    monkeypatch.setattr(app_events, "_company", lambda: "co1")
    assert app_events.track("paywall_shown") is False and app_events.track("paywall_shown", "teams") is False
    assert app_events.track("project_created", "model") is False            # a feature rides only the two funnel events
    assert app_events.paywall_shown("model") is True and app_events.paywall_shown("model") is False   # once per session
    assert app_events.first_paid_result("indexer") is True and app_events.first_paid_result("indexer") is False
    assert app_events.first_paid_result("assistant") is True
    monkeypatch.setattr(app_events, "_got", set())                           # a new run of the app: still once per company
    assert app_events.first_paid_result("indexer") is False
    monkeypatch.setattr(app_events, "_company", lambda: "co2")
    assert app_events.first_paid_result("indexer") is True                   # another company on this machine: its own first
    app_events.flush()
    got = [(e["event"], e.get("feature")) for e in desk["sent"][0]["body"]["events"]]
    assert got == [("paywall_shown", "model"), ("first_paid_result", "indexer"), ("first_paid_result", "assistant"),
                   ("first_paid_result", "indexer")]
    assert len(got) == 4 and all(f in app_events.FEATURES for _, f in got)
