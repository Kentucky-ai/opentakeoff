"""With the local readers gone, the Assistant's search reads only what the Plan Indexer served: a schedule row and a
general note from the record, a spec clause from the served generation, sheet text the search index or page text
carried, and OCR words of a scanned sheet. Each passage cites its sheet and page. Fictional set and book."""
import hashlib
import json

import pytest

import pdfdoc
import plan_index
import plan_indexer_client as pic
import store
from agent_v2 import retrieval
from reading import launch
from test_drawing_spec_crossrefs import spec_generation

PLAN = b"%PDF-1.4 fictional indexed plan set"
BOOK = b"%PDF-1.4 fictional indexed specification book"
PLAN_SHA, BOOK_SHA = hashlib.sha256(PLAN).hexdigest(), hashlib.sha256(BOOK).hexdigest()


def _result():
    generation = spec_generation(BOOK_SHA, len(BOOK), [
        "SECTION 08 71 00 - DOOR HARDWARE", "A. Provide electrified mortise locksets by Fabrikam Hardware.",
        "SECTION 09 91 23 - INTERIOR PAINTING", "A. Provide low odor acrylic enamel."]).model_dump(mode="json")
    sheet = lambda sid, no, title: (f"sheet:{sid}", {"kind": "sheet", "facts": {"number": no, "title": title}})
    entities = dict([sheet("set.pdf", "A-001", "GENERAL NOTES"), sheet("set.pdf#2", "A-601", "DOOR SCHEDULE"),
                     sheet("set.pdf#3", "A-101", "FIRST FLOOR PLAN"), sheet("set.pdf#4", "A-102", "SCANNED PLAN")])
    entities["row:101A"] = {"kind": "row", "sheet_ids": ["set.pdf#2"], "sources": [{"bbox_norm": [.1, .2, .9, .22]}],
                            "facts": {"table_title": "DOOR SCHEDULE", "schedule": "doors", "key": "101A",
                                      "cells": {"MARK": "101A", "HARDWARE": "HW-7", "FRAME": "HOLLOW METAL"}}}
    entities["note:1"] = {"kind": "note", "sheet_ids": ["set.pdf"], "sources": [{"bbox_norm": [.1, .3, .5, .32]}],
                          "facts": {"heading": "GENERAL NOTES", "key": "1",
                                    "text": "ALL GYPSUM BOARD AT CORRIDORS SHALL BE TYPE X ABUSE RESISTANT."}}
    return {"schema": "kentucky.indexer.result.v1", "schema_version": "1.1",
            "drawings": {"pages": {PLAN_SHA: {"name": "set.pdf", "sha256": PLAN_SHA, "pages": [
                             {"page": n, "w": 1224, "h": 792, "has_text": n != 4, "sheet_no": no, "items": [], "lines": []}
                             for n, no in ((1, "A-001"), (2, "A-601"), (3, "A-101"), (4, "A-102"))]}},
                         "page_text": {PLAN_SHA: ["", "", "FIRE EXTINGUISHER CABINET RECESSED SEMI-RECESSED", ""]},
                         "page_blocks": {PLAN_SHA: [[[10, 10, 200, 30, "GENERAL NOTES", 0, 0]]]},
                         "plans_info": {"key": "0" * 24, "data": {"found": {"project_name": "Fictional Clinic"}, "directory": {}}}},
            "record": {"schema": "opentakeoff.project_record.v1", "state": "ready", "built_at": "2026-11-20T00:00:00Z",
                       "entities": entities, "links": {}},
            "specifications": {"active": {BOOK_SHA: {"generation_id": generation["id"]}},
                               "generations": {BOOK_SHA: {generation["id"]: generation}}},
            "search_index": {"engine": "sqlite-fts5", "units": [
                                 {"kind": "sheet text", "head": "", "text": "SEALED CONCRETE AT MECHANICAL ROOMS",
                                  "sheet_id": "set.pdf#3", "page": 3, "sheet": "A-101"}],
                             "ocr": {"set.pdf_4.json": {"sheet_id": "set.pdf#4", "w": 1000, "h": 1000, "words": [
                                 {"text": "KNOX", "bbox": [100, 100, 140, 110]}, {"text": "BOX", "bbox": [144, 100, 170, 110]},
                                 {"text": "AT", "bbox": [174, 100, 186, 110]}, {"text": "ENTRY", "bbox": [190, 100, 230, 110]}]}}}}


