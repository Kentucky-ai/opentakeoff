"""Actual index-to-model handoff: covered text removed, unknown notes preserved."""
import base64
import hashlib
import json
from pathlib import Path

import plan_index
import store
from modules.estimator_guide import pipeline
from pdf_fixtures import Document
from pdfdoc import page_words
from reading import model_inputs
from reading.settings import ENGINE_VARIABLES, ReadingSettings


def test_off_keeps_historical_inputs(monkeypatch):
    monkeypatch.setattr(model_inputs,"SETTINGS",ReadingSettings.from_env({variable: "off" for variable in ENGINE_VARIABLES.values()}))
    docs=[{"name":"fictional.pdf","b64":"unchanged"}]
    assert model_inputs.prepare_model_inputs(docs,"p")[0] is docs


def _indexed_table_pages(tmp_path, monkeypatch, extras, table_rows=None):
    config = ReadingSettings.from_env({"OTP_READ_VECTORGRID": "on", "OTP_READ_VISIBLE": "on"})
    monkeypatch.setattr(model_inputs, "SETTINGS", config)
    for name, mode in {"OTP_READ_VECTORGRID": "on", "OTP_READ_VISIBLE": "on",
                       "OTP_READ_OCR": "off", "OTP_READ_INK": "off", "OTP_READ_DWG": "off"}.items():
        monkeypatch.setenv(name, mode)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    project = tmp_path / "p"
    source = project / "source"
    source.mkdir(parents=True)
    doc = Document()
    for extra in extras:
        page = doc.new_page()
        if extra == "note_only":
            page.insert_text((40, 330), "UNREAD NOTE RETAIN THIS REQUIREMENT", fontsize=10)
            continue
        for x in (40, 170, 300, 430, 560):
            page.draw_line((x, 100), (x, 240), width=.5)
        for y in (100, 135, 170, 205, 240):
            page.draw_line((40, y), (560, y), width=.5)
        for r, row in enumerate(table_rows or [["ROOM", "NAME", "FLOOR", "BASE"],
                                 ["101", "OFFICE", "CPT-1", "RB-1"],
                                 ["102", "LOBBY", "TILE-1", "RB-2"],
                                 ["103", "STORE", "VCT-1", "RB-1"]]):
            for c, value in enumerate(row):
                page.insert_text((46 + c * 130, 123 + r * 35), value, fontsize=10)
        if extra == "diagonal":
            page.draw_line((460, 210), (510, 225), width=.5)
        elif extra == "image":
            from PIL import Image
            import io
            image = io.BytesIO()
            Image.new("RGB", (10, 10), "black").save(image, format="PNG")
            page.insert_image((470, 210, 500, 230), stream=image.getvalue())
    path = source / "fictional.pdf"
    doc.save(path)
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    (project / "project.json").write_text(json.dumps({"id": "p", "name": "Fictional",
        "source_files": [{"name": path.name, "kind": "plan", "bytes": len(data), "sha256": sha}]}))
    plan_index.build("p")
    inputs = [{"name": path.name, "kind": "plan", "sha256": sha,
               "b64": base64.b64encode(data).decode(), "pages": len(extras)}]
    return inputs, path, data


