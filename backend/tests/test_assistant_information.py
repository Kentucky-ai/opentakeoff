"""What the chat agent is given, and what it must never lose (docs/plans/2026-10-17-agent-chat-information-audit.md).

Each test pins one audit finding at the boundary the MODEL sees: a guard must not replace a takeoff summary, a failed
quantity check must reach the model, the agent's own saves must not make its next estimate write stale."""
import json

import httpx

import agent_tools
from agent_runtime.result_projection import bounded_json
from test_assistant_tools import tool_block, text_block, _json_response


def _proposed():
    return _json_response({"ok": True, "proposed": 1, "shape_ids": ["s1"], "pending_review": True, "candidate_ids": ["cand_a"],
                           "quantities": [{"area_sf": 120}], "verification": "geometry_checked", "rev": 1, "shapes_total": 1,
                           "actor": "agent:mcp", "operation_id": "op-1", "replayed": False})


def _check(status, rows=()):
    return {"project_id": "p1", "artifact_id": "quantity_" + "0" * 64, "status": status,
            "verification_scope": "current_geometry_arithmetic", "workflow_verification": "not_graded",
            "completion_allowed": False, "algorithm": "canvas", "pending_review": True, "shape_checks": list(rows),
            "condition_totals": [], "coverage": {"total": len(rows), "checked": len(rows), "offset": 0, "has_more": False,
                                                 "next_offset": None, "scope": "project"}}


def test_flooring_as_a_trade_is_the_document_path(monkeypatch):
    import main
    import suites
    body = main.AddConditionBody(tag="LVT-1", trade="flooring")
    monkeypatch.setattr(suites, "is_available", lambda suite, project_id=None: suite == "flooring")
    calls = {}

    def fake_projection(record):
        calls["trade_at_projection"] = body.trade
        raise RuntimeError("stop")
    import project_scope
    monkeypatch.setattr(project_scope, "projection", fake_projection)
    try:
        main._add_condition_locked("p1", body, "LVT-1")
    except RuntimeError:
        pass
    assert body.trade == ""


def test_a_sampled_page_never_claims_to_be_the_whole_list():
    payload = {"sheets": [{"sheet": f"s{i}", "title": "X" * 300} for i in range(30)],
               "offset": 0, "has_more": False, "next_offset": None}
    out = json.loads(bounded_json(payload, 4000, len(json.dumps(payload))))
    data = out["data"]
    assert data["has_more"] is True and data["next_offset"] == len(data["sheets"]) < 30


def test_a_sampled_record_keeps_its_ids():
    payload = {"rows": [{**{f"k{i}": i for i in range(40)}, "shape_id": "s1", "condition_id": "c1"}]}
    out = json.loads(bounded_json(payload, 900, len(json.dumps(payload))))
    row = out["data"]["rows"][0]
    assert row.get("shape_id") == "s1" and row.get("condition_id") == "c1"


def test_a_project_chat_follows_the_person_into_another_project(tmp_path, monkeypatch):
    import assistant_history as ah
    import store
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(ah, "_root", lambda pid: (tmp_path / pid / "assistant" if pid else tmp_path / "_workspace"))
    conv = ah.create("pA", "sam")
    moved = ah.adopt("pB", "sam", conv["id"], from_project="pA")
    assert moved and moved["project_id"] == "pB"
    assert ah.get("pB", "sam", conv["id"]) and ah.get("pA", "sam", conv["id"]) is None
    assert ah.adopt("pB", "sam", conv["id"], from_project="pB") is None


