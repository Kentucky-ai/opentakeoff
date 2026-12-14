"""add_condition's optional count_diameter_pt: a count condition's ring size in PDF points, display only.

Refused (422) outside 1-288 pt / non-numbers / non-count conditions; rounded to 0.1 pt; stored only when given;
an existing tag is returned unchanged (already:true) and its stored value is never touched. No network.
"""
import json

import pytest
from fastapi.testclient import TestClient

import agent_tools
import canvas_export
import main
import store

URL = "/api/projects/p1/canvas/add-condition"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    return TestClient(main.app), tmp_path


def _conds(c):
    return c.get("/api/projects/p1/canvas/annotations").json().get("conditions", [])


def _add(c, **kw):
    return c.post(URL, json={"tag": "R-1", "measure_kind": "count", **kw})


def test_count_with_diameter_stores_float(client):
    c, _ = client
    r = _add(c, count_diameter_pt=24)
    assert r.status_code == 200 and not r.json().get("already")
    conds = _conds(c)
    assert len(conds) == 1
    assert conds[0]["count_diameter_pt"] == 24.0 and isinstance(conds[0]["count_diameter_pt"], float)
    assert canvas_export.count_diameter_pt(conds[0]) == 24.0


@pytest.mark.parametrize("value", [18.25, 18.26])
def test_diameter_rounds_to_one_decimal(client, value):
    c, _ = client
    assert _add(c, count_diameter_pt=value).status_code == 200
    assert _conds(c)[0]["count_diameter_pt"] == 18.3


def test_omitted_stores_no_key(client):
    c, _ = client
    assert _add(c).status_code == 200
    assert "count_diameter_pt" not in _conds(c)[0]


@pytest.mark.parametrize("bad", [0.5, 300, "abc", True, "24"])
def test_out_of_range_or_non_number_is_422(client, bad):
    c, _ = client
    r = _add(c, count_diameter_pt=bad)
    assert r.status_code == 422
    assert _conds(c) == []


def test_range_message_names_points(client):
    c, _ = client
    r = _add(c, count_diameter_pt=300)
    assert "1 to 288" in r.text and "points" in r.text


def test_non_count_measure_kind_is_422(client):
    c, _ = client
    r = c.post(URL, json={"tag": "LVT-1", "measure_kind": "area", "count_diameter_pt": 24})
    assert r.status_code == 422 and "count" in r.text
    assert _conds(c) == []


def test_each_is_accepted(client):
    c, _ = client
    assert _add(c, measure_kind="each", count_diameter_pt=10).status_code == 200
    assert _conds(c)[0]["count_diameter_pt"] == 10.0


def test_readd_existing_tag_keeps_first_value(client):
    c, _ = client
    first = _add(c, count_diameter_pt=24).json()
    r = _add(c, count_diameter_pt=40)
    assert r.status_code == 200
    body = r.json()
    assert body["already"] is True and body["condition_id"] == first["condition_id"]
    conds = _conds(c)
    assert len(conds) == 1 and conds[0]["count_diameter_pt"] == 24.0


def test_tool_schema_and_body_carry_the_field():
    tool = next(t for t in agent_tools.TOOLS if t["name"] == "add_condition")
    prop = tool["input_schema"]["properties"]["count_diameter_pt"]
    assert prop["type"] == "number" and prop["minimum"] == 1 and prop["maximum"] == 288
    assert "count_diameter_pt" in tool["body"]
