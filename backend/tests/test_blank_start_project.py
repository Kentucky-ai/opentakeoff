"""New project's blank canvas (pages/ProjectStart.jsx) makes a project before any plans are dropped. Left empty, it was a
phantom "New project · Setting up" on a fresh workspace, and Foreman's paused card pointed at it (live test 2026-12-14).

What must hold:
  * a blank start is a NEW project every time (never an earlier blank one), opened by its id like any project;
  * the Projects list, the dashboard rollup and the guide's project list leave it out until something goes in;
  * plans in it, or a new name, make it an ordinary listed project;
  * a project made the ordinary way (the full form, the API, the assistant) is listed at once, empty or not.
"""
from fastapi.testclient import TestClient

import main
import store


def _client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    return TestClient(main.app)


def _ids(c):
    r = c.get("/api/projects")
    assert r.status_code == 200, r.text
    return {p["id"] for p in r.json()}


def test_blank_start_is_new_each_time_and_unlisted(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    a = c.post("/api/projects", json={"name": "New project", "blank_start": True}).json()
    b = c.post("/api/projects", json={"name": "New project", "blank_start": True}).json()
    assert a["id"] != b["id"], "a second New project must not reuse the first blank one"
    assert c.get(f"/api/projects/{a['id']}").status_code == 200, "opened by its id it is a project"
    assert not ({a["id"], b["id"]} & _ids(c)), "an untouched blank start is no row on Projects"
    ctx = c.get("/api/app/context").json()
    assert not any(p["id"] in (a["id"], b["id"]) for p in ctx["projects"]), "nor one Foreman can resume"
    dash = c.get("/api/dashboard")
    if dash.status_code == 200:
        assert not any(p["id"] in (a["id"], b["id"]) for p in dash.json()["projects"])


def test_ordinary_project_is_listed_empty(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    p = c.post("/api/projects", json={"name": "New project"}).json()
    assert p["id"] in _ids(c)


def test_plans_or_a_name_make_it_a_project():
    rec = {"name": "New project", "blank_start": {"name": "New project"}, "source_files": []}
    assert store.untouched_blank_start(rec)
    assert not store.untouched_blank_start({**rec, "source_files": [{"name": "A.pdf"}]})
    assert not store.untouched_blank_start({**rec, "name": "Harbor Clinic"})
    assert not store.untouched_blank_start({**rec, "latest_version": 1})
    assert not store.untouched_blank_start({"name": "New project", "source_files": []})
    assert not store.untouched_blank_start(None)


def test_renamed_blank_start_is_listed(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    p = c.post("/api/projects", json={"name": "New project", "blank_start": True}).json()
    store.update_project(p["id"], name="Harbor Clinic")
    assert p["id"] in _ids(c)


def test_new_project_again_removes_this_persons_abandoned_blank_starts(tmp_path, monkeypatch):
    """Live test 2026-12-14 (T13): every New project click saved one more empty "New project". The next New project
    removes this person's blank starts left untouched for a while; a fresh one (another tab) and real projects stay."""
    import main
    c = _client(tmp_path, monkeypatch)
    old = c.post("/api/projects", json={"name": "New project", "blank_start": True}).json()
    used = c.post("/api/projects", json={"name": "New project", "blank_start": True}).json()
    store.update_project(used["id"], name="Harbor Clinic")              # renamed: a project now
    real = c.post("/api/projects", json={"name": "Fictional Annex"}).json()
    monkeypatch.setattr(main, "BLANK_START_STALE_S", 0)
    recent = c.post("/api/projects", json={"name": "New project", "blank_start": True}).json()
    assert store.get_project(old["id"]) is None, "the abandoned blank start is gone"
    assert store.get_project(used["id"]) and store.get_project(real["id"]) and store.get_project(recent["id"])
    monkeypatch.setattr(main, "BLANK_START_STALE_S", 3600)
    c.post("/api/projects", json={"name": "New project", "blank_start": True})
    assert store.get_project(recent["id"]), "one made a moment ago (another tab) stays"
