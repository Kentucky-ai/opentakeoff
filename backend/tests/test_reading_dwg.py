"""Actual ACadSharp DWG upload, source retention, and bounded malformed-input failure."""
import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
import store
from reading import cad, settings
from reading.launch import run_json
from reading.settings import ReadingSettings


@pytest.fixture
def configured(tmp_path, monkeypatch):
    binary = Path(settings.SETTINGS.dwg2dxf)
    if not binary.is_file():
        pytest.skip("actual ACadSharp executable is required (container self-test also runs this)")
    config = ReadingSettings.from_env({"OTP_DWG2DXF":str(binary), "OTP_READ_DWG":"on"})
    monkeypatch.setattr(settings, "SETTINGS", config)
    monkeypatch.setattr(main, "_CAD_TIMEOUT_S", 30)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    import json
    project = tmp_path / "p"; project.mkdir()
    (project / "project.json").write_text(json.dumps({"id":"p", "name":"Fictional CAD", "source_files":[]}))
    path = tmp_path / "fixture.dwg"
    assert run_json("dwg-fixture", "", ("--fixture",str(path)), executable=str(binary), timeout_kind="cad")["ok"]
    return TestClient(main.app), path.read_bytes(), project, config


def test_actual_dwg_upload_preserves_original_and_deduplicates(configured):
    client, data, project, config = configured
    result = client.post("/api/projects/p/upload", files=[("files",("A101.dwg",data,"application/acad"))])
    assert result.status_code == 200, result.text
    entry = result.json()["source_files"][0]
    assert entry["converted_from"] == "dwg" and entry["cad"]["text_lines"] >= 1
    original = project / "source" / entry["original"]["path"]
    assert original.read_bytes() == data and entry["orig_sha256"] == hashlib.sha256(data).hexdigest()
    from pdfdoc import page_words
    assert "ROOM 101" in " ".join(str(w[4]) for w in page_words(project / "source" / entry["name"]))
    again = client.post("/api/projects/p/upload",files=[("files",("renamed.dwg",data,"application/acad"))])
    assert again.json()["added"] == 0


def test_actual_malformed_dwg_has_clean_failure(configured):
    client, data, project, config = configured
    result = client.post("/api/projects/p/upload",files=[("files",("bad.dwg",b"AC1032 invalid","application/acad"))])
    assert result.status_code == 200 and result.json()["added"] == 0
    assert "DWG conversion failed" in result.json()["skipped"][0]["reason"]
    assert not list((project/"source").glob("*.pdf"))


def test_dwg_with_the_reader_off_is_skipped_with_the_original_message(tmp_path, monkeypatch):
    """OTP_READ_DWG=off must answer exactly as before DWG support: skipped, with the export-as-DXF instruction."""
    import json
    monkeypatch.setattr(settings, "SETTINGS", ReadingSettings.from_env({"OTP_READ_DWG": "off"}))
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    project = tmp_path / "p"; project.mkdir()
    (project / "project.json").write_text(json.dumps({"id": "p", "name": "Fictional CAD", "source_files": []}))
    result = TestClient(main.app).post("/api/projects/p/upload", files=[("files", ("A101.dwg", b"AC1032 bytes", "application/acad"))])
    assert result.status_code == 200 and result.json()["added"] == 0
    assert result.json()["skipped"] == [{"name": "A101.dwg", "reason": "a DWG can't be read here — export it from AutoCAD as DXF (SAVEAS → DXF) or PDF and upload that"}]
    assert not list((project / "source").glob("*"))


def test_binary_hvac_insert_attributes(configured):
    """Synthetic AC1027, eight INSERTs with one visible and three invisible attributes each."""
    client, _, project, _ = configured
    data = (Path(__file__).parent / "fixtures" / "hvac_synthetic.dwg").read_bytes()
    result = client.post("/api/projects/p/upload", files={"files": ("m.dwg", data, "application/acad")})
    assert result.status_code == 200 and result.json()["added"] == 1
    entry = result.json()["source_files"][0]
    import hvac_cad
    blocks = hvac_cad._page(project, "m.pdf", {"page": 0, "source_hash": entry["sha256"]})["blocks"]
    assert len(blocks) == len({block["handle"] for block in blocks}) == 8
    assert sum(len(b["attributes"]) for b in blocks) == 32
    assert sum(a["hidden"] for b in blocks for a in b["attributes"]) == 24
    assert "NOT_FOR_MODEL" not in result.text
    assert b"NOT_FOR_MODEL" not in (project / "source" / "m.pdf").read_bytes()
