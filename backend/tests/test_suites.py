"""Suites: the per-company switch (backend/suites.py, suites_api.py). Flooring is ON by default."""
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

import agent_tools
import config
import main
import product
import suites
import users


def _as(name):
    c = TestClient(main.app)
    c.cookies.set("spline_session", users.make_token(name))
    return c


def test_default_is_flooring_on_and_nothing_is_stored():
    assert suites.DEFAULT_ON == {"flooring", "plumbing", "electrical", "doors_windows", "roofing", "siding",
                                 "soffit_fascia", "glazing", "acoustical_ceilings", "insulation"}
    assert suites.enabled() == set(suites.DEFAULT_ON)
    assert suites.is_on("flooring")
    assert not (config.WORKSPACE_DIR / "company_suites.json").exists()


def test_toggle_off_and_on_persists_in_the_workspace_file():
    suites.set_enabled(set())
    assert suites.enabled() == set(suites.FOLDED_INTO_GENERAL) and not suites.is_on("flooring")   # part of General: always on
    assert (config.WORKSPACE_DIR / "company_suites.json").exists()
    suites.set_enabled({"flooring"})
    assert suites.is_on("flooring")


def test_unknown_suite_is_refused_and_a_corrupt_file_means_defaults():
    with pytest.raises(ValueError):
        suites.set_enabled({"hvac"})
    (config.WORKSPACE_DIR / "company_suites.json").write_text("{not json")
    assert suites.enabled() == set(suites.DEFAULT_ON)


def test_require_suite_409_shape():
    app = FastAPI()

    @app.get("/x", dependencies=[Depends(suites.require_suite("flooring"))])
    def x():
        return {"ok": True}

    c = TestClient(app)
    assert c.get("/x").status_code == 200
    suites.set_enabled(set())
    r = c.get("/x")
    assert r.status_code == 409
    assert r.json() == {"detail": {"code": "suite_off", "suite": "flooring",
                                   "message": "The Flooring suite is off for this company."}}


def test_get_is_open_to_any_seat_and_lists_state():
    for who in ("Pat Manager", "Sam Estimator", "Olive Owner"):
        r = _as(who).get("/api/company/suites")
        assert r.status_code == 200
        s = r.json()["suites"]
        # Plumbing and Electrical are part of General takeoff (2026-10-18): not listed as switchable suites
        assert [x["name"] for x in s] == ["flooring", "doors_windows", "drywall", "roofing", "siding", "soffit_fascia",
                                          "insulation", "glazing", "acoustical_ceilings"] and s[0]["on"] is True
        assert s[1]["on"] is True and s[1]["label"] == "Doors & Windows"
        assert s[2]["on"] is False and s[2]["label"] == "Drywall"
        assert s[0]["label"] == "Flooring" and s[0]["description"]


def test_put_is_admin_only():
    assert _as("Sam Estimator").put("/api/company/suites", json={"on": []}).status_code == 403
    assert _as("Olive Owner").put("/api/company/suites", json={"on": []}).status_code == 403
    assert suites.is_on("flooring")
    r = _as("Pat Manager").put("/api/company/suites", json={"on": []})
    assert r.status_code == 200 and r.json()["suites"][0]["on"] is False
    assert _as("Sam Estimator").get("/api/company/suites").json()["suites"][0]["on"] is False
    assert _as("Pat Manager").put("/api/company/suites", json={"on": ["hvac"]}).status_code == 400


def test_public_info_carries_suites():
    # owner 2026-10-31: only the suites of trades the company bids; a company that never picked its trades has none
    assert product.public_info()["suites"] == []
    import settings
    settings.update_settings(trades_in_scope=["flooring", "doors and windows", "plumbing", "roofing"])
    assert product.public_info()["suites"] == ["doors_windows", "flooring", "roofing"]   # plumbing / electrical: part of General
    settings.update_settings(trades_in_scope=["roofing"])
    assert product.public_info()["suites"] == ["roofing"]                             # 2026-11-20: Roofing is a suite
    settings.update_settings(trades_in_scope=["painting"])
    assert product.public_info()["suites"] == []
    settings.update_settings(trades_in_scope=["flooring"])
    suites.set_enabled(set())
    assert product.public_info()["suites"] == []
    assert TestClient(main.app).get("/api/product").json()["suites"] == []


def test_agent_tools_filtered_by_suite(monkeypatch):
    fake = {"name": "fake_floor_tool", "description": "d", "input_schema": {"type": "object", "properties": {}},
            "method": "GET", "path": "/api/x", "scoped": False, "kind": "read", "suite": "flooring"}
    monkeypatch.setattr(agent_tools, "TOOLS", agent_tools.TOOLS + [fake])
    monkeypatch.setitem(agent_tools.BY_NAME, "fake_floor_tool", fake)
    assert "fake_floor_tool" in {t["name"] for t in agent_tools.schemas(project_open=False)}
    suites.set_enabled(set())
    names = {t["name"] for t in agent_tools.schemas(project_open=True)}
    assert "fake_floor_tool" not in names and "list_projects" in names
    with pytest.raises(agent_tools.ToolError):
        agent_tools.run_tool("", "fake_floor_tool", {}, "http://x", "t")
