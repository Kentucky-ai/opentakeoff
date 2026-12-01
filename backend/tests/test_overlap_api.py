"""Possible double counts over HTTP: the project list, the check at the moment of drawing, reviews (files and
collaboration storage), permissions, readiness and the activity record."""
import pytest

import db
import store
try:
    from collab.team.members import set_member
except ImportError:   # the open-source build has no Team code; the tests that use it need Postgres and skip there
    set_member = None
from test_db import database  # noqa: F401
from test_project_access import _client, team  # noqa: F401

CPT = {"id": "c-cpt", "finish_tag": "CPT-1", "flooring_type": "carpet_tile", "work_package_id": "flooring", "color": "#1f2937"}
BASE = {"id": "c-rb", "finish_tag": "RB-1", "flooring_type": "base", "work_package_id": "flooring"}


def area(sid, x0, y0, x1, y1, cond=CPT, sheet="plan.pdf"):
    # page fractions on a square 600 pt page at 1 px = 1/12 ft: the page is 100 ft a side (the server re-measures)
    return {"id": sid, "sheet_id": sheet, "condition_id": cond["id"], "measure_role": "floor_area",
            "verts_norm": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]],
            "computed": {"area_sf": round((x1 - x0) * (y1 - y0) * 10000, 2)}}


def put(client, pid, shapes, conditions=(CPT, BASE)):
    path = f"/api/projects/{pid}/canvas/annotations"
    doc = client.get(path).json()
    doc.update(base_rev=doc.get("rev", 0), conditions=list(conditions), shapes=shapes,
               sheets=[{"sheet_id": "plan.pdf", "units_per_px": 1 / 12}, {"sheet_id": "plan.pdf#2", "units_per_px": 1 / 12}])
    response = client.put(path, json=doc)
    assert response.status_code == 200, response.text
    return response.json()


def with_plan(pid):
    import pdf_fixtures as fitz
    source = store.PROJECTS_DIR / pid / "source"
    source.mkdir(parents=True, exist_ok=True)
    pdf = fitz.open()
    pdf.new_page(width=600, height=600)
    pdf.new_page(width=600, height=600)
    pdf.save(source / "plan.pdf")
    pdf.close()
    store.update_project(pid, source_files=[{"name": "plan.pdf"}])
    return pid


@pytest.fixture
def pid():
    response = _client().post("/api/projects", json={"name": "Overlap Clinic"})
    response.raise_for_status()
    return with_plan(response.json()["id"])


def test_project_list_reports_the_pair_and_readiness_warns_without_holding_the_bid(pid):
    client = _client()
    put(client, pid, [area("dana", 0.1, 0.1, 0.5, 0.3), area("priya", 0.35, 0.1, 0.7, 0.3)])
    body = client.get(f"/api/projects/{pid}/overlaps").json()
    assert body["summary"]["open"] == 1 and body["summary"]["by_unit"] == {"SF": pytest.approx(300, rel=1e-3)}
    pair = body["overlaps"][0]
    assert pair["older"]["shape_id"] == "dana" and pair["newer"]["shape_id"] == "priya" and pair["status"] == "open"
    assert pair["newer"]["tag"] == "CPT-1" and pair["newer"]["sheet_label"] == "p.1" and body["can_review"] is True
    import readiness
    from types import SimpleNamespace
    result = readiness.compute(SimpleNamespace(estimate_lines=[], scope_items=[]), {},
                               {"double_counts": {"open": 1, "by_unit": {"SF": 300.0}, "usd_at_risk": 600.0,
                                                  "examples": ["CPT-1 on A-201"]}})
    check = next(c for c in result["checks"] if c["key"] == "double_counts")
    # a warning, never a bid blocker (owner decision 2026-11-21, roofing); doors' sure / possible split names the pair
    assert check["status"] == "warn" and "300 SF" in check["detail"] and "$600" in check["detail"] and "A-201" in check["detail"]
    assert "Trim one measurement of each pair" in check["detail"]
    # only possible pairs (two marks of one condition a tag's width apart / at one schedule tag): a warning, not a hold
    # (coordinator decision 2026-11-21, doors trade check)
    warn = readiness.compute(SimpleNamespace(estimate_lines=[], scope_items=[]), {},
                             {"double_counts": {"open": 1, "sure": 0, "by_unit": {"EA": 1.0}, "usd_at_risk": 444.8,
                                                "examples": ["HM-1 on A-102"]}})
    check = next(c for c in warn["checks"] if c["key"] == "double_counts")
    assert check["status"] == "warn" and "one opening counted twice" in check["detail"]
    mixed = readiness.compute(SimpleNamespace(estimate_lines=[], scope_items=[]), {},
                              {"double_counts": {"open": 2, "sure": 1, "by_unit": {"EA": 2.0}}})
    mixed_check = next(c for c in mixed["checks"] if c["key"] == "double_counts")
    assert mixed_check["status"] == "warn" and "Trim one measurement of each pair" in mixed_check["detail"]


