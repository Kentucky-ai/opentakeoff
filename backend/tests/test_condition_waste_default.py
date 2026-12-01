"""When the company default waste changes, saved conditions still at the old default (made from a price list, never
edited by hand, not counts) are offered the new one; one undo puts them back. Fictional data."""
import json

import pytest
from fastapi.testclient import TestClient

import condition_library as conditions
import config
import main
import store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    return TestClient(main.app)


def _row(i, waste, source="import", kind="linear", by_hand=False):
    return {"id": f"c{i}", "tag": f"T{i}", "name": f"T{i}", "trade": "casework", "measure_kind": kind, "source": source,
            "pricing": {"kind": "list", "item_id": f"it{i}", "waste_pct": waste}, **({"waste_by_hand": True} if by_hand else {})}


def seed(monkeypatch, rows):
    store_rows = [dict(r) for r in rows]
    monkeypatch.setattr(conditions, "_load", lambda: store_rows)
    monkeypatch.setattr(conditions, "_save", lambda r: None)
    return store_rows


def test_only_untouched_non_count_import_conditions_at_the_old_default_move(monkeypatch):
    rows = seed(monkeypatch, [_row(1, 0.0), _row(2, 0.0, kind="count"), _row(3, 0.0, by_hand=True), _row(4, 0.1),
                              _row(5, 0.0, source="manual"), _row(6, 0.0)])
    assert sorted(conditions.waste_default_candidates(0)) == ["c1", "c6"]
    ids = conditions.apply_waste_default(0, 5)
    assert sorted(ids) == ["c1", "c6"]
    got = {r["id"]: r["pricing"]["waste_pct"] for r in rows}
    assert got == {"c1": 0.05, "c2": 0.0, "c3": 0.0, "c4": 0.1, "c5": 0.0, "c6": 0.05}


def test_undo_restores_only_what_is_still_at_the_new_default(monkeypatch):
    rows = seed(monkeypatch, [_row(1, 0.0), _row(2, 0.0)])
    ids = conditions.apply_waste_default(0, 5)
    rows[1]["pricing"]["waste_pct"] = 0.08          # typed after the apply
    assert conditions.restore_waste_default(ids, 0, 5) == 1
    assert [r["pricing"]["waste_pct"] for r in rows] == [0.0, 0.08]


def test_a_hand_edit_in_the_library_marks_the_waste_as_the_estimators(client):
    saved = client.post("/api/library/conditions", json={"tag": "X1", "trade": "casework", "measure_kind": "linear", "source": "import",
                        "pricing": {"kind": "buildup", "rows": [], "waste_pct": 0}}).json()
    cid = saved["condition"]["id"]
    assert client.get("/api/library/conditions/waste-default?from_pct=0").json()["count"] in (0, 1)
    client.put(f"/api/library/conditions/{cid}", json={"pricing": {"kind": "none", "waste_pct": 0.07}})
    assert conditions.get(cid).get("waste_by_hand") is True


def test_the_routes(client, monkeypatch):
    seed(monkeypatch, [_row(1, 0.0)])
    assert client.get("/api/library/conditions/waste-default?from_pct=0").json() == {"count": 1}
    r = client.post("/api/library/conditions/waste-default", json={"from_pct": 0, "to_pct": 5}).json()
    assert r == {"ids": ["c1"], "count": 1}
    assert client.post("/api/library/conditions/waste-default/undo", json={"ids": ["c1"], "from_pct": 0, "to_pct": 5}).json() == {"restored": 1}
