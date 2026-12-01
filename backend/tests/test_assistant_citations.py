import copy

import pytest

from assistant_citations import source_link
import agent_tools
import assistant_history


def row_result():
    return {"coverage": {"complete": False}, "matches": [{"sheet": "plans.pdf#2", "row": {
        "key": "RA-1", "cells": {
            "MARK": {"text": "RA-1", "bbox": [.1, .2, .2, .25]},
            "QTY": {"text": "2", "sheet": "plans.pdf#3", "bbox": [.5, .3, .6, .35]},
        }}}]}


def test_read_result_citations_keep_exact_cells_and_source_sheets():
    data = row_result()
    original = copy.deepcopy(data)
    link = agent_tools.ui_link("query_table", {}, {"json": data}, "fictional-project")
    assert link["kind"] == "citations"
    assert link["partial"] is True
    assert [(c["sheet_id"], c["column"], c["bbox_norm"]) for c in link["citations"]] == [
        ("plans.pdf#2", "MARK", [.1, .2, .2, .25]), ("plans.pdf#3", "QTY", [.5, .3, .6, .35])]
    assert all(c["project_id"] == "fictional-project" for c in link["citations"])
    assert data == original  # partial coverage still has positive source cells


@pytest.mark.parametrize("box", [[100, 200, 300, 400], [0, 0, 0, 1], [-.1, 0, 1, 1], [0, 0, float("nan"), 1], [False, 0, 1, 1]])
def test_invalid_geometry_never_becomes_clickable(box):
    data = row_result()
    data["matches"][0]["row"]["cells"] = {"QTY": {"text": "2", "bbox": box}}
    assert source_link("query_table", {}, data, "p") is None


def test_search_text_and_schedule_sources_are_clickable():
    box = [.1, .2, .3, .4]
    for tool, args, data in [
        ("find_text", {"sheet_id": "plans.pdf"}, {"q": "Room 101", "hits": [{"bbox_norm": box}]}),
        ("read_sheet_text", {}, {"sheet": "plans.pdf", "lines": [{"text": "Room 101", "bbox": box}]}),
        ("search_drawings", {}, {"hits": [{"sheet_id": "plans.pdf", "text": "Room 101", "bbox_norm": box}]}),
        ("find_schedule", {}, {"schedules": [{"sheet": "plans.pdf", "title": "Room schedule", "bbox": box}]}),
        ("get_sheet_graph", {"part": "tables"}, {"items": [{"sheet": "plans.pdf", "region": box, "title": {"text": "Room schedule"}}]}),
    ]:
        cite = source_link(tool, args, data, "p")["citations"][0]
        assert cite["sheet_id"] == "plans.pdf" and cite["bbox_norm"] == box
        assert cite["ref"]


def test_errors_and_unrelated_results_do_not_fabricate_evidence():
    assert source_link("query_table", {}, {**row_result(), "error": "unavailable"}, "p") is None
    assert source_link("query_table", {}, row_result(), "") is None
    assert source_link("list_projects", {}, row_result(), "p") is None
    assert source_link("query_table", {}, {"matches": []}, "p") is None


def test_narrowed_columns_and_legacy_schedule_retains_all_source_cells():
    data = row_result()
    row = data["matches"][0]["row"]
    row["all_cells"] = row["cells"]
    row["cells"] = {"QTY": row["cells"]["QTY"]}
    assert len(source_link("query_table", {}, data, "p")["citations"]) == 2
    assert len(source_link("read_room_finish_schedule", {}, data, "p")["citations"]) == 2
    legacy = {"tables": [{"rooms": [{"number": "101", "cells_norm": {"floor": [.1, .2, .3, .4]}, "as_written": {"floor": "CPT-1"}}]}]}
    cite = source_link("read_room_finish_schedule", {"sheet_id": "plans.pdf"}, legacy, "p")["citations"][0]
    assert cite["sheet_id"] == "plans.pdf" and cite["row_key"] == "101" and cite["text"] == "CPT-1"


def test_citations_survive_conversation_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(assistant_history.config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(assistant_history.store, "PROJECTS_DIR", tmp_path / "projects")
    data=row_result()
    data['matches'][0]['source_identity']={'source_sha256':'a'*64,'filename':'plans.pdf'}
    data['matches'][0]['row']['evidence_id']='row_'+'b'*64
    link = source_link("query_table", {}, data, "p")
    assert link['citations'][0]['source_sha256']=='a'*64
    assert link['citations'][0]['row_evidence_id']=='row_'+'b'*64
    # Exercise the same persisted step link the streaming turn produces.
    conversation = assistant_history.create("p", "Fictional seat")
    assistant_history.append_turn("p", "Fictional seat", conversation["id"], {"ask": "Read RA-1", "reply": "RA-1: 2", "steps": [{"tool": "query_table", "state": "ok", "link": link}]})
    stored = assistant_history.get("p", "Fictional seat", conversation["id"])
    assert stored["turns"][0]["steps"][0]["link"] == link


def test_table_and_related_row_citations_keep_source_version_and_row_id():
    data=row_result();match=data['matches'][0]
    match['source_identity']={'source_sha256':'a'*64,'filename':'plans.pdf','page_ordinal':2}
    match['row']['evidence_id']='row_'+'b'*64
    for tool,payload in [('query_table',data),('read_sheet_text',{'lines':[],'indexed_rows':data['matches']})]:
        cites=source_link(tool,{},payload,'p')['citations']
        assert all(c['source_sha256']=='a'*64 for c in cites)
        assert all(c['row_evidence_id']=='row_'+'b'*64 for c in cites)


def test_other_original_file_does_not_inherit_table_source_hash():
    data=row_result();match=data['matches'][0]
    match['source_identity']={'source_sha256':'a'*64,'filename':'plans.pdf'}
    match['row']['cells']['QTY']['sheet']='other.pdf#3'
    cites=source_link('query_table',{},data,'p')['citations']
    assert cites[0]['source_sha256']=='a'*64
    assert 'source_sha256' not in cites[1]
