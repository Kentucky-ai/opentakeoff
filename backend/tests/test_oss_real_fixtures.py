"""Import the open-source app's OWN exports (tests/fixtures/oss_import/, written by Kentucky-ai/opentakeoff's code via
test-fixtures/premium-import/generate.mts and read back by its own readers) and compare what lands with the numbers the
open-source app computed for the same projects (expected.json: totals.js conditionTotals, estimate.js priceEstimate).

Per file: shape counts by role, pending review, markups, approvals, RFIs; every condition's measured and order
quantities; and the Premium estimate's bid total (pricing.price_model over the imported model) against the open-source
estimate total, to the cent.
"""
import io
import json
import zipfile
from collections import Counter
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
import oss_import
import pricing
import store

FIX = Path(__file__).parent / "fixtures" / "oss_import"
EXPECTED = json.loads((FIX / "expected.json").read_text())
PROJECTS = EXPECTED["projects"]
# Northside's derived base around Office 102 states the column cut-out's edge in its length (derive_base from a room
# with a reconciled cut-out); the import draws that edge as its own run so a recompute keeps it
WRAPS = {"northside-office": 1, "va-bldg-28": 0}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    (tmp_path / "projects").mkdir()
    return TestClient(main.app)


def _import(client, name):
    r = client.post("/api/project-import/preview", files={"files": (name, (FIX / name).read_bytes(), "application/octet-stream")})
    assert r.status_code == 200, r.text
    c = client.post("/api/project-import/commit", json={"token": r.json()["token"]})
    assert c.status_code == 200, c.text
    return r.json(), c.json()


def _extras(pid):
    return json.loads((store.PROJECTS_DIR / pid / "takeoff_canvas" / "oss_extras.json").read_text())


def _premium_total(pid) -> float:
    from modules.estimator_guide import pipeline
    model = pipeline.load_model(pid)
    assert model is not None, "no estimate was carried"
    return round(pricing.price_model(model, {"items": {}, "units": {}, "source": "test"})["totals"]["bid_total"], 2)


def _check_project(client, key: str, pid: str, *, all_plans: bool = True):
    want = PROJECTS[key]
    ann = client.get(f"/api/projects/{pid}/canvas/annotations").json()
    ex = _extras(pid)
    held = ex.get("held", {})
    shapes = ann["shapes"] + held.get("shapes", []) + ex.get("undrawable_shapes", [])
    wraps = [x for x in shapes if (x.get("origin") or {}).get("method") == "imported_hole_wrap"]
    assert len(wraps) == WRAPS[key] and all("computed" not in w for w in wraps)
    shapes = [x for x in shapes if x not in wraps]
    counts = want["counts"]
    assert len(shapes) == counts["shapes"]
    assert dict(Counter(s.get("measure_role") for s in shapes)) == counts["shapes_by_role"]
    assert sum(1 for s in shapes if (s.get("origin") or {}).get("reviewed") is False) == counts["shapes_pending_review"]
    if all_plans:
        assert not held.get("shapes"), held
    markups = ann.get("markups", []) + held.get("markups", []) + ex.get("undrawable_markups", [])
    assert len(markups) == counts["markups"]
    assert len(ann.get("approvals", []) + held.get("approvals", [])) == counts["approvals"]
    assert len(ann["conditions"]) == counts["conditions"]
    # every condition's quantities, recomputed from what landed exactly as the open-source app computes them
    rows, _ = oss_import.oss_condition_totals(ann["conditions"], shapes + wraps)   # an unmeasured wrap adds nothing yet
    by_id = {r["id"]: r for r in rows}
    for c in want["conditions"]:
        got = by_id[c["id"]]
        for f in ("floor_sf", "wall_sf", "border_sf", "lf", "ea", "total_sf", "total_sf_net", "lf_net", "sy_net"):
            if f in c:
                assert got[f] == c[f], (c["finish_tag"], f, got[f], c[f])
        assert [m["qty"] for m in got["materials"]] == [m["qty"] for m in c.get("materials", [])], c["finish_tag"]
    # the estimate: Premium's engine over the imported model, against the open-source total
    premium = _premium_total(pid)
    assert premium == want["estimate"]["total"], (key, premium, want["estimate"]["total"])
    return premium


def test_northside_otk(client):
    _, out = _import(client, "northside-office.otk")
    p = out["projects"][0]
    assert p["ok"], p
    _check_project(client, "northside-office", p["project_id"])


def test_va_otk(client):
    _, out = _import(client, "va-bldg-28.otk")
    p = out["projects"][0]
    assert p["ok"], p
    _check_project(client, "va-bldg-28", p["project_id"])


@pytest.mark.parametrize("name,key", [("northside-office.takeoff.json", "northside-office"),
                                      ("va-bldg-28.takeoff.json", "va-bldg-28")])