@pytest.fixture
def indexed(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("OTP_COLLAB_STORE", "files")
    monkeypatch.setenv("OTP_MULTI_REPLICA", "0")
    pid = store.create_project("Indexed", "", "", "")["id"]
    d = tmp_path / pid
    (d / "source").mkdir(exist_ok=True)
    (d / "source" / "set.pdf").write_bytes(PLAN)
    (d / "source" / "book.pdf").write_bytes(BOOK)
    proj = json.loads((d / "project.json").read_text())
    proj["source_files"] = [{"name": "set.pdf", "sha256": PLAN_SHA, "bytes": len(PLAN), "kind": "plan"},
                            {"name": "book.pdf", "sha256": BOOK_SHA, "bytes": len(BOOK), "kind": "spec"}]
    (d / "project.json").write_text(json.dumps(proj))

    def no_local_reader(*a, **k):
        raise AssertionError("a local reader ran")
    for name in ("open_pdf", "open", "text", "words", "search", "page_words", "raw_text_pages"):
        monkeypatch.setattr(pdfdoc, name, no_local_reader)
    monkeypatch.setattr(launch, "run_json", no_local_reader)
    import plan_indexer_client
    monkeypatch.setattr(plan_indexer_client, "STANDIN", no_local_reader)   # no index job either: only the stored answer
    wrote = pic.store_result(pid, d, _result())
    retrieval._cache.clear()
    return pid, d, wrote


def _find(pid, d, question):
    from agent_v2.record import subject_terms
    ts = retrieval.search(pid, subject_terms(question, project_id=pid), project_dir=d)
    return ts, "\n".join(retrieval.passage_lines(ts))


def test_every_served_text_part_is_stored(indexed):
    _pid, d, wrote = indexed
    assert {"pages", "record", "specifications", "page_text", "page_blocks", "plans_info", "search_units",
            "ocr"} <= set(wrote)
    import sheet_image
    import title_block
    blocks = sheet_image._blocks_file(d / "source" / "set.pdf")
    assert json.loads(blocks.read_text())[0][0][4] == "GENERAL NOTES"
    saved = json.loads((d / "index" / "plans_info.json").read_text())
    assert saved["key"] == title_block.plans_key(d) and saved["data"]["found"]["project_name"] == "Fictional Clinic"
    assert json.loads(retrieval.ocr_path(d, "set.pdf#4").read_text())["sheet_id"] == "set.pdf#4"
    from modules.estimator_guide import doc_locate
    texts = json.loads(doc_locate._texts_cache(d / "source" / "set.pdf").read_text())
    assert texts[2].startswith("FIRE EXTINGUISHER")


@pytest.mark.parametrize("question, printed, cited", [
    ("what hardware is on door 101A", "HW-7", "A-601"),                       # a schedule row
    ("who makes the electrified mortise locksets", "Fabrikam Hardware", "08 71 00"),   # a spec clause
    ("what type of gypsum board at corridors", "TYPE X ABUSE RESISTANT", "A-001"),     # a general note
    ("where is sealed concrete", "SEALED CONCRETE", "A-101"),                 # a search-index unit
    ("fire extinguisher cabinet", "FIRE EXTINGUISHER CABINET", "A-101"),      # served page text
    ("knox box", "KNOX BOX AT ENTRY", "A-102"),                               # OCR words of a scanned sheet
])
def test_the_assistant_finds_and_cites_it_without_local_readers(indexed, question, printed, cited):
    pid, d, _ = indexed
    ts, lines = _find(pid, d, question)
    hit = next((p for p in ts["passages"] if printed.lower() in p["text"].lower()), None)
    assert hit, (question, [p["text"] for p in ts["passages"]], ts["searched"], ts["not_searched"])
    assert cited in lines, lines
