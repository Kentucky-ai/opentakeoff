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
