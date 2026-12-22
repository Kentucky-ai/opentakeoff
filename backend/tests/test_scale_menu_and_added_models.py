"""Field report 2026-12-05: the canvas Scale menu showed 3/32" = 1'-0" while AI takeoff said the sheet had no confirmed
scale. The run's check counts any entry of the sheet that carries a scale (page one registered both bare and as "#1"
included). And the drawing models offered in the app are only the ones the company added in the Marketplace
(GET /api/ka/added-models). Fictional fixtures only."""
import pytest
from fastapi.testclient import TestClient

import config
import floor_auto
import main
import store


def test_a_scale_on_either_key_of_page_one_counts(monkeypatch):
    monkeypatch.setattr(store, "get_project", lambda pid: {"id": pid})
    ann = {"sheets": [{"sheet_id": "set.pdf#1"}, {"sheet_id": "set.pdf", "units_per_px": 0.074}, {"sheet_id": "set.pdf#7"},
                      {"sheet_id": "set.pdf#7", "units_per_px": 0.074,
                       "scale_origin": {"via": "standard_select", "confirmed": True}}]}
    monkeypatch.setattr(main, "_read_annotations", lambda pid: ann)
    assert floor_auto.scale_missing("p1", "set.pdf#1") is False   # a bare registration listed first no longer hides it
    assert floor_auto.scale_missing("p1", "set.pdf") is False
    assert floor_auto.scale_missing("p1", "set.pdf#7") is False   # a scaleless registration before the picked scale
    assert floor_auto.scale_missing("p1", "set.pdf#8") is True


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    return TestClient(main.app)


@pytest.mark.parametrize("have, want", [
    (set(), {"doors": False, "walls": False, "windows": False, "floors": False, "hvac": False, "sprinklers": False}),
    ({"doors"}, {"doors": True, "walls": False, "windows": False, "floors": False, "hvac": False, "sprinklers": False}),
    ({"hvac"}, {"doors": False, "walls": False, "windows": False, "floors": False, "hvac": True, "sprinklers": False}),
    ({"sprinklers"}, {"doors": False, "walls": False, "windows": False, "floors": False, "hvac": False, "sprinklers": True}),
    ({"doors", "walls", "windows", "floors", "hvac", "sprinklers"}, {"doors": True, "walls": True, "windows": True, "floors": True, "hvac": True, "sprinklers": True}),
])
def test_added_models_follow_the_companys_my_models(client, monkeypatch, have, want):
    import door_detect
    import floor_model
    import hvac_model
    import plan_models
    import sprinkler_model
    monkeypatch.setattr(hvac_model, "configured", lambda: "hvac" in have)
    monkeypatch.setattr(sprinkler_model, "configured", lambda: "sprinklers" in have)
    monkeypatch.setattr(door_detect, "status", lambda: {"available": "doors" in have})
    monkeypatch.setattr(plan_models, "status", lambda kind, fresh=False: {"available": kind in have})
    monkeypatch.setattr(floor_model, "configured", lambda: "floors" in have)
    got = client.get("/api/ka/added-models")
    assert got.status_code == 200 and got.json()["added"] == want


