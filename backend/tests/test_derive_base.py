"""derive_base (#184) — wall base LF from committed rooms, through the pencil
contract. Ported from OpenTakeoff's derive_base (Kentucky-ai/opentakeoff#148);
what the port pins here:

- base LF = room perimeter − the openings the CALLER states — the claim is
  server-stamped on origin.derived and never guessed;
- sources are ACCEPTED floor shapes only: an unreviewed floor proposal is
  named in `withheld`, never derived from (a claim stacked on a claim);
- propose:false (the default) measures and reports without writing — the
  derive_transitions look-first doctrine;
- all-or-nothing: any bad opening claim, a room with no perimeter, or
  openings meeting a room's whole perimeter refuses the call before anything
  lands in the doc;
- the runs land as pencil (reviewed:False) linear shapes re-using the room's
  ring CLOSED, label carried for the bid sheet's By Room buckets, one per
  accepted source room — an estimator's Accept away from ink.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
RING = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3]]


def _seed(tmp, shapes):
    doc = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [{"sheet_id": "plan.pdf#16", "units_per_px": 0.05}],
        "conditions": [
            {"id": "c1", "finish_tag": "CPT-01", "flooring_type": "carpet"},
            {"id": "c2", "finish_tag": "RB-1", "flooring_type": "base"},
        ],
        "shapes": list(shapes),
    }
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps(doc))
    return doc


def _read_doc(tmp):
    return json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())


def _room(sid, perimeter=26.0, label=None, origin=None):
    s = {"id": sid, "gid": f"g-{sid}", "sheet_id": "plan.pdf#16", "condition_id": "c1",
         "measure_role": "floor_area", "verts_norm": [list(p) for p in RING],
         "computed": {"area_sf": 60.0, "perimeter_lf": perimeter}}
    if label:
        s["label"] = label
    if origin:
        s["origin"] = origin
    return s


PENCIL = {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": False}


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    _seed(tmp_path, [
        _room("shp-room-1", label="CORRIDOR 101"),
        _room("shp-room-2", perimeter=40.0,
              origin={"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": True}),
        _room("shp-pencil-1", origin=dict(PENCIL)),
    ])
    c = TestClient(main.app)
    c.cookies.clear()   # the agent calls: agent header only, no human session
    return c, tmp_path


def _derive(client, **kw):
    body = {"source_condition": "CPT-01", "condition": "RB-1", **kw}
    return client.post("/api/projects/p1/canvas/derive-base", json=body, headers=HDR)


def test_requires_agent_token(ws):
    client = TestClient(main.app)   # a signed-in manager, no agent token
    r = client.post("/api/projects/p1/canvas/derive-base",
                    json={"source_condition": "CPT-01", "condition": "RB-1"})
    assert r.status_code == 403


def test_dry_run_measures_and_writes_nothing(ws):
    client, tmp = ws
    r = _derive(client)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["proposed"] == 0 and d["shape_ids"] == [] and d["pending_review"] is False
    # human ink AND accepted agent work both count as committed sources
    by_id = {x["source_shape_id"]: x for x in d["rooms"]}
    assert set(by_id) == {"shp-room-1", "shp-room-2"}
    assert by_id["shp-room-1"]["gross_lf"] == 26 and by_id["shp-room-1"]["net_lf"] == 26
    assert by_id["shp-room-1"]["label"] == "CORRIDOR 101"
    assert d["total_lf"] == 66
    # the pencil room is a named withholding, not a silent drop
    assert [w["shape_id"] for w in d["withheld"]] == ["shp-pencil-1"]
    assert d["withheld"][0]["reason"] == "unreviewed_source"
    assert len(_read_doc(tmp)["shapes"]) == 3


def test_propose_lands_closed_pencil_runs_with_the_claim(ws):
    client, tmp = ws
    r = _derive(client, propose=True,
                openings=[{"shape_id": "shp-room-1", "lf": 3},
                          {"shape_id": "shp-room-1", "lf": 3},
                          {"shape_id": "shp-room-2", "lf": 6}])
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["proposed"] == 2 and d["pending_review"] is True and len(d["shape_ids"]) == 2
    by_id = {x["source_shape_id"]: x for x in d["rooms"]}
    assert by_id["shp-room-1"]["openings_lf"] == 6 and by_id["shp-room-1"]["net_lf"] == 20
    assert by_id["shp-room-2"]["openings_lf"] == 6 and by_id["shp-room-2"]["net_lf"] == 34
    assert d["total_lf"] == 54

    doc = _read_doc(tmp)
    minted = {s["id"]: s for s in doc["shapes"] if s["id"] in set(d["shape_ids"])}
    run = minted[by_id["shp-room-1"]["base_shape_id"]]
    assert run["measure_role"] == "linear" and run["condition_id"] == "c2"
    # the ring re-used, CLOSED — first vertex repeated so the run traces the
    # whole boundary; the openings live on origin.derived, not the geometry
    assert run["verts_norm"] == [list(p) for p in RING] + [list(RING[0])]
    assert run["label"] == "CORRIDOR 101"
    o = run["origin"]
    assert o["method"] == "mcp_agent_v1" and o["actor"] == "agent:mcp" and o["reviewed"] is False
    # the room as it was derived from (its condition and outline), so the base follows a later split or re-tag
    import floor_auto
    assert o["derived"] == {"from_shape_id": "shp-room-1", "gross_lf": 26, "openings_lf": 6,
                            "from_condition_id": "c1", "from_ring": floor_auto.ring_sig(RING)}
    assert o["proposed_verts_norm"] == run["verts_norm"]
    # computed is deliberately NOT stamped here — the canvas heal prices it
    # through lib/shapeMetrics, the one role-aware computer
    assert "computed" not in run


def test_tag_resolution_uses_identity_not_spelling(ws):
    client, _ = ws
    r = client.post("/api/projects/p1/canvas/derive-base",
                    json={"source_condition": "cpt-01", "condition": "rb-1"}, headers=HDR)
    assert r.status_code == 200
    assert r.json()["condition"] == "RB-1"


def _conditions(tmp):
    return {c["finish_tag"]: c for c in _read_doc(tmp)["conditions"]}


def test_a_new_base_tag_is_made_on_first_use_as_open_source_does(ws):
    """founder retest 2026-11-28: derive_base refused "no condition 'RB-2'" where the open-source server makes the tag."""
    client, tmp = ws
    assert "RB-2" not in _conditions(tmp)
    r = client.post("/api/projects/p1/canvas/derive-base", headers=HDR,
                    json={"source_condition": "CPT-01", "condition": "RB-2", "propose": True, "boundary_only": True})
    assert r.status_code == 200, r.text
    out = r.json()
    made = _conditions(tmp)["RB-2"]
    assert out["proposed"] == 2 and out["condition"] == "RB-2"      # the two accepted rooms; the pencil one is withheld
    assert out["condition_created"] == {"condition_id": made["id"], "tag": "RB-2", "measure_kind": "linear"}
    # a base condition by what derive_base makes: Flooring, never General (review 2026-12-03: WB-1 booked General)
    assert made.get("flooring_type") == "base" and made.get("trade", "") in ("", "flooring")
    # the same condition add_condition makes for a linear tag: the run lands under it, and it is measured in LF
    runs = [s for s in _read_doc(tmp)["shapes"] if s.get("measure_role") == "linear"]
    assert len(runs) == 2 and {s["condition_id"] for s in runs} == {made["id"]}
    # a second call finds it: nothing is made twice
    again = client.post("/api/projects/p1/canvas/derive-base", headers=HDR,
                        json={"source_condition": "CPT-01", "condition": "rb-2", "boundary_only": True})
    assert again.status_code == 200 and "condition_created" not in again.json()
    assert len([c for c in _read_doc(tmp)["conditions"] if c["finish_tag"].upper() == "RB-2"]) == 1


def test_the_measure_only_look_makes_no_condition_and_a_refusal_takes_it_back(ws):
    # review 2026-12-03: propose:false said "nothing was written" but had created WB-1
    client, tmp = ws
    ok = client.post("/api/projects/p1/canvas/derive-base", headers=HDR,
                     json={"source_condition": "CPT-01", "condition": "RB-3", "boundary_only": True})
    assert ok.status_code == 200 and ok.json()["proposed"] == 0 and "RB-3" not in _conditions(tmp)
    assert ok.json()["condition"] == "RB-3" and ok.json()["total_lf"] > 0 and "nothing was written" in ok.json()["note"]
    assert ok.json()["condition_to_create"]["tag"] == "RB-3" and "condition_created" not in ok.json()
    # a call that is then refused leaves no stray empty condition behind
    bad = client.post("/api/projects/p1/canvas/derive-base", headers=HDR,
                      json={"source_condition": "CPT-01", "condition": "RB-4", "propose": True,
                            "openings": [{"shape_id": "shp-room-1", "lf": 26}]})
    assert bad.status_code == 422 and "meet or exceed" in bad.json()["detail"]
    assert "RB-4" not in _conditions(tmp)


def test_a_missing_source_still_refuses_and_makes_nothing(ws):
    client, tmp = ws
    r = client.post("/api/projects/p1/canvas/derive-base", headers=HDR,
                    json={"source_condition": "nope-9", "condition": "RB-5", "propose": True})
    assert r.status_code == 422 and "no condition" in r.json()["detail"]
    assert "RB-5" not in _conditions(tmp)


def test_refusals_are_all_or_nothing(ws):
    client, tmp = ws
    cases = [
        # base never lands on its source tag
        ({"source_condition": "CPT-01", "condition": "cpt-01"}, "its OWN condition"),
        # an unknown SOURCE names the real tags (an unknown target is made on first use: see the next tests)
        ({"source_condition": "nope-9", "condition": "RB-1"}, "no condition"),
        # opening claims: unknown id, pencil id, negative lf, >= perimeter
        ({"openings": [{"shape_id": "shp-nope", "lf": 3}]}, "not an accepted floor shape"),
        ({"openings": [{"shape_id": "shp-pencil-1", "lf": 3}]}, "still pencil"),
        ({"openings": [{"shape_id": "shp-room-1", "lf": -1}]}, ">= 0"),
        ({"openings": [{"shape_id": "shp-room-1", "lf": 26}]}, "meet or exceed"),
    ]
    for extra, msg in cases:
        body = {"source_condition": "CPT-01", "condition": "RB-1", "propose": True, **extra}
        r = client.post("/api/projects/p1/canvas/derive-base", json=body, headers=HDR)
        assert r.status_code == 422, f"{extra} -> {r.status_code}"
        assert msg in r.json()["detail"], f"{extra}: {r.json()['detail']}"
    # every refusal above asked to WRITE — none did
    assert len(_read_doc(tmp)["shapes"]) == 3


def test_pencil_only_sources_refuse_with_the_accept_hint(ws):
    client, tmp = ws
    doc = _read_doc(tmp)
    doc["shapes"] = [s for s in doc["shapes"] if s["id"] == "shp-pencil-1"]
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = _derive(client)
    assert r.status_code == 422
    assert "still pencil" in r.json()["detail"] and "Accept" in r.json()["detail"]


def test_room_without_perimeter_refuses_whole_call(ws):
    client, tmp = ws
    doc = _read_doc(tmp)
    for s in doc["shapes"]:
        if s["id"] == "shp-room-2":
            s.pop("computed")
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = _derive(client, propose=True)
    assert r.status_code == 422
    assert "no perimeter yet" in r.json()["detail"]
    assert len(_read_doc(tmp)["shapes"]) == 3


def test_opened_finishing_suite_proposes_base_on_a_general_project(ws):
    import suites
    client, root = ws
    store.update_project('p1', work_packages=[{'id':'general', 'label':'General', 'trade':'general'}],
        active_work_package_id='general')
    doc = _read_doc(root)
    for condition in doc['conditions']:
        condition['work_package_id'] = 'general'
    (root / 'p1/takeoff_canvas/annotations.json').write_text(json.dumps(doc))
    suites.set_enabled(set())
    human = TestClient(main.app)
    response = human.put('/api/projects/p1/suites/flooring', json={'open': True})
    assert response.status_code == 200, response.text
    response = _derive(client, propose=True, openings=[{'shape_id':'shp-room-1','lf':6}])
    assert response.status_code == 200, response.text
    assert response.json()['proposed'] == 2 and response.json()['total_lf'] == 60
    assert store.get_project('p1')['work_packages'][0]['trade'] == 'general'
    assert not suites.is_on('flooring')
    assert human.put('/api/projects/p1/suites/flooring', json={'open': False}).status_code == 200
    before = _read_doc(root)
    assert _derive(client, propose=True).status_code == 409
    assert _read_doc(root) == before


GENERAL_PKG = {'id': 'general', 'label': 'General takeoff', 'trade': 'general'}
FLOOR_PKG = {'id': 'flooring', 'label': 'Flooring', 'trade': 'flooring', 'suite_id': 'flooring'}
DRYWALL_PKG = {'id': 'drywall', 'label': 'Drywall', 'trade': 'drywall', 'suite_id': 'drywall'}


@pytest.mark.parametrize('packages,company,status', [
    ([GENERAL_PKG, FLOOR_PKG, DRYWALL_PKG], None, 200),   # live 2026-10-18 Multi-Trade: General active, Flooring enabled
    # owner 2026-10-21: General takeoff reaches the suites of the company's trades, with or without a Flooring package
    ([GENERAL_PKG, DRYWALL_PKG], ['flooring', 'drywall'], 200),
    ([GENERAL_PKG], ['flooring', 'paint'], 200),
    # owner 2026-10-31: "Why do we show them flooring at all if they didn't select flooring?"
    ([GENERAL_PKG], ['roofing'], 409),
    ([GENERAL_PKG], None, 409),
])
def test_an_enabled_flooring_package_derives_base_while_general_is_active(ws, packages, company, status):
    """owner 2026-10-18: suite tools follow the ENABLED work packages, whichever one is active. The base lands on the
    condition named (RB-1, booked to its own package); the active package is not changed."""
    client, root = ws
    if company is not None:
        import settings
        settings.update_settings(trades_in_scope=company)
    store.update_project('p1', work_packages=packages, active_work_package_id='general')
    doc = _read_doc(root)
    for condition in doc['conditions']:
        condition['work_package_id'] = 'flooring' if status == 200 else 'general'
    (root / 'p1/takeoff_canvas/annotations.json').write_text(json.dumps(doc))
    before = _read_doc(root)
    response = _derive(client, propose=True)
    assert response.status_code == status, response.text
    if status == 200:
        assert response.json()['proposed'] == 2
        runs = [s for s in _read_doc(root)['shapes'] if s['id'] in response.json()['shape_ids']]
        assert {s['condition_id'] for s in runs} == {'c2'}
    else:
        assert response.json()['detail']['code'] == 'suite_not_selected'
        assert _read_doc(root) == before
    assert store.get_project('p1')['active_work_package_id'] == 'general'


def test_a_closed_suite_still_refuses_an_enabled_package(ws):
    client, root = ws
    store.update_project('p1', work_packages=[GENERAL_PKG, FLOOR_PKG], active_work_package_id='general',
                         closed_suites=['flooring'])
    assert _derive(client, propose=True).status_code == 409


def test_explicit_boundary_uses_full_accepted_ring_without_guessing_open_edges(ws, monkeypatch):
    client, _ = ws
    # A real source trial lost an entire south edge in automatic wall-hugging.
    # A requested gross boundary must not inherit that inference.
    def unexpected(*args, **kwargs):
        raise AssertionError("gross boundary must not inspect/infer wall openings")
    monkeypatch.setattr(main, "_wall_hug_runs", unexpected)
    monkeypatch.setattr(main, "_fills_wall_runs", unexpected)
    out = _derive(client, boundary_only=True, propose=True,
                  openings=[{"shape_id": "shp-room-1", "lf": 3}])
    assert out.status_code == 200, out.text
    data = out.json()
    assert data["total_lf"] == 63
    assert data["pending_review"] is True
    rooms = {r["source_shape_id"]: r for r in data["rooms"]}
    assert rooms["shp-room-1"]["gross_lf"] == 26
    assert rooms["shp-room-1"]["net_lf"] == 23
    assert [w["shape_id"] for w in data["withheld"]] == ["shp-pencil-1"]
    assert all(not r.get("wall_hug") for r in data["rooms"])


@pytest.mark.parametrize("extra", [{"boundary_only": "false"}, {"boundary_only": True, "fills": True}])
def test_boundary_mode_rejects_ambiguous_or_nonboolean_inputs(ws, extra):
    client, root = ws
    before = _read_doc(root)
    assert _derive(client, propose=True, **extra).status_code == 422
    assert _read_doc(root) == before


def test_include_pencil_derives_from_pencil_rooms_and_skip_existing_never_twice(ws):
    """Decision on #479 (owner 2026-10-18): one Keep all lands floors and base together, so base derives from the rooms
    still pencil when asked (include_pencil), limited to the rooms named (shape_ids), and a re-run skips rooms that
    already have their base run."""
    client, _ = ws
    r = _derive(client, include_pencil=True, shape_ids=["shp-pencil-1"], propose=True, skip_existing=True)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["proposed"] == 1 and [x["source_shape_id"] for x in d["rooms"]] == ["shp-pencil-1"] and d["withheld"] == []
    doc = main._read_annotations("p1")
    run = next(s for s in doc["shapes"] if s["id"] in d["shape_ids"])
    assert run["origin"]["reviewed"] is False and run["origin"]["derived"]["from_pencil"] is True
    assert run["origin"]["derived"]["from_shape_id"] == "shp-pencil-1"
    again = _derive(client, include_pencil=True, shape_ids=["shp-pencil-1"], propose=True, skip_existing=True).json()
    assert again["proposed"] == 0 and again["rooms"] == []
    assert len(main._read_annotations("p1")["shapes"]) == len(doc["shapes"])
    # without include_pencil the old contract stands: the pencil room is withheld
    assert _derive(client).json()["withheld"][0]["reason"] == "unreviewed_source"


def test_a_wall_hug_that_keeps_under_half_the_ring_is_not_trusted(ws, monkeypatch):
    """Live 2026-10-19, Restaurant: the hug kept 39 of the dining room's 240 LF and 0.05 of Men's 109's 41: it was
    not reading those walls. Under half kept, the ring goes on (the glass / door / open cuts take out what carries none)."""
    client, _ = ws
    monkeypatch.setattr(main, "_fills_wall_runs", lambda *a, **k: None)
    monkeypatch.setattr(main, "_wall_hug_runs",
                        lambda pid, s, upp: {"runs": [[[0.1, 0.1], [0.2, 0.1]]], "kept_lf": 3.0, "skipped_lf": 23.0})
    monkeypatch.setattr(main, "_cut_doors", lambda *a, **k: None)
    rooms = {x["source_shape_id"]: x for x in _derive(client, fills=True).json()["rooms"]}
    r = rooms["shp-room-1"]
    assert r["gross_lf"] == 26 and not r.get("wall_hug") and r["hug_ignored"] == {"kept_lf": 3.0, "of_lf": 26.0}
    # a hug that keeps most of the ring is still the runs
    monkeypatch.setattr(main, "_wall_hug_runs",
                        lambda pid, s, upp: {"runs": [[[0.1, 0.1], [0.4, 0.1], [0.4, 0.3]]], "kept_lf": 20.0, "skipped_lf": 6.0})
    r = {x["source_shape_id"]: x for x in _derive(client, fills=True).json()["rooms"]}["shp-room-1"]
    assert r["wall_hug"] and r["gross_lf"] == 20.0


def test_a_door_the_wall_hug_already_skipped_is_not_deducted_twice(ws, monkeypatch):
    """Trade round 2026-11-21: the agent stated each bedroom's door widths while the hug had already left the doorways
    out (no wall behind them); every door came off twice. A stated opening only comes off what the hug did not skip."""
    client, _ = ws
    monkeypatch.setattr(main, "_fills_wall_runs", lambda *a, **k: None)
    monkeypatch.setattr(main, "_wall_hug_runs",
                        lambda pid, s, upp: {"runs": [[[0.1, 0.1], [0.4, 0.1], [0.4, 0.3]]], "kept_lf": 20.0, "skipped_lf": 3.0})
    monkeypatch.setattr(main, "_cut_doors", lambda *a, **k: None)
    r = {x["source_shape_id"]: x for x in _derive(client, fills=False, openings=[{"shape_id": "shp-room-1", "lf": 3.0}])
         .json()["rooms"]}["shp-room-1"]
    assert r["wall_hug"] and r["gross_lf"] == 20.0 and r["net_lf"] == 20.0     # the 3 LF door was already a gap
    r = {x["source_shape_id"]: x for x in _derive(client, fills=False, openings=[{"shape_id": "shp-room-1", "lf": 5.0}])
         .json()["rooms"]}["shp-room-1"]
    assert r["net_lf"] == 18.0                                                  # only the 2 LF the hug did not skip


def test_a_room_whose_doorway_is_cut_proposes_its_runs(ws, monkeypatch):
    """Live 2026-10-19, Restaurant A110 (#631 on the test workspace): a room whose only change was the doorway cut went to
    propose with no skipped_open_lf and the derive call was a 500 (KeyError)."""
    import sheet_image
    client, _ = ws
    monkeypatch.setattr(main, "_fills_wall_runs", lambda *a, **k: None)
    monkeypatch.setattr(main, "_wall_hug_runs", lambda *a, **k: None)
    monkeypatch.setattr(sheet_image, "sheet_page_pt", lambda src, sid: (100.0, 100.0, 0))
    # the seeded sheet's scale: 10 ft per page width (100 pt x 2 x 0.05); the doorway lies on the room's top edge (y = 1 ft)
    monkeypatch.setattr(main, "_sheet_doorways", lambda pid, sid, u, cache: [((2.0, 1.0), (3.0, 1.0))])
    out = _derive(client, fills=True, propose=True)
    assert out.status_code == 200, out.text
    room = {r["source_shape_id"]: r for r in out.json()["rooms"]}["shp-room-1"]
    assert room["wall_hug"] and 0.9 <= room["door_lf"] <= 1.3 and room["skipped_open_lf"] == 0.0


def test_a_door_hung_in_a_storefront_set_into_a_thick_wall_is_cut_from_the_run_along_it(monkeypatch):
    """Live 2026-10-20, Restaurant A110: entrances 100A and 101A hang in storefront frames set into the exterior wall, their
    leaves 0.71-0.72 ft out from the room's face, and the base ran across both. A run parallel to a doorway is cut out
    to a wall's depth (DOOR_DEEP_FT); across it, only DOOR_CUT_FT, as before."""
    import sheet_image
    monkeypatch.setattr(sheet_image, "sheet_page_pt", lambda src, sid: (100.0, 100.0, 0))      # 10 ft a side at upp 0.05
    ring = [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]                                    # 1-9 ft, perimeter 32

    def cut(doorways, floors=None):
        monkeypatch.setattr(main, "_sheet_doorways", lambda pid, sid, u, cache: doorways)
        room = {"gross_lf": 32.0}
        main._cut_doors("p1", {"sheet_id": "plan.pdf#16", "verts_norm": ring}, room, 0.05, 0.0, {}, floors)
        return room.get("door_lf", 0.0)
    assert 2.7 <= cut([((4.0, 0.3), (7.0, 0.3))]) <= 3.3          # the leaf 0.7 ft out past the top edge: the doorway
    assert 2.7 <= cut([((4.0, 0.3), (7.0, 0.3))], [ring]) <= 3.3  # ...in the wall, outside every floor
    assert cut([((4.0, -0.5), (7.0, -0.5))]) == 0.0               # 1.5 ft out: another wall's door
    assert cut([((5.0, 0.5), (5.0, 1.5))]) <= 1.3                 # a doorway across the edge keeps the near reach
    # a doorway over another room's floor is a leaf read open (Multi-Trade A1.1's door 2): the near reach only
    beyond = [[0.0, -0.6], [1.0, -0.6], [1.0, 0.03], [0.0, 0.03]]
    assert cut([((4.0, 0.0), (7.0, 0.0))], [ring, beyond]) == 0.0
    assert 2.7 <= cut([((4.0, 0.0), (7.0, 0.0))]) <= 3.3


def test_the_room_binder_gets_base_runs_cut_at_the_doors(ws, monkeypatch):
    """owner 2026-10-20: "we dont do base in doorways". The canvas room binder drew base on the closed ring of every
    bound room; it now asks canvas/base-runs, which makes derive_base's cuts on rings not yet saved and writes nothing."""
    import sheet_image
    _client, root = ws
    human = TestClient(main.app)   # a signed-in person: the binder runs in the browser
    monkeypatch.setattr(main, "_fills_wall_runs", lambda *a, **k: None)
    monkeypatch.setattr(main, "_wall_hug_runs", lambda *a, **k: None)
    monkeypatch.setattr(sheet_image, "sheet_page_pt", lambda src, sid: (100.0, 100.0, 0))
    monkeypatch.setattr(main, "_sheet_doorways", lambda pid, sid, u, cache: [((2.0, 1.0), (3.0, 1.0))])
    before = _read_doc(root)
    ring = [[0.5, 0.1], [0.8, 0.1], [0.8, 0.3], [0.5, 0.3]]   # no doorway on this one
    out = human.post("/api/projects/p1/canvas/base-runs", json={"sheet_id": "plan.pdf#16", "rings": [RING, ring]})
    assert out.status_code == 200, out.text
    cut, whole = out.json()["rooms"]
    assert cut["wall_hug"] and 0.9 <= cut["door_lf"] <= 1.3 and len(cut["runs"]) >= 1
    assert all(len(r) >= 2 for r in cut["runs"]) and cut["net_lf"] < cut["gross_lf"] + 0.01
    assert not whole["wall_hug"] and whole["runs"] == [ring + [ring[0]]]
    assert _read_doc(root) == before


def test_base_runs_refuses_bad_rings(ws):
    human = TestClient(main.app)
    for rings in ([[[0, 0], [1, 1]]], [[[0, 0], [1, "x"], [0, 1]]], "nope"):
        r = human.post("/api/projects/p1/canvas/base-runs", json={"sheet_id": "plan.pdf#16", "rings": rings})
        assert r.status_code == 422, rings


def test_with_openings_stated_a_wall_the_hug_could_not_read_is_not_dropped(ws, monkeypatch):
    """Demo 2026-11-21 (911 call center, south wall): with the door widths stated, the stroke hug left out the whole
    15.83 LF wall as "open" beside a 4.84 LF door (scaled here to the fixture ring). Only the stated opening comes off."""
    client, _ = ws
    monkeypatch.setattr(main, "_fills_wall_runs", lambda *a, **k: None)
    monkeypatch.setattr(main, "_wall_hug_runs",
                        lambda pid, s, upp: {"runs": [[[0.1, 0.1], [0.4, 0.1], [0.4, 0.3]]], "kept_lf": 16.17, "skipped_lf": 9.83})
    monkeypatch.setattr(main, "_cut_doors", lambda *a, **k: None)
    r = {x["source_shape_id"]: x for x in _derive(client, fills=False, openings=[{"shape_id": "shp-room-1", "lf": 4.84}])
         .json()["rooms"]}["shp-room-1"]
    assert not r.get("wall_hug") and r["hug_ignored"]["skipped_lf"] == 9.83
    assert r["net_lf"] == round(26 - 4.84, 2), r


def test_derive_base_answers_with_the_plan_indexer_locked(ws, monkeypatch):
    """Owner 2026-11-21: reading a room's doors off the sheet is local work; derive_base never answers 402 for it."""
    import plan_reading
    client, _ = ws
    monkeypatch.setattr(plan_reading, "allowed", lambda: False)
    monkeypatch.delenv(plan_reading.GRANT_ENV, raising=False)
    out = _derive(client, fills=True)
    assert out.status_code == 200, out.text


def test_drawn_doors_come_out_without_fills_unless_openings_are_stated(ws, monkeypatch):
    """Review 2026-12-03: derive_base (no fills) left bath door 4A in the base, openings 0. A room the caller states no
    openings for has its drawn doorways cut; a room with stated openings keeps the stated claim only."""
    import sheet_image
    client, _ = ws
    monkeypatch.setattr(main, "_fills_wall_runs", lambda *a, **k: None)
    monkeypatch.setattr(main, "_wall_hug_runs", lambda *a, **k: None)
    monkeypatch.setattr(sheet_image, "sheet_page_pt", lambda src, sid: (100.0, 100.0, 0))
    monkeypatch.setattr(main, "_sheet_doorways", lambda pid, sid, u, cache: [((2.0, 1.0), (3.0, 1.0))])
    room = {r["source_shape_id"]: r for r in _derive(client).json()["rooms"]}["shp-room-1"]
    assert 0.9 <= room["door_lf"] <= 1.3 and room["net_lf"] < 26
    stated = _derive(client, openings=[{"shape_id": "shp-room-1", "lf": 3}])
    room = {r["source_shape_id"]: r for r in stated.json()["rooms"]}["shp-room-1"]
    assert "door_lf" not in room and room["net_lf"] == 23


def test_doorways_fall_back_to_the_free_door_reader(monkeypatch):
    """Without the Plan Indexer's swings the free door reader's jamb lines are the doorways; dashed doors stay out."""
    import os_reading
    import served_reading
    import sheet_image
    monkeypatch.setattr(sheet_image, "sheet_page_pt", lambda src, sid: (100.0, 200.0, 0))

    def no_indexer(*a, **k):
        raise RuntimeError("plan indexer unavailable")
    monkeypatch.setattr(served_reading, "door_swings_swings", no_indexer)
    monkeypatch.setattr(os_reading, "doors", lambda pid, sheet, fpp: {"doors": [
        {"jamb_line_norm": [[0.1, 0.1], [0.2, 0.1]], "dashed": False},
        {"jamb_line_norm": [[0.5, 0.5], [0.6, 0.5]], "dashed": True}]})
    got = main._sheet_doorways("p1", "plan.pdf#1", 0.05, {})
    assert len(got) == 1
    (ax, ay), (bx, by) = got[0]
    assert (round(ax, 6), round(ay, 6), round(bx, 6), round(by, 6)) == (1.0, 2.0, 2.0, 2.0)   # 0.1 ft per pt


def test_a_room_labelled_only_with_its_tag_gives_the_base_no_room_name(ws):
    """Review 2026-12-03: the proposal listed WB-1's scope as "- LVT-1": the floor shape's label was its own tag."""
    client, tmp = ws
    doc = _read_doc(tmp)
    for s in doc["shapes"]:
        if s["id"] == "shp-room-2":
            s["label"] = "cpt-01"
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = _derive(client, propose=True)
    assert r.status_code == 200, r.text
    runs = {s["origin"]["derived"]["from_shape_id"]: s for s in _read_doc(tmp)["shapes"] if s["id"] in r.json()["shape_ids"]}
    assert runs["shp-room-1"]["label"] == "CORRIDOR 101" and "label" not in runs["shp-room-2"]
