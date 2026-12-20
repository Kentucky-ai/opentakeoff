"""W1 — a canvas save sent while the page goes away (frontend lib/unloadFlush.js, TakeoffCanvas flushSaveRef).

The canvas saves one whole document at a time. Leaving the page while one save was in the air dropped the next one: it
waited in the queue behind the first and the page was gone before it was sent. That save now goes at once and names the
save in the air (``after_save``). Contract pinned here:

- it is taken on the rev the named save made, and only that rev: any other writer in between still answers 409 (#93);
- a wrong or unknown name is the ordinary 409;
- if it arrives first, it lands on its own base rev and the older save in the air is the one refused;
- neither id is stored in the document.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store

TOKEN = "test-agent-token"
AGENT = {"X-Spline-Agent-Token": TOKEN}
ANN = "/api/projects/p1/canvas/annotations"


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    main._REV_CACHE.clear()
    main._LAST_CANVAS_SAVE.clear()
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    return TestClient(main.app)


def _doc(upp, shapes=()):
    return {"sheets": [{"sheet_id": "plan.pdf", "units_per_px": upp}], "conditions": [{"id": "cnd-1", "finish_tag": "CPT-1"}],
            "shapes": list(shapes), "units": "imperial"}


RECT = {"id": "s1", "sheet_id": "plan.pdf", "condition_id": "cnd-1", "verts_norm": [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]]}


def _seed(ws):
    r = ws.put(ANN, json=_doc(1.0))
    assert r.status_code == 200, r.text
    return r.json()["rev"]


def test_the_save_sent_on_leaving_lands_after_the_save_in_the_air(ws):
    base = _seed(ws)
    # the save in the air (a drawn shape) lands first
    a = ws.put(ANN, json={**_doc(1.0, [RECT]), "base_rev": base, "client_save_id": "save-aaaa"})
    assert a.status_code == 200, a.text
    # the page went away 100 ms after a scale change: the latest state goes at once, built on the same base rev
    b = ws.put(ANN, json={**_doc(0.25, [RECT]), "base_rev": base, "client_save_id": "save-bbbb", "after_save": "save-aaaa"})
    assert b.status_code == 200, b.text
    assert b.json()["rev"] == a.json()["rev"] + 1
    stored = ws.get(ANN).json()
    assert stored["sheets"][0]["units_per_px"] == 0.25
    assert [s["id"] for s in stored["shapes"]] == ["s1"]
    assert "client_save_id" not in stored and "after_save" not in stored


def test_another_writer_in_between_still_409s(ws):
    base = _seed(ws)
    a = ws.put(ANN, json={**_doc(1.0, [RECT]), "base_rev": base, "client_save_id": "save-aaaa"})
    assert a.status_code == 200
    # another session saves on top of it
    other = ws.put(ANN, json={**_doc(0.5, [RECT]), "base_rev": a.json()["rev"]})
    assert other.status_code == 200
    late = ws.put(ANN, json={**_doc(0.25, [RECT]), "base_rev": base, "client_save_id": "save-bbbb", "after_save": "save-aaaa"})
    assert late.status_code == 409, late.text
    assert ws.get(ANN).json()["sheets"][0]["units_per_px"] == 0.5


def test_another_writers_save_with_its_own_id_is_not_ours(ws):
    base = _seed(ws)
    a = ws.put(ANN, json={**_doc(1.0, [RECT]), "base_rev": base, "client_save_id": "save-aaaa"})
    other = ws.put(ANN, json={**_doc(0.5, [RECT]), "base_rev": a.json()["rev"], "client_save_id": "save-cccc"})
    assert other.status_code == 200
    late = ws.put(ANN, json={**_doc(0.25), "base_rev": base, "after_save": "save-aaaa"})
    assert late.status_code == 409


def test_a_wrong_or_malformed_name_is_the_ordinary_409(ws):
    base = _seed(ws)
    a = ws.put(ANN, json={**_doc(1.0, [RECT]), "base_rev": base, "client_save_id": "save-aaaa"})
    assert a.status_code == 200
    for name in ("save-zzzz", "x", {"id": "save-aaaa"}, "save-aaaa; drop"):
        r = ws.put(ANN, json={**_doc(0.25), "base_rev": base, "after_save": name})
        assert r.status_code == 409, name


def test_the_save_sent_on_leaving_arriving_first_wins_and_the_older_one_is_refused(ws):
    base = _seed(ws)
    first = ws.put(ANN, json={**_doc(0.25, [RECT]), "base_rev": base, "client_save_id": "save-bbbb", "after_save": "save-aaaa"})
    assert first.status_code == 200, first.text
    older = ws.put(ANN, json={**_doc(1.0, [RECT]), "base_rev": base, "client_save_id": "save-aaaa"})
    assert older.status_code == 409
    assert ws.get(ANN).json()["sheets"][0]["units_per_px"] == 0.25


def test_a_server_write_after_our_save_is_not_skipped(ws):
    base = _seed(ws)
    a = ws.put(ANN, json={**_doc(1.0, [RECT]), "base_rev": base, "client_save_id": "save-aaaa"})
    assert a.status_code == 200
    # a write that is not a canvas PUT (here an agent's save) moves the rev past ours
    c = TestClient(main.app)
    c.cookies.clear()
    c.headers.update(AGENT)
    agent = c.put(ANN, json={**_doc(1.0, [RECT]), "base_rev": a.json()["rev"]})
    assert agent.status_code == 200, agent.text
    late = ws.put(ANN, json={**_doc(0.25, [RECT]), "base_rev": base, "after_save": "save-aaaa"})
    assert late.status_code == 409