def test_an_unreadable_model_reads_as_not_added(client, monkeypatch):
    import door_detect
    import floor_model
    import hvac_model
    import plan_models
    import sprinkler_model
    monkeypatch.setattr(hvac_model, "configured", lambda: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setattr(sprinkler_model, "configured", lambda: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setattr(door_detect, "status", lambda: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setattr(plan_models, "status", lambda kind, fresh=False: {"available": False, "reason": "not_added"})
    monkeypatch.setattr(floor_model, "configured", lambda: (_ for _ in ()).throw(RuntimeError("offline")))
    assert client.get("/api/ka/added-models").json()["added"] == {"doors": False, "walls": False, "windows": False, "floors": False, "hvac": False, "sprinklers": False}


def test_floors_hvac_and_doors_carry_their_catalogue_price(client, monkeypatch):
    """Live e2e: the AI takeoff menu showed no price (and no "free") for Floors & Rooms, HVAC and Doors: their status
    reports no price, so the per-sheet price comes from the model's row in the company's tool catalogue."""
    import door_detect
    import floor_model
    import hvac_model
    import kentucky_ai
    import plan_models
    import sprinkler_model
    monkeypatch.setattr(hvac_model, "configured", lambda: True)
    monkeypatch.setattr(sprinkler_model, "configured", lambda: False)
    monkeypatch.setattr(hvac_model, "HVAC_SLUG", lambda: "hvac-fictional")
    monkeypatch.setattr(floor_model, "configured", lambda: True)
    monkeypatch.setattr(floor_model, "FLOOR_SLUG", lambda: "floor-rooms")
    monkeypatch.setattr(door_detect, "status", lambda: {"available": True})
    monkeypatch.setattr(door_detect, "slug", lambda: "door-finder-fictional")
    monkeypatch.setattr(plan_models, "status", lambda kind, fresh=False: {"available": kind == "walls", "price_usd": "0.40"})

    class _R:
        def json(self):
            return {"tools": [{"name": "floor_rooms_predict", "slug": "floor-rooms", "model": {"slug": "floor-rooms", "price_per_call_usd": 1.5}},
                              {"name": "hvac_fictional_predict", "model": {"slug": "hvac-fictional", "price_per_call_usd": "0"}},
                              {"name": "door_finder_fictional_predict", "model": {"slug": "door-finder-fictional", "price_per_call_usd": "0.25"}}]}

    monkeypatch.setattr(kentucky_ai, "call", lambda *a, **k: _R())
    got = client.get("/api/ka/added-models").json()
    assert got["prices"] == {"walls": "0.40", "floors": "1.50", "hvac": "0.00", "doors": "0.25"}


def test_an_unreadable_catalogue_leaves_the_price_unknown(client, monkeypatch):
    import door_detect
    import floor_model
    import hvac_model
    import kentucky_ai
    import plan_models
    monkeypatch.setattr(hvac_model, "configured", lambda: False)
    monkeypatch.setattr(floor_model, "configured", lambda: True)
    monkeypatch.setattr(door_detect, "status", lambda: {"available": False})
    monkeypatch.setattr(plan_models, "status", lambda kind, fresh=False: {"available": False})
    monkeypatch.setattr(kentucky_ai, "call", lambda *a, **k: (_ for _ in ()).throw(kentucky_ai.PaidServiceError("down")))
    got = client.get("/api/ka/added-models").json()
    assert got["added"]["floors"] is True and got["prices"] == {}


def test_a_model_added_again_is_offered_at_the_next_refresh_not_a_minute_later(client, monkeypatch):
    """Tester 2026-12-15: after the wall detector was added again in the Marketplace, the AI takeoff menu hid Walls for one
    to two minutes: the "not added" answer was kept for its minute (plan_models.STATUS_TTL_S). The app's refresh after a
    Marketplace change (POST /api/kentucky/refresh -> kentucky_link.refresh) now drops it, on an add and on a removal."""
    import sys

    import httpx

    import door_detect
    import floor_model
    import hvac_model
    import kentucky_link
    import plan_models

    class KA:
        tools: list = []

        def signed_in_now(self):
            return True

        def can_add_paid(self):
            return True

        def add_url(self, feature):
            return "https://ka.invalid/ka/models/"

        def call(self, feature, method, path, **kw):
            return httpx.Response(200, json={"tools": self.tools})

    ka = KA()
    monkeypatch.setitem(sys.modules, "kentucky_ai", ka)
    monkeypatch.setattr(door_detect, "status", lambda: {"available": False})
    monkeypatch.setattr(floor_model, "configured", lambda: False)
    monkeypatch.setattr(hvac_model, "configured", lambda: False)
    monkeypatch.setattr(kentucky_link, "extensions", lambda force=False: {"extensions": []})
    monkeypatch.setattr(kentucky_link, "view", lambda: {})
    plan_models.forget_status()
    walls = lambda: client.get("/api/ka/added-models").json()["added"]["walls"]  # noqa: E731
    assert walls() is False
    ka.tools = [{"slug": "wall-detector", "in_my_models": True}]          # added again in the Marketplace
    assert walls() is False                                               # the minute-old answer, until the app asks afresh
    assert client.post("/api/kentucky/refresh").status_code == 200
    assert walls() is True
    ka.tools = [{"slug": "wall-detector", "in_my_models": False}]         # and removed
    client.post("/api/kentucky/refresh")
    assert walls() is False
    plan_models.forget_status()


def test_transient_catalogue_error_is_not_cached_and_flags_catalogue_error(client, monkeypatch):
    """If GET /v1/tools blips on startup, plan_models.status must not lock Walls/Windows out for 60s,
    and /api/ka/added-models reports catalogue_error=True so the frontend retries cleanly."""
    import sys

    import httpx

    import door_detect
    import floor_model
    import hvac_model
    import plan_models
    import sprinkler_model

    class FlakyKA:
        fail = True

        def signed_in_now(self):
            return True

        def can_add_paid(self):
            return False

        def call(self, feature, method, path, **kw):
            if self.fail:
                raise RuntimeError("transient gateway timeout")
            return httpx.Response(200, json={"tools": [{"slug": "wall-detector", "in_my_models": True,
                                                        "model": {"slug": "wall-detector", "price_per_call_usd": "1.00"}}]})

    ka = FlakyKA()
    monkeypatch.setitem(sys.modules, "kentucky_ai", ka)
    monkeypatch.setattr(main, "kentucky_ai", ka)
    monkeypatch.setattr(door_detect, "status", lambda: {"available": False, "reason": "unreachable"})
    monkeypatch.setattr(floor_model, "configured", lambda: True)
    monkeypatch.setattr(hvac_model, "configured", lambda: True)
    monkeypatch.setattr(sprinkler_model, "configured", lambda: True)
    plan_models.forget_status()

    r1 = client.get("/api/ka/added-models").json()
    assert r1["added"]["walls"] is False
    assert r1["catalogue_error"] is True

    # Next call recovers immediately without waiting STATUS_TTL_S (60s)
    ka.fail = False
    monkeypatch.setattr(door_detect, "status", lambda: {"available": True})
    monkeypatch.setattr(door_detect, "slug", lambda: "door-finder")
    r2 = client.get("/api/ka/added-models").json()
    assert r2["added"]["walls"] is True
    assert r2["prices"]["walls"] == "1.00"
    assert r2["catalogue_error"] is False
    plan_models.forget_status()