def test_readiness_input_prices_the_risk_and_never_raises(pid, monkeypatch):
    import main
    import overlap_api
    client = _client()
    put(client, pid, [area("a", 0.1, 0.1, 0.5, 0.3), area("b", 0.35, 0.1, 0.7, 0.3)])
    ann = main._read_annotations(pid)
    got = overlap_api.readiness_input(pid, ann, {"lines": [{"finish_tag": "CPT-1", "extended": 2900.0}]})
    # $2,900 over the 1,500 SF CPT-1 measures, on the 300 SF counted twice
    assert got["open"] == 1 and got["usd_at_risk"] == pytest.approx(580, rel=1e-3) and got["examples"] == ["CPT-1 on p.1"]
    monkeypatch.setattr(overlap_api, "pairs_for", lambda *a, **k: 1 / 0)
    assert overlap_api.readiness_input(pid, ann, None) is None


def test_check_at_the_moment_of_drawing_does_not_save_and_names_the_overlap(pid):
    client = _client()
    put(client, pid, [area("dana", 0.1, 0.1, 0.5, 0.3)])
    rev = client.get(f"/api/projects/{pid}/canvas/annotations/rev").json()["rev"]
    mine = area("mine", 0.3, 0.1, 0.6, 0.3)
    response = client.post(f"/api/projects/{pid}/overlaps/check", json={"shapes": [mine]})
    response.raise_for_status()
    body = response.json()
    assert [p["newer"]["shape_id"] for p in body["overlaps"]] == ["mine"]
    assert body["overlaps"][0]["quantity"] == pytest.approx(400, rel=1e-3)
    assert body["overlaps"][0]["trim"]["mine"], "the canvas gets the region to trim from the new shape"
    assert client.get(f"/api/projects/{pid}/canvas/annotations/rev").json()["rev"] == rev
    # a condition the canvas made a moment ago (not saved yet) rides along
    fresh = {**CPT, "id": "c-new", "finish_tag": "CPT-1"}
    twin = {**area("twin", 0.1, 0.1, 0.5, 0.3), "condition_id": "c-new"}
    body = client.post(f"/api/projects/{pid}/overlaps/check", json={"shapes": [twin], "conditions": [fresh]}).json()
    assert body["overlaps"][0]["reason"] == "same_item"
    # nothing to say: nothing said
    assert client.post(f"/api/projects/{pid}/overlaps/check", json={"shapes": [area("far", 0.8, 0.8, 0.9, 0.9)]}).json()["overlaps"] == []


@pytest.mark.parametrize("payload", [{"shapes": []}, {"shapes": [{"id": "x"}]}, {"shapes": [area("x", 0, 0, 1, 1)] * 51},
                                     {"shapes": [area("x", 0, 0, 1, 1)], "extra": 1}])
def test_check_refuses_malformed_input(pid, payload):
    assert _client().post(f"/api/projects/{pid}/overlaps/check", json=payload).status_code == 422


