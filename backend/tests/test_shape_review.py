"""Keep / delete / dismiss the shapes the person names, as ONE approval card the person clicks (shape_review.py).

Fictional fixtures only. Live 2026-11-06 (new-user run D): "Remove that A110 WT-1 run so WT-1 is only the elevation
face" was answered "I can't take that one off: the run is accepted"; "keep the A610 faces" left the pencil faces on a
sheet the canvas did not have open.
"""
import main
from modules.estimator_guide import pipeline
from test_agent_approvals import env  # noqa: F401 - fixture


def _doc(pid):
    main._write_annotations(pid, {
        "conditions": [{"id": "c-wt1", "finish_tag": "WT-1", "flooring_type": "ceramic", "buildup": []},
                       {"id": "c-wt2", "finish_tag": "WT-2", "flooring_type": "ceramic", "buildup": []}],
        "sheets": [{"sheet_id": "set.pdf#3", "sheet_number": "A110"}, {"sheet_id": "set.pdf#9", "sheet_number": "A610"}],
        "shapes": [
            {"id": "run-a110", "sheet_id": "set.pdf#3", "condition_id": "c-wt1", "measure_role": "linear", "label": "Restroom 104",
             "verts_norm": [[0.1, 0.1], [0.4, 0.1]], "computed": {"perimeter_lf": 30.0},
             "origin": {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": True}},
            {"id": "face-wt1", "sheet_id": "set.pdf#9", "condition_id": "c-wt1", "measure_role": "floor_area", "label": "Elev 1",
             "verts_norm": [[0.1, 0.1], [0.3, 0.1], [0.3, 0.2]], "computed": {"area_sf": 80.0},
             "origin": {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": False}},
            {"id": "face-wt2", "sheet_id": "set.pdf#9", "condition_id": "c-wt2", "measure_role": "floor_area",
             "verts_norm": [[0.5, 0.1], [0.7, 0.1], [0.7, 0.2]], "computed": {"area_sf": 40.0},
             "origin": {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": False}},
        ]})


def _card(agent, pid, body):
    r = agent.post(f"/api/projects/{pid}/canvas/shape-review", json=body)
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "approval_required"
    return detail["approval"]


def test_delete_a_kept_run_is_one_card_the_persons_click_does_and_undo_restores(env):  # noqa: F811
    user, agent, pid = env
    _doc(pid)
    card = _card(agent, pid, {"op": "delete", "shape_ids": ["run-a110"], "reason": "WT-1 is only the elevation face"})
    rows = card["preview"]["rows"]
    assert rows == [{"shape_id": "run-a110", "finish_tag": "WT-1", "sheet": "A110", "qty": 30.0, "unit": "LF",
                     "label": "Restroom 104"}]
    assert {"finish_tag": "WT-1", "unit": "LF", "from": 30.0, "to": 0.0} in card["preview"]["totals"]
    # nothing changed before the click; no manager grant was asked for
    assert any(s["id"] == "run-a110" for s in main._read_annotations(pid)["shapes"])
    assert main._correction_permission(main._read_annotations(pid))["enabled"] is False
    done = user.post(f"/api/projects/{pid}/agent-approvals/{card['approval_id']}/decision",
                     json={"approve": True, "execute": True})
    assert done.status_code == 200 and done.json()["state"] == "committed", done.text
    result = done.json()["result"]
    ann = main._read_annotations(pid)
    assert not any(s["id"] == "run-a110" for s in ann["shapes"])
    assert [t["shape_id"] for t in ann["removed_shapes"]] == ["run-a110"]
    # a stale canvas tab saving the run back is refused, its other work kept
    stale = {**ann, "base_rev": ann["rev"], "shapes": [*ann["shapes"], {"id": "run-a110", "sheet_id": "set.pdf#3",
             "condition_id": "c-wt1", "measure_role": "linear", "verts_norm": [[0.1, 0.1], [0.4, 0.1]],
             "origin": {"reviewed": True}}]}
    stale.pop("rev", None)
    assert user.put(f"/api/projects/{pid}/canvas/annotations", json=stale).status_code == 200
    assert not any(s["id"] == "run-a110" for s in main._read_annotations(pid)["shapes"])
    # Undo puts it back exactly, once
    undo = user.post(f"/api/projects/{pid}/canvas/shape-review/{result['undo_id']}/undo")
    assert undo.status_code == 200, undo.text
    back = next(s for s in main._read_annotations(pid)["shapes"] if s["id"] == "run-a110")
    assert back["label"] == "Restroom 104" and back["origin"]["reviewed"] is True
    assert not main._read_annotations(pid).get("removed_shapes")
    assert user.get(f"/api/projects/{pid}/agent-approvals/{card['approval_id']}").json()["result"]["undone"] is True
    assert user.post(f"/api/projects/{pid}/canvas/shape-review/{result['undo_id']}/undo").status_code == 409
    assert agent.post(f"/api/projects/{pid}/canvas/shape-review/{result['undo_id']}/undo").status_code == 403


def test_keep_the_faces_on_a_sheet_not_open_by_sheet_number(env):  # noqa: F811
    user, agent, pid = env
    _doc(pid)
    card = _card(agent, pid, {"op": "keep", "sheets": ["A610"], "reason": "keep the A610 faces"})
    assert sorted(r["shape_id"] for r in card["preview"]["rows"]) == ["face-wt1", "face-wt2"]
    assert all(r["sheet"] == "A610" for r in card["preview"]["rows"])
    done = user.post(f"/api/projects/{pid}/agent-approvals/{card['approval_id']}/decision",
                     json={"approve": True, "execute": True}).json()
    assert done["state"] == "committed"
    by_id = {s["id"]: s for s in main._read_annotations(pid)["shapes"]}
    assert by_id["face-wt1"]["origin"]["reviewed"] is True and by_id["face-wt1"]["origin"]["accepted_ts"]
    # sent to the estimate in the same step, and stamped as sent
    model = pipeline.load_model(pid)
    wt = {si.finish_tag: si.measure for si in model.scope_items}
    assert wt["WT-1"].area_sf and wt["WT-2"].area_sf
    conds = {c["id"]: c for c in main._read_annotations(pid)["conditions"]}
    assert conds["c-wt1"].get("committed_fp")
    user.post(f"/api/projects/{pid}/canvas/shape-review/{done['result']['undo_id']}/undo").raise_for_status()
    assert main._read_annotations(pid)["shapes"][1]["origin"]["reviewed"] is False


def test_the_persons_own_keep_runs_at_once_and_refusals_name_the_shape(env):  # noqa: F811
    user, agent, pid = env
    _doc(pid)
    r = user.post(f"/api/projects/{pid}/canvas/shape-review", json={"op": "keep", "shape_ids": ["face-wt2"]})
    assert r.status_code == 200 and r.json()["changed"] == 1, r.text
    # dismiss back to suggestions; keeping a kept shape or deleting a pencil is refused with the reason
    bad = agent.post(f"/api/projects/{pid}/canvas/shape-review", json={"op": "delete", "shape_ids": ["face-wt1"]})
    assert bad.status_code == 422 and "still a suggestion" in bad.text
    again = agent.post(f"/api/projects/{pid}/canvas/shape-review", json={"op": "keep", "shape_ids": ["face-wt2"]})
    assert again.status_code == 422 and "already kept" in again.text
    card = _card(agent, pid, {"op": "dismiss", "shape_ids": ["face-wt2"]})
    user.post(f"/api/projects/{pid}/agent-approvals/{card['approval_id']}/decision",
              json={"approve": True, "execute": True}).raise_for_status()
    assert next(s for s in main._read_annotations(pid)["shapes"] if s["id"] == "face-wt2")["origin"]["reviewed"] is False


def test_an_estimator_seal_still_protects_a_kept_shape(env):  # noqa: F811
    user, agent, pid = env
    _doc(pid)
    ann = main._read_annotations(pid)
    ann["approvals"] = [{"id": "ap1", "shape_id": "run-a110", "actor": "estimator"}]
    main._write_annotations(pid, ann)
    r = agent.post(f"/api/projects/{pid}/canvas/shape-review", json={"op": "delete", "shape_ids": ["run-a110"]})
    assert r.status_code == 422 and "seal" in r.text


def test_an_approved_card_the_assistant_carries_out_runs_once(env):  # noqa: F811
    user, agent, pid = env
    _doc(pid)
    body = {"op": "delete", "shape_ids": ["run-a110"], "reason": "remove that run"}
    card = _card(agent, pid, body)
    user.post(f"/api/projects/{pid}/agent-approvals/{card['approval_id']}/decision", json={"approve": True}).raise_for_status()
    r = agent.post(f"/api/projects/{pid}/canvas/shape-review", json={**body, "approval_id": card["approval_id"]})
    assert r.status_code == 200 and r.json()["changed"] == 1, r.text
    again = agent.post(f"/api/projects/{pid}/canvas/shape-review", json={**body, "approval_id": card["approval_id"]})
    assert again.status_code == 200 and again.json().get("replayed") is True
    assert not any(s["id"] == "run-a110" for s in main._read_annotations(pid)["shapes"])
    # without a card the assistant never runs it
    _doc(pid)
    assert agent.post(f"/api/projects/{pid}/canvas/shape-review", json=body).status_code == 409
    assert any(s["id"] == "run-a110" for s in main._read_annotations(pid)["shapes"])


def test_a_pending_agent_shape_never_measured_on_a_canvas_shows_its_ruler_quantity(env):  # noqa: F811
    """An agent's pencil has no stored quantities until a canvas opens it: the card showed "—" for a room on a scaled
    sheet (found driving the MCP server, 2026-11-20). The card now measures it with the shared ruler (verify_takeoff's)."""
    import hashlib
    import pdfdoc
    import store
    user, agent, pid = env
    path = store.PROJECTS_DIR / pid / "source" / "plan.pdf"
    path.parent.mkdir(parents=True, exist_ok=True)
    with pdfdoc.open() as pdf:
        pdf.new_page(width=100, height=100)
        pdf.save(path)
    store.update_project(pid, source_files=[{"name": "plan.pdf", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}])
    main._write_annotations(pid, {
        "conditions": [{"id": "c-lvt", "finish_tag": "LVT-1", "flooring_type": "lvt", "buildup": []}],
        "sheets": [{"sheet_id": "plan.pdf", "units_per_px": 0.5}],
        "shapes": [{"id": "room-1", "sheet_id": "plan.pdf", "condition_id": "c-lvt", "measure_role": "floor_area",
                    "label": "OFFICE 101", "verts_norm": [[0, 0], [.3, 0], [.3, .4], [0, .4]],
                    "origin": {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": False}}]}, server_state=True)
    card = _card(agent, pid, {"op": "keep", "shape_ids": ["room-1"], "reason": "agent traced it"})
    row = card["preview"]["rows"][0]
    assert (row["qty"], row["unit"]) == (1200, "SF")       # 60 x 80 px at 0.5 ft/px
    assert {"finish_tag": "LVT-1", "unit": "SF", "from": 0.0, "to": 1200} in card["preview"]["totals"]


def _unmeasured_doc(pid):
    main._write_annotations(pid, {
        "conditions": [{"id": "c-cpt", "finish_tag": "CPT-7", "flooring_type": "carpet", "buildup": []}],
        "sheets": [{"sheet_id": "set.pdf#2", "sheet_number": "A101"}],
        "shapes": [{"id": "room-a", "sheet_id": "set.pdf#2", "condition_id": "c-cpt", "measure_role": "floor_area",
                    "verts_norm": [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3]],
                    "origin": {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": False}},
                   {"id": "room-b", "sheet_id": "set.pdf#2", "condition_id": "c-cpt", "measure_role": "floor_area",
                    "verts_norm": [[0.5, 0.1], [0.7, 0.1], [0.7, 0.3]],
                    "origin": {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": False}}]})


def test_keep_with_no_canvas_open_measures_the_shapes_on_the_server(env, monkeypatch):  # noqa: F811
    # QA: shapes kept from the chat (no canvas open) went into the estimate at zero quantity
    import shape_review
    user, _agent, pid = env
    _unmeasured_doc(pid)
    monkeypatch.setattr(shape_review, "_ruled", lambda project_id, ann, ids: {i: {"area_sf": 120.0, "perimeter_lf": 44.0} for i in ids})
    r = user.post(f"/api/projects/{pid}/canvas/shape-review", json={"op": "keep", "shape_ids": ["room-a", "room-b"]})
    assert r.status_code == 200, r.text
    assert r.json()["measured"] == ["room-a", "room-b"] and "unmeasured" not in r.json()
    shapes = {s["id"]: s for s in main._read_annotations(pid)["shapes"]}
    assert shapes["room-a"]["computed"] == {"area_sf": 120.0, "perimeter_lf": 44.0}
    item = next(si for si in pipeline.load_model(pid).scope_items if si.finish_tag == "CPT-7")
    assert item.measure.area_sf == 240.0


def test_a_kept_shape_nothing_could_measure_is_named_and_never_sent_as_zero(env, monkeypatch):  # noqa: F811
    import shape_review
    user, agent, pid = env
    _unmeasured_doc(pid)
    monkeypatch.setattr(shape_review, "_ruled", lambda project_id, ann, ids: {})      # no scale on the sheet
    r = user.post(f"/api/projects/{pid}/canvas/shape-review", json={"op": "keep", "shape_ids": ["room-a"]})
    assert r.status_code == 200, r.text
    assert r.json()["unmeasured"] == ["room-a"]
    assert "no measured quantity" in r.json()["note"]
    sent = agent.post(f"/api/projects/{pid}/canvas/commit", json={})          # send_takeoff_to_estimate
    assert sent.status_code == 422, sent.text
    detail = sent.json()["detail"]
    assert detail["code"] == "kept_shapes_unmeasured" and detail["shape_ids"] == ["room-a"]
    assert "scale" in detail["message"]
