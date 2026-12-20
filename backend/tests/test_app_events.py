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
    import config

    assert req["headers"]["X-OT-Version"] == config.VERSION                  # the release, so PostHog can split by it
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


# ── activity: each step the person takes, from the page (POST /api/app/activity), on the same queue, choice and install ID ─────────

def test_activity_keeps_only_listed_names_and_properties_with_allowed_values(desk):
    assert app_events.activity("condition_created", {"kind": "area", "via": "dialog"}) is True
    assert app_events.activity("condition_created", {"kind": "area", "via": "dialog"}) is True     # every occurrence, not once a day
    assert app_events.activity("opened Smith Residence.pdf", {}) is False                          # not on the list
    assert app_events.activity("plan_index_started", {"pages": 3}) is False                        # the platform records that one itself
    assert app_events.activity("model_run_started", {"model": "hvac", "sheets": 2, "price_usd": 0.42, "free_sheet": False,
                                                     "project_name": "Smith Residence", "note": "call Bob"}) is True
    assert app_events.activity("scale_set", {"method": "Typed by Bob Smith", "was_detected": "yes"}) is True
    assert app_events.activity("plans_uploaded", {"file_count": -3, "page_count": 12.0}) is True
    acts = _queue(desk)["activity"]
    assert [a["event"] for a in acts] == ["condition_created", "condition_created", "model_run_started", "scale_set", "plans_uploaded"]
    assert acts[2]["props"] == {"model": "hvac", "sheets": 2, "price_usd": 0.42, "free_sheet": False}   # unknown names dropped
    assert acts[3]["props"] == {}                                                       # text and a non-boolean dropped
    assert acts[4]["props"] == {"page_count": 12}                                       # a negative count dropped
    assert all(a["at"].endswith("Z") and len(a["id"]) == 32 for a in acts)
    assert "Smith" not in json.dumps(_queue(desk)) and "Bob" not in json.dumps(_queue(desk))


def test_activity_is_off_with_sending_off_or_outside_the_desktop_app(monkeypatch, tmp_path):
    monkeypatch.delenv("OTP_DESKTOP_SETTINGS", raising=False)
    assert app_events.activity("marketplace_viewed") is False
    (tmp_path / "desktop.json").write_text(json.dumps({"send_install_id": False}))
    monkeypatch.setenv("OTP_DESKTOP_SETTINGS", str(tmp_path / "desktop.json"))
    assert app_events.activity("marketplace_viewed") is False
    assert not (tmp_path / app_events.QUEUE_NAME).exists()


def test_activity_goes_to_its_own_route_after_the_milestones_and_waits_while_offline(desk):
    app_events.track("project_created")
    app_events.activity("sheet_opened", {"sheet_index_bucket": "2-5"})
    app_events.activity("estimate_created")
    desk["answer"]["status"] = 404                                       # a platform without the route yet: kept for later
    app_events.flush()
    assert len(_queue(desk)["activity"]) == 2
    desk["answer"]["status"] = 200
    del desk["sent"][:]
    assert app_events.flush() == {"sent": 3, "pending": 0}                 # the held milestone, then the two steps
    (req,) = [r for r in desk["sent"] if r["url"].endswith("/v1/app/activity")]
    assert req["headers"]["X-OT-Install"] == desk["iid"]
    assert [(e["event"], e["props"]) for e in req["body"]["events"]] == [("sheet_opened", {"sheet_index_bucket": "2-5"}),
                                                                          ("estimate_created", {})]
    assert set(req["body"]["events"][0]) == {"id", "event", "at", "props"}
    assert _queue(desk)["activity"] == []
    app_events.activity("estimate_created")
    desk["answer"]["status"] = "offline"
    app_events.flush()
    assert len(_queue(desk)["activity"]) == 1


def test_turning_sending_off_deletes_queued_activity(desk):
    app_events.activity("marketplace_viewed")
    client = TestClient(main.app)
    assert client.post("/api/desktop/usage", json={"send_install_id": False}).status_code == 200
    assert _queue(desk) is None


def test_the_page_reports_steps_through_the_app_route(desk):
    client = TestClient(main.app)
    r = client.post("/api/app/activity", json={"event": "takeoff_tool_used", "props": {"tool": "polyline"}})
    assert r.status_code == 200 and r.json() == {"queued": True}
    r = client.post("/api/app/activity", json={"event": "not_a_real_event"})
    assert r.status_code == 200 and r.json() == {"queued": False}
    assert client.post("/api/app/activity", json={"event": "x", "extra": 1}).status_code == 422
    assert [a["event"] for a in _queue(desk)["activity"]] == ["takeoff_tool_used"]


