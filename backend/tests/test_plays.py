"""Condition plays — per-estimator playbook + the 'Populate typical' learning loop.

Plays are attributed to the estimator who saved them, so each estimator's learned
selections drive their own conditions. A play reaches a condition as pencil on a need
the documents leave open; recipe-defaults is the labor reference only.
"""
import config
import deps
import library
import main
import store
import users
from fastapi.testclient import TestClient


def test_plays_are_per_estimator(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "PLAYS_FILE", tmp_path / "plays.json")
    library.save_play("Tile", {"flooring_type": "porcelain", "buildup": []}, estimator="Sam Estimator")
    library.save_play("Tile", {"flooring_type": "porcelain", "buildup": []}, estimator="Lee Lead")
    assert len(library.list_plays()) == 2                       # same name, two estimators — both kept
    assert len(library.list_plays("Sam Estimator")) == 1
    # a re-save replaces the saver's own play, not the other estimator's
    library.save_play("Tile", {"flooring_type": "porcelain", "buildup": []}, estimator="Sam Estimator")
    assert len(library.list_plays("Sam Estimator")) == 1 and len(library.list_plays()) == 2


def test_play_for_flooring_is_scoped(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "PLAYS_FILE", tmp_path / "plays.json")
    library.save_play("My Tile", {"flooring_type": "porcelain", "buildup": [{"item": "Acme Standard Thinset"}]}, estimator="Sam Estimator")
    assert library.play_for_flooring("Sam Estimator", "porcelain")["name"] == "My Tile"
    assert library.play_for_flooring("Lee Lead", "porcelain") is None      # not Lee's
    assert library.play_for_flooring("Sam Estimator", "lvt") is None             # wrong flooring type


def test_an_estimators_play_rides_an_open_need_as_pencil(tmp_path, monkeypatch):
    """A play is a template, and templates are applied BY THE ESTIMATOR:
    recipe-defaults never hands their most recent play (or the recipe) to a populate —
    it is the labor reference only. The play reaches a condition as option A of the
    Decision for a need the documents leave open, riding the placeholder as PENCIL."""
    monkeypatch.setattr(library, "PLAYS_FILE", tmp_path / "plays.json")
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    library.save_play("Sam's Tile", {"flooring_type": "porcelain", "buildup": [
        {"item": "Acme Standard Thinset", "role": "sundry", "unit": "bag", "coverage": 70, "waste_pct": 0.1},
        {"item": "Acme Color Grout", "role": "sundry", "unit": "bag", "coverage": 150},
    ]}, estimator="Sam Estimator")
    c = TestClient(main.app)
    c.cookies.set(deps.SESSION_COOKIE, users.make_token("Sam Estimator"))
    r = c.get("/api/recipe-defaults/porcelain").json()
    assert r["source"] == "labor_reference"
    assert r["components"] and all(x["role"] == "labor" for x in r["components"])

    (tmp_path / "projects" / "p1").mkdir(parents=True)
    (tmp_path / "projects" / "p1" / "project.json").write_text('{"id": "p1", "name": "T", "owner": "Sam Estimator"}')
    b = c.post("/api/projects/p1/conditions/doc-buildup",
               json={"tag": "PT-1", "flooring_type": "porcelain", "raise_decisions": False}).json()
    mortar = next(x for x in b["components"] if x.get("need") == "mortar")
    assert mortar["needs_product"] and mortar["src"] == "decision"         # ink = the placeholder
    o = mortar["origin"]
    assert o["reviewed"] is False and o["op"] == "patch"                    # the play = pencil
    assert o["patch"]["item"] == "Acme Standard Thinset" and o["patch"]["src"] == "play"
    assert o["patch"]["waste_pct"] == 0.1                                   # the estimator's own waste, from their play