def test_mark_intentional_clears_it_records_who_and_reopens_when_it_grows(pid):
    client = _client()
    put(client, pid, [area("a", 0.1, 0.1, 0.5, 0.3), area("b", 0.35, 0.1, 0.7, 0.3)])
    key = client.get(f"/api/projects/{pid}/overlaps").json()["overlaps"][0]["key"]
    path = f"/api/projects/{pid}/overlaps/{key}/review"
    assert client.put(path, json={"status": "intentional", "note": ""}).status_code == 422
    done = client.put(path, json={"status": "intentional", "note": "Two layers: carpet over carpet pad"})
    done.raise_for_status()
    assert done.json()["overlap"]["status"] == "intentional" and done.json()["summary"]["open"] == 0
    assert done.json()["overlap"]["review"]["by_name"] == "Pat Manager"
    stored = (store.PROJECTS_DIR / pid / "takeoff_canvas" / "overlap_reviews.json").read_text()
    assert "Two layers" in stored and '"log"' in stored
    put(client, pid, [area("a", 0.1, 0.1, 0.5, 0.3), area("b", 0.2, 0.1, 0.7, 0.3)])   # b grew over a
    grown = client.get(f"/api/projects/{pid}/overlaps").json()["overlaps"][0]
    assert grown["status"] == "open" and grown["reopened"] is True
    assert client.put(f"/api/projects/{pid}/overlaps/ovl-missing/review", json={"status": "open"}).status_code == 409


def test_an_estimator_without_the_project_cannot_read_or_review(pid):
    client = _client()
    put(client, pid, [area("a", 0.1, 0.1, 0.5, 0.3), area("b", 0.35, 0.1, 0.7, 0.3)])
    sam = _client("Sam Estimator")
    assert sam.get(f"/api/projects/{pid}/overlaps").status_code == 403
    assert sam.post(f"/api/projects/{pid}/overlaps/check", json={"shapes": [area("x", 0, 0, 1, 1)]}).status_code == 403
    assert sam.put(f"/api/projects/{pid}/overlaps/ovl-x/review", json={"status": "open"}).status_code == 403
    assert _client().get("/api/projects/nope/overlaps").status_code == 404


# ── collaboration storage: two people, attribution, activity ─────────────────────────────────────────────────────
def test_collab_names_whose_work_it_overlaps_and_reviews_land_in_the_activity_feed(team):
    pid, _ = team
    with_plan(pid)
    set_member(pid, "sam@example.invalid", "estimator")
    set_member(pid, "olive@example.invalid", "viewer")
    pat, sam = _client(), _client("Sam Estimator")
    put(pat, pid, [area("pat-cpt", 0.1, 0.1, 0.5, 0.3)])
    # Sam draws over Pat's area: the check names Pat's work before Sam's shape is even saved
    warn = sam.post(f"/api/projects/{pid}/overlaps/check", json={"shapes": [area("sam-cpt", 0.3, 0.1, 0.6, 0.3)]}).json()
    older = warn["overlaps"][0]["older"]
    assert older["author_name"] == "Pat Manager" and older["author_id"] == "pat@example.invalid" and older["tag"] == "CPT-1"
    doc = sam.get(f"/api/projects/{pid}/canvas/annotations").json()
    put(sam, pid, [*doc["shapes"], area("sam-cpt", 0.3, 0.1, 0.6, 0.3)])
    listed = sam.get(f"/api/projects/{pid}/overlaps").json()
    pair = listed["overlaps"][0]
    assert pair["newer"]["author_name"] == "Sam Estimator" and pair["older"]["author_name"] == "Pat Manager"
    # a viewer reads it but cannot mark it
    olive = _client("Olive Owner")
    assert olive.get(f"/api/projects/{pid}/overlaps").status_code == 200
    assert olive.put(f"/api/projects/{pid}/overlaps/{pair['key']}/review", json={"status": "intentional", "note": "fine"}).status_code == 403
    sam.put(f"/api/projects/{pid}/overlaps/{pair['key']}/review",
            json={"status": "intentional", "note": "Alternate 2 carpet is priced separately"}).raise_for_status()
    with db.read_connection() as conn:
        row = conn.execute("select actor_id, kind from change_log where project_id=%s and kind='overlap_review'", (pid,)).fetchone()
    assert row["actor_id"] == "sam@example.invalid"
    feed = pat.get(f"/api/projects/{pid}/activity").json()["entries"]
    assert any("marked the double count on CPT-1 on p.1 intentional" in e["summary"] for e in feed)
    assert pat.get(f"/api/projects/{pid}/overlaps").json()["summary"]["open"] == 0
    # and the canvas's own save path cannot drop the review (it is not in the annotations document)
    doc = pat.get(f"/api/projects/{pid}/canvas/annotations").json()
    assert "overlap_review" not in str(doc)
    put(pat, pid, doc["shapes"])
    assert pat.get(f"/api/projects/{pid}/overlaps").json()["overlaps"][0]["status"] == "intentional"