def test_takeoff_json(client, name, key):
    _, out = _import(client, name)
    p = out["projects"][0]
    assert p["ok"], p
    _check_project(client, key, p["project_id"], all_plans=False)   # an export carries no PDFs: shapes wait


def test_browser_backup(client):
    prev, out = _import(client, "browser-backup.otkx")
    assert len(out["projects"]) == 2 and all(p["ok"] for p in out["projects"]), out
    by_key = {p["key"]: p for p in out["projects"]}
    north = by_key["annotations"]
    va = by_key[next(k for k in by_key if k.startswith("annotations:"))]
    _check_project(client, "northside-office", north["project_id"])
    # the Drive project's plan lives in the browser's global pdf store under its file name
    _check_project(client, "va-bldg-28", va["project_id"])
    files = {f["name"]: f for f in store.get_project(north["project_id"])["source_files"]}
    assert files["sample-plan.pdf"]["rev"] == 2 and files["sample-plan.pdf"].get("revises")
    old = files[files["sample-plan.pdf"]["revises"]]
    assert old["rev"] == 1 and old["superseded_by"] == "sample-plan.pdf"
    revs = [client.get(f"/api/projects/{p['project_id']}/canvas/revisions").json()["revisions"] for p in (north, va)]
    assert [len(r) for r in revs] == [1, 1]
    lib = out["library"]
    assert len(lib["added"]["condition_templates"]) == EXPECTED["profile"]["templates"]
    assert "opentakeoff_ai_key" not in json.dumps(_extras(north["project_id"]))


def test_drive_folder_zip(client):
    prev, out = _import(client, "drive-project-folder.zip")
    assert prev["format"] == "folder"
    p = out["projects"][0]
    assert p["ok"], p
    _check_project(client, "va-bldg-28", p["project_id"])
    assert p["revisions"] == 1


def test_profile(client):
    _, out = _import(client, "estimator.otprofile")
    lib = out["library"]
    assert len(lib["added"]["condition_templates"]) == EXPECTED["profile"]["templates"]
    assert lib["kept_for_review"]["assembly_library"] == EXPECTED["profile"]["assemblies"]


def test_real_rfis_land_on_the_estimate(client):
    _, out = _import(client, "northside-office.otk")
    pid = out["projects"][0]["project_id"]
    rfi = json.loads((store.PROJECTS_DIR / pid / "model.json").read_text())["rfis"][0]
    assert rfi["title"] == "RFI-001 — Column at Office 101" and rfi["status"] == "open" and rfi["priority"] == "high"
    assert rfi["rationale"].startswith("Rev 1 adds a 2'x2' column")
    assert any("drafted was not yet reviewed" in n for n in out["projects"][0]["notes"])
    assert not any("status/priority" in n for n in out["projects"][0]["notes"])


@pytest.mark.parametrize("name,key", [("northside-office.otk", "northside-office"), ("va-bldg-28.otk", "va-bldg-28")])
def test_after_the_scale_is_confirmed_this_apps_ruler_gives_the_open_source_quantities(client, name, key):
    """The import keeps OpenTakeoff's unconfirmed (detected) scale unconfirmed, so this app shows no measured quantity
    until a person confirms it. Once they do, the shared quantity ruler recomputes every shape from its outline: the
    condition totals equal the open-source app's, the column wrap included."""
    import shutil
    from conftest import put_ann
    if not shutil.which("node"):
        pytest.skip("the shared quantity ruler needs Node")
    _, out = _import(client, name)
    pid = out["projects"][0]["project_id"]
    ann = client.get(f"/api/projects/{pid}/canvas/annotations").json()
    assert all(sh["scale_origin"]["confirmed"] is (sh.get("scale_confirmed") is not False) for sh in ann["sheets"])
    for sh in ann["sheets"]:
        sh["scale_origin"] = {"actor": "Erin Estimator", "confirmed": True}
    r = put_ann(client, ann, project_id=pid)
    if r.status_code == 503:
        pytest.skip("the shared quantity ruler is not built here: " + r.text)
    assert r.status_code == 200, r.text
    after = client.get(f"/api/projects/{pid}/canvas/annotations").json()
    assert all(s.get("computed") is not None for s in after["shapes"])
    src = _extras(pid)["source_computed"]
    assert len(src) == PROJECTS[key]["counts"]["shapes"]
    rows, _ = oss_import.oss_condition_totals(after["conditions"], after["shapes"])
    by_id = {r["id"]: r for r in rows}
    for c in PROJECTS[key]["conditions"]:
        for f in ("floor_sf", "wall_sf", "lf", "ea", "total_sf"):
            assert abs(by_id[c["id"]][f] - c[f]) <= 0.02, (c["finish_tag"], f, by_id[c["id"]][f], c[f])