def test_every_turn_starts_with_the_live_takeoff_state(tmp_path, monkeypatch):
    """Audit 2026-10-17 M1/H8: conditions (IDs), sheets with their canvas scale state, accepted vs pending, and
    floor-model jobs are in the project block, so orientation does not cost 4-6 tool calls a turn."""
    import time
    import store
    import floor_model
    from agent_runtime import turn_context
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1" / "takeoff_canvas").mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    doc = {"schema": "spline.takeoff_canvas.v1", "project_id": "p1",
           "sheets": [{"sheet_id": "plan.pdf#2", "units_per_px": 0.05, "scale_origin": {"confirmed": True}},
                      {"sheet_id": "plan.pdf#3", "units_per_px": 0.05, "scale_origin": {"confirmed": False}},
                      {"sheet_id": "plan.pdf#4"}],
           "conditions": [{"id": "c1", "finish_tag": "CPT-1", "flooring_type": "carpet_tile", "work_package_id": "floor"},
                          {"id": "c2", "finish_tag": "PT-1", "trade": "paint", "measure_kind": "area"}],
           "shapes": [{"id": "s1", "sheet_id": "plan.pdf#2", "condition_id": "c1", "measure_role": "floor_area",
                       "computed": {"area_sf": 1000}, "origin": {"reviewed": True}},
                      {"id": "s2", "sheet_id": "plan.pdf#2", "condition_id": "c1", "measure_role": "floor_area",
                       "computed": {"area_sf": 234.4}, "origin": {"reviewed": False}}],
           floor_model.JOBS_KEY: {"sh_1": {"sheet_id": "plan.pdf#2", "created": time.time(), "published": {"candidate_count": 12}},
                                  "sh_2": {"sheet_id": "plan.pdf#3", "created": time.time() - 120}}}
    (tmp_path / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    monkeypatch.setattr(turn_context, "_index_sheets", lambda pid: {
        "plan.pdf#2": {"no": "A-101", "title": "FLOOR PLAN", "scale": '1/8" = 1\'-0"'},
        "plan.pdf#9": {"no": "A-601", "title": "FINISH SCHEDULE", "scale": ""}})
    text = turn_context.takeoff_state("p1")
    assert "c1|CPT-1|flooring:carpet_tile|area|floor|1,000 SF (1)|234 SF (1)" in text
    assert "c2|PT-1|paint|area|-|-|-" in text
    assert "plan.pdf#2|A-101|FLOOR PLAN|1/8\" = 1'-0\"|confirmed|1|1|done 12 rooms (job sh_1)" in text
    assert "plan.pdf#3|||-|UNCONFIRMED|0|0|started 2 min ago (job sh_2)" in text
    assert "plan.pdf#4|||-|none|0|0|-" in text
    assert "Indexed sheets not on the canvas (1): plan.pdf#9 (A-601)" in text
    assert "pending proposals 1" in text


def test_the_room_census_maps_every_room_to_its_finish_codes_in_one_result():
    """reconcile_rooms cut 40+ rooms to an 8-room sample; the census lines keep ~120 rooms per page and page the rest."""
    resolved = [{"room": str(100 + i), "name": "OFFICE", "sheet_id": "a.pdf#2", "status": "ok", "bbox_norm": [0.1, 0.1, 0.12, 0.11],
                 "finishes": [{"surface": "floor", "code": "CPT-1", "cell": {"sheet_id": "a.pdf#9", "bbox_norm": [0, 0, 1, 1]}},
                              {"surface": "base", "code": "RB-1", "product": "Roppe 700", "cell": {}},
                              {"surface": "walls", "code": "PT-1", "cell": {}}]} for i in range(300)]
    data = {"sheets_read": 3, "schedules": 1, "resolved": resolved, "typical": [], "not_drawn": [{"room": "999"}],
            "unmatched": [{"room": "120A", "name": "", "sheet_id": "a.pdf#2", "bbox_norm": [0, 0, 1, 1], "reason": "no row"}], "note": "ok"}
    view = agent_tools._view_room_census(data, {"sheet_ids": ["a.pdf#2"]})
    assert view["census"]["columns"] == "room|name|sheet_id|status|FLOOR|BASE|WALLS|tag_box_norm"
    assert view["census"]["rows"][0] == "100|OFFICE|a.pdf#2|ok|CPT-1|RB-1 (Roppe 700)|PT-1|0.1,0.1,0.12,0.11"
    assert len(view["census"]["rows"]) >= 100 and view["has_more"] and view["next_tool"]["args"]["offset"] == view["next_offset"]
    assert view["unmatched"] == [{"room": "120A", "name": "", "sheet_id": "a.pdf#2", "reason": "no row"}]
    text = agent_tools.result_text(view, 16000)
    assert "summary_only" not in text
    rest = agent_tools._view_room_census(data, {"offset": view["next_offset"]})
    assert rest["census"]["rows"][0].startswith(f"{100 + view['next_offset']}|")


def test_the_plan_index_pages_compact_sheet_rows():
    sheets = [{"sheet_id": f"set.pdf#{i}", "file": "set.pdf", "page": i, "sheet_no": f"A-{i:03d}", "title": "FLOOR PLAN LEVEL",
               "scale": {"label": '1/8" = 1\'-0"'}, "has_text": True,
               "reading": {"engines": [{"engine": "vectorgrid", "status": "ok", "ms": 12, "detail": "x" * 200}]}}
              for i in range(1, 201)]
    sheets[4]["reading"]["engines"][0]["status"] = "failed"
    view = agent_tools._view_plan_index({"state": "ready", "sheets": sheets}, {})
    assert view["sheets_total"] == 200 and view["has_more"] and view["sheets"][0]["sheet_no"] == "A-001"
    assert "reading" not in view["sheets"][0] and view["sheets"][4]["reading_failures"][0]["status"] == "failed"
    assert "summary_only" not in agent_tools.result_text(view, 16000)
    assert view["next_tool"]["args"]["offset"] == len(view["sheets"]) >= 80
    assert view["sheets"][0]["scale"] == '1/8" = 1\'-0"'


def test_annotation_summaries_keep_every_condition_id():
    conds = [{"id": f"c{i}", "finish_tag": f"T-{i}", "work_package_id": "pkg", "flooring_type": "lvt",
              "buildup": [{"item": "x" * 300, "role": "finish"} for _ in range(8)]} for i in range(25)]
    data = {"schema": "s", "sheets": [{"sheet_id": f"s{i}.pdf", "units_per_px": 0.05, "scale_origin": {"confirmed": True, "history": ["x" * 400]}}
                                      for i in range(10)],
            "conditions": conds, "shapes": []}
    view = agent_tools._view_annotations(data, {"summary": True})
    text = agent_tools.result_text(view, agent_tools.BY_NAME["get_annotations"].get("result_limit") or 8000)
    assert all(f'"c{i}"' in text for i in range(25)) and all(f"s{i}.pdf" in text for i in range(10))
    assert '"buildup_rows": 8' in text and "work_package_id" in text
    one = agent_tools._view_annotations(data, {"summary": True, "condition": "c3"})
    assert one["conditions"][0]["buildup"]                          # the build-up rows, for propose_condition_edit


def test_big_compact_shapes_keep_ids_and_boxes():
    ring = [[0.1 + 0.0001 * i, 0.2] for i in range(2000)]
    data = {"conditions": [{"id": "c1"}], "sheets": [], "shapes": [
        {"id": f"s{i}", "sheet_id": "a.pdf", "condition_id": "c1", "verts_norm": ring, "origin": {"reviewed": False}} for i in range(20)]}
    view = agent_tools._view_annotations(data, {"compact_shapes": True, "limit": 20})
    assert all("verts_norm" not in s and s["vertex_count"] == 2000 and s["box_norm"] for s in view["shapes"])
    one = agent_tools._view_annotations(data, {"compact_shapes": True, "shape_ids": ["s3"]})
    assert len(one["shapes"][0]["verts_norm"]) == 2000


def test_a_candidate_table_is_kept_when_history_is_trimmed():
    from agent_runtime.source_history import retains_evidence
    table = {"candidate_mode": True, "analysis_id": "analysis_x", "candidates": {"columns": "c", "rows": ["cand_a|1"]}}
    assert retains_evidence(json.dumps(table))
    assert not retains_evidence(json.dumps({"candidate_mode": True, "analysis_id": "analysis_x", "candidates": {"rows": []}}))


def test_search_drawings_keeps_every_sheets_count():
    sheets = [{"sheet_id": f"s.pdf#{i}", "file": "s.pdf", "page": i, "sheet_no": f"A-{i}", "title": "PLAN", "count": 20, "shown": 20}
              for i in range(60)]
    hits = [{"sheet_id": f"s.pdf#{i}", "bbox_norm": [0, 0, 0.1, 0.1], "text": "CPT-2 carpet tile " * 3} for i in range(60) for _ in range(20)]
    view = agent_tools._view_plan_search({"q": "CPT-2", "hits": hits, "count": len(hits), "sheets": sheets}, {})
    assert len(view["sheets"]) == 60 and view["sheets"][59]["count"] == 20 and view["hits_total"] == 1200
    assert len({h["sheet_id"] for h in view["hits"]}) >= 40
    assert "summary_only" not in agent_tools.result_text(view, 12000)


def test_find_text_on_a_scan_searches_the_index_ocr_words(monkeypatch):
    import main
    import reading.tools
    monkeypatch.setattr(main, "_reading_context", lambda pid, sheet_id="": {"pages": []})
    monkeypatch.setattr(reading.tools, "indexed_sheet_text", lambda ctx, sheet, q="", max_lines=800: {"lines": [
        {"text": "ROOM 116", "bbox": [0.2, 0.3, 0.26, 0.32], "sources": ["ocr"], "words": [{"confidence": 0.81}]},
        {"text": "116 NATIVE", "bbox": [0, 0, 0.1, 0.1], "sources": ["text"], "words": []}]})
    out = main._ocr_text_hits("p1", "scan.pdf", "116", 200, {"sheet": "scan.pdf", "q": "116", "hits": [], "count": 0})
    assert out["count"] == 1 and out["text_source"] == "ocr" and out["hits"][0]["confidence"] == 0.81
    assert out["hits"][0]["center_norm"] == [0.23, 0.31] and "legible" in out["note"]
    monkeypatch.setattr(reading.tools, "indexed_sheet_text", lambda *a, **k: None)
    native = {"sheet": "scan.pdf", "q": "116", "hits": [], "count": 0}
    assert main._ocr_text_hits("p1", "scan.pdf", "116", 200, native) is native


def test_omitted_text_lines_come_with_crops_that_each_fit():
    from agent_runtime.result_projection import cited_lines_json
    lines = [{"text": f"NOTE {i}: " + "X" * 120, "bbox": [0.05, 0.01 * i, 0.6, 0.01 * i + 0.008]} for i in range(90)]
    out = json.loads(cited_lines_json({"sheet": "a.pdf#2", "lines": lines, "count": 90}, 6000))
    crops = out["next_crops"]
    assert 1 <= len(crops) <= 4 and out["model_lines_omitted"] > 0
    assert crops[0]["y0"] < crops[-1]["y0"] and all(c["y1"] - c["y0"] < 0.9 for c in crops)


def test_floor_model_text_agrees_everywhere():
    import floor_model_check
    import main
    status = agent_tools.BY_NAME["floor_model_status"]["description"]
    start = agent_tools.BY_NAME["floor_model_start"]["description"]
    assert "never in a loop" not in status and "back to back" in status and "25 s" in status
    assert "30 seconds to 3 minutes" not in start
    assert "Never restart it" in main._FLOOR_RUNNING_NEXT and "20 seconds" not in main._FLOOR_RUNNING_NEXT
    steps = floor_model_check.next_steps({"counts": {"room": 1, "merged": 1, "not_a_room": 0, "untagged": 0},
                                          "tags_without_a_room": ["104"]})
    assert "op intersection" in steps and "floor_model_click" in steps