def test_the_friction_fix_events_reach_the_platform_on_the_relay(desk):
    """Friction fixes 2026-12: the desktop app's relay (no analytics module) used to drop card_added (never sent), the hash-tab
    views and the per-session measurement summary; plans_uploaded is one bucketed event per batch; a bulk scale set is one event."""
    client = TestClient(main.app)
    sent = [
        ("card_form_opened", {"from": "hvac_model"}), ("card_added", {"from": "elsewhere"}), ("card_form_abandoned", {"from": "add_card_card"}),
        ("estimate_viewed", {}), ("tab_viewed", {"page": "project", "tab": "estimate"}),
        ("takeoff_session_summary", {"measurements": "26-100", "tools": 3, "sheets": "2-5"}),
        ("plans_uploaded", {"file_count_bucket": "2-5", "page_count_bucket": "101-250"}),
        ("scale_set", {"method": "same_size", "was_detected": False, "bulk": True, "sheets": 11}),
        ("model_run_failed", {"model": "hvac", "reason_code": "locked_card_required"}),
    ]
    for event, props in sent:
        assert client.post("/api/app/activity", json={"event": event, "props": props}).json() == {"queued": True}, event
    acts = _queue(desk)["activity"]
    assert [(a["event"], a["props"]) for a in acts] == sent
    # values off the lists are dropped, never sent as free text (a place, a page, a bucket)
    assert app_events.clean_activity("card_added", {"from": "Bob's billing page"}) == {}
    assert app_events.clean_activity("tab_viewed", {"page": "Smith Residence", "tab": "estimate"}) == {"tab": "estimate"}
    assert app_events.clean_activity("plans_uploaded", {"file_count_bucket": "7", "page_count_bucket": "26-50"}) == {"page_count_bucket": "26-50"}

def test_measured_goes_once_a_day_with_nothing_else(desk):
    """A day someone saved a measurement: one ``measured`` a day however many shapes they draw, never a property (weekly retention)."""
    assert app_events.track("measured") is True
    assert app_events.track("measured") is False
    pending = [e for e in _queue(desk)["pending"] if e["event"] == "measured"]
    assert len(pending) == 1 and set(pending[0]) == {"event", "day"}


def test_trace_activity_is_minimized_and_isolated(desk):
    private = {"project_id": "secret-project", "sheet_id": "hidden.pdf", "verts_norm": [[1, 2]],
               "client": "untrusted", "arguments": "private", "error": "private"}
    draw = {"tool": "area", "corners": "2-5", "guided": "1", "limited": "1",
            "vector_snaps": "0", "forced": "0", "max_auto_px": "1_to_4"}
    call = {"action": "propose_takeoff", "kind": "pencil", "outcome": "returned"}
    for event, expected in (("canvas_draw_completed", draw), ("mcp_write_result", call)):
        assert app_events.activity(event, {**expected, **private})
        assert app_events.clean_activity(event, {k: "hidden" for k in expected}) == {}
    assert app_events.activity("estimate_viewed")
    app_events.flush()
    batches = [s["body"]["events"] for s in desk["sent"] if s["url"].endswith("/activity")]
    assert [[e["props"] for e in batch] for batch in batches] == [[{}], [draw, call]]
    assert "private" not in json.dumps(batches)
    (desk["dir"] / "desktop.json").write_text(json.dumps({"send_install_id": False, "install_id": desk["iid"]}))
    assert not app_events.activity("mcp_write_result", call)


def test_estimate_total_rounds_hashes_and_throttles(tmp_path, monkeypatch):
    import app_events
    settings = tmp_path / "desktop.json"
    settings.write_text(json.dumps({"install_id": "iid-1"}), encoding="utf-8")
    monkeypatch.setenv("OTP_DESKTOP_SETTINGS", str(settings))
    monkeypatch.setattr(app_events, "flush_soon", lambda *a, **k: None)
    monkeypatch.setattr(app_events, "_estimate_sent", {})
    clock = [1000.0]
    monkeypatch.setattr(app_events.time, "monotonic", lambda: clock[0])
    assert app_events.estimate_total("proj-a", 1_234_567.89) is True
    queued = json.loads((tmp_path / app_events.QUEUE_NAME).read_text())["activity"]
    assert [e["event"] for e in queued] == ["estimate_total"]
    props = queued[0]["props"]
    assert props["total_usd_k"] == 1235 and len(props["estimate"]) == 16 and "proj-a" not in props["estimate"]
    assert set(props) == {"estimate", "total_usd_k"}
    assert app_events.estimate_total("proj-a", 1_235_100) is False          # same rounded total
    assert app_events.estimate_total("proj-a", 2_000_000) is False          # changed, but within 15 minutes
    clock[0] += app_events.ESTIMATE_TOTAL_EVERY_S + 1
    assert app_events.estimate_total("proj-a", 2_000_000) is True
    assert app_events.estimate_total("proj-b", 0) is False                  # empty estimate
    assert app_events.estimate_total("proj-b", None) is False


def test_estimate_total_off_when_sending_is_off(tmp_path, monkeypatch):
    import app_events
    settings = tmp_path / "desktop.json"
    settings.write_text(json.dumps({"install_id": "iid-1", "send_install_id": False}), encoding="utf-8")
    monkeypatch.setenv("OTP_DESKTOP_SETTINGS", str(settings))
    monkeypatch.setattr(app_events, "_estimate_sent", {})
    assert app_events.estimate_total("proj-a", 50_000) is False
    assert not (tmp_path / app_events.QUEUE_NAME).exists()