def test_all_provider_request_adapters_accept_facts_without_pdf(monkeypatch):
    """Request-shape verification only; no live-model or spend result claimed."""
    from contextlib import contextmanager
    from types import SimpleNamespace
    import ai_log
    import claude
    import gemini
    import gpt

    @contextmanager
    def no_billing(**kwargs):
        yield {}

    monkeypatch.setattr(ai_log, "timed_call", no_billing)
    blocks = pipeline._doc_blocks([{"name": "fictional.pdf", "kind": "plan", "b64": "unused",
        "model_skip_document": True, "model_page_map": [],
        "deterministic_facts": [{"value": "CPT-1", "sheet": "fictional.pdf", "bbox": [.1, .1, .2, .2]}]}])
    captured = {}

    def claude_create(**kwargs):
        captured["claude"] = kwargs["messages"][0]["content"]
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", name="submit_extraction", input={"rooms": []})])

    def claude_stream(**kwargs):  # the 64k extraction streams (SDK refuses non-streaming that long)
        from contextlib import nullcontext
        msg = claude_create(**kwargs)
        return nullcontext(SimpleNamespace(get_final_message=lambda: msg))

    monkeypatch.setattr(claude, "get_client", lambda: SimpleNamespace(
        messages=SimpleNamespace(create=claude_create, stream=claude_stream)))
    assert pipeline._call_extraction_claude(blocks, "Extract", model="fixture") == {"rooms": []}

    def gemini_create(client, **kwargs):
        captured["gemini"] = kwargs["contents"]
        return SimpleNamespace(text='{"rooms": []}')

    monkeypatch.setattr(gemini, "get_client", lambda: object())
    monkeypatch.setattr(gemini, "generate_content", gemini_create)
    assert pipeline._call_extraction_gemini(blocks, "Extract", model="gemini-2.5-flash") == {"rooms": []}

    def openai_create(client, **kwargs):
        captured["openai"] = kwargs["input"][0]["content"]
        return SimpleNamespace(output_text='{"rooms": []}')

    monkeypatch.setattr(gpt, "get_client", lambda: object())
    monkeypatch.setattr(gpt, "create_response", openai_create)
    assert pipeline._call_extraction_openai(blocks, "Extract", model="fixture") == {"rooms": []}
    assert all(item["type"] == "text" for item in captured["claude"])
    assert all(isinstance(item, str) for item in captured["gemini"])
    assert all(item["type"] == "input_text" for item in captured["openai"])
    assert all("CPT-1" in json.dumps(payload) for payload in captured.values())


def test_unaccounted_punctuation_never_erases_a_text_object(tmp_path):
    from reading.launch import run_json
    doc = Document()
    doc.new_page().insert_text((60, 130), "CPT-1*", fontsize=12)
    source, copy = tmp_path / "original.pdf", tmp_path / "model.pdf"
    doc.save(source)
    original = source.read_bytes()
    result = run_json("model-regions", "backend.reading.sidecar.model_regions", input_value={
        "src": str(source), "dst": str(copy), "regions": {"1": [[0, 0, 1, 1]]},
        "cells": {"1": [[0, 0, 1, 1]]}, "texts": {"1": ["CPT-1"]}}, timeout_kind="cad")
    assert result["objects_removed"] == 0 and result["pages_omitted"] == []
    assert source.read_bytes() == original
    assert "CPT-1*" in " ".join(word[4] for word in page_words(copy))


def test_selected_chunk_filters_cells_without_discarding_legacy_omitted_page_facts(monkeypatch):
    from modules.estimator_guide import pdf_ops
    facts = [{'type': 'table', 'sheet': sheet, 'raw_cells': [{'row': 2, 'column': 3, 'text': value}],
              'source': 'native_vectorgrid'} for sheet, value in
             [('trades.pdf#2', 'AHU-1 480 V'), ('trades.pdf#9', 'P-1 20 GPM')]]
    source = {'name': 'trades.pdf', 'b64': 'original', 'model_page_map': [2, 9],
              'selected_sheets': ['trades.pdf#2', 'trades.pdf#9'], 'deterministic_facts': facts}
    monkeypatch.setattr(pdf_ops, 'run_op', lambda *a, **k: {'parts': [
        {'name': 'part1.pdf', 'b64': 'one', 'pages': 1}, {'name': 'part2.pdf', 'b64': 'two', 'pages': 1}]})
    chunks = pipeline._split_pdf(source, 100, 1)
    assert [c['deterministic_facts'] for c in chunks] == [[facts[0]], [facts[1]]]
    del source['selected_sheets']
    assert all(c['deterministic_facts'] == facts for c in pipeline._split_pdf(source, 100, 1))


