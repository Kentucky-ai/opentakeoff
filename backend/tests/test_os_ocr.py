"""The open-source app's on-device text reader (OCR), free in Premium (owner: everything the open-source app does is free).

The read runs in the browser (frontend/src/lib/os/ocr, verbatim from OpenTakeoff: ppu-paddle-ocr on onnxruntime-web,
PaddlePaddle's PP-OCRv5 mobile models). The server's part: serve the same pinned model files the open-source deployment
stages (os_models), and keep a finished read so the free plan reading (os_reading: search, find_text, read_sheet_text)
finds the words on a scan. Never the Plan Indexer's OCR. Fictional sheets only."""
import hashlib
import io

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import kentucky_ai
import main
import os_models
import os_reading
import plan_reading
import store


def _account(monkeypatch):
    monkeypatch.setattr(kentucky_ai, "me", lambda force=False: {
        "signed_in": False, "account": None, "features": {n: False for n in kentucky_ai.FEATURES}, "teams": None, "error": None})
    plan_reading.forget()


def _scan(path):
    """A fictional scanned sheet: one page that is only a picture (no text layer)."""
    from PIL import Image, ImageDraw
    img = Image.new("L", (1224, 792), 255)
    d = ImageDraw.Draw(img)
    d.rectangle((100, 100, 1100, 700), outline=0, width=3)
    b = io.BytesIO()
    img.save(b, format="PNG")
    doc = fitz.open()
    p = doc.new_page(width=1224, height=792)
    p.insert_image((0, 0, 1224, 792), stream=b.getvalue())
    doc.save(path)
    return path


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "0")
    c = TestClient(main.app)
    c.pid = store.create_project("Scans", "", "", "")["id"]
    with open(_scan(tmp_path / "scan-src.pdf"), "rb") as fh:
        assert c.post(f"/api/projects/{c.pid}/upload", files={"files": ("scan.pdf", fh, "application/pdf")}).status_code == 200
    return c


WORDS = [  # what the reader answers: image px at render scale 2, y the bottom of the word
    {"str": "CORRIDOR", "x": 400.0, "y": 300.0, "w": 160.0, "h": 24.0, "confidence": 0.97},
    {"str": "114", "x": 420.0, "y": 340.0, "w": 60.0, "h": 24.0},
    {"str": "STORAGE", "x": 900.0, "y": 300.0, "w": 140.0, "h": 24.0},
]


@pytest.mark.plan_reading_locked
def test_a_scan_read_on_device_joins_the_free_search_find_text_and_sheet_text(client, monkeypatch):
    _account(monkeypatch)
    r = client.get(f"/api/projects/{client.pid}/canvas/ocr-text", params={"sheet": "scan.pdf"})
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["text_runs"] == 0 and st["read"] is None and st["index"]["lineCount"] == 0      # a scan: Read page text
    s = client.get(f"/api/projects/{client.pid}/canvas/plan-search", params={"q": "corridor"}).json()
    assert s["hits"] == [] and "scan.pdf" in s["no_text_pages"]
    r = client.put(f"/api/projects/{client.pid}/canvas/ocr-text", params={"sheet": "scan.pdf"},
                   json={"rs": 2, "what": "page", "rev": "ppocrv5-mobile-en-1+ort-test", "lines": WORDS})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["read"]["words"] == 3 and out["read"]["what"] == "page" and out["index"]["source"] == "ocr"
    s = client.get(f"/api/projects/{client.pid}/canvas/plan-search", params={"q": "corridor"}).json()
    assert [(h["sheet_id"], h["text"], h["source"]) for h in s["hits"]] == [("scan.pdf", "CORRIDOR", "ocr")], s
    assert "scan.pdf" not in s["no_text_pages"]
    box = s["hits"][0]["bbox_norm"]                       # 2 px per pt: x 400..560 px → 200..280 pt of 1224
    assert box == [round(200 / 1224, 6), round(138 / 792, 6), round(280 / 1224, 6), round(150 / 792, 6)]
    lines = os_reading.sheet_lines(client.pid, "scan.pdf")
    assert lines["text_source"] == "ocr" and lines["no_text_layer"] is True
    assert [ln["text"] for ln in lines["lines"]] == ["CORRIDOR", "STORAGE", "114"] and all(ln["source"] == "ocr" for ln in lines["lines"])
    assert os_reading.find_text(client.pid, "scan.pdf", "storage")["count"] == 1
    # a second read replaces the first; bad input is refused, never half-kept
    r = client.put(f"/api/projects/{client.pid}/canvas/ocr-text", params={"sheet": "scan.pdf"}, json={"rs": 2, "lines": WORDS[:1]})
    assert r.json()["read"]["words"] == 1
    assert client.put(f"/api/projects/{client.pid}/canvas/ocr-text", params={"sheet": "scan.pdf"},
                      json={"rs": 2, "lines": [{"str": "X"}]}).status_code == 400
    assert client.put(f"/api/projects/{client.pid}/canvas/ocr-text", params={"sheet": "nope.pdf"},
                      json={"rs": 2, "lines": []}).status_code == 404


def test_the_manifest_is_what_the_open_source_stage_script_writes(tmp_path, monkeypatch):
    monkeypatch.delenv("OTP_OCR", raising=False)
    monkeypatch.delenv("VITE_OCR", raising=False)
    with pytest.raises(os_models.NotAvailable):
        os_models.manifest(tmp_path)                                         # no build: no runtime, "not installed"
    (tmp_path / "assets").mkdir()
    wasm = b"\0asm fictional runtime"
    (tmp_path / "assets" / "ort-wasm-simd-threaded.asyncify-AbC123.wasm").write_bytes(wasm)
    m = os_models.manifest(tmp_path)
    assert m["rev"].startswith("ppocrv5-mobile-en-1+ort-")
    by = {f["name"]: f for f in m["files"]}
    assert set(by) == {"det", "rec", "dict", "ort-wasm"} and "url" not in by["ort-wasm"]
    assert by["ort-wasm"] == {"name": "ort-wasm", "bytes": len(wasm), "sha256": hashlib.sha256(wasm).hexdigest()}
    assert [by[n]["url"] for n in ("det", "rec", "dict")] == ["/models/ocr/det.onnx", "/models/ocr/rec.onnx", "/models/ocr/dict.txt"]
    assert by["dict"]["bytes"] == len(os_models.dict_bytes())
    monkeypatch.setenv("VITE_OCR", "off")
    with pytest.raises(os_models.NotAvailable):
        os_models.manifest(tmp_path)


def test_the_character_list_is_the_rec_models_own():
    data = os_models.dict_bytes().decode()
    assert data.startswith("\n0\n1\n2") and data.endswith("\n") and "\nZ\n" in data   # a blank, then one character a line


def test_a_model_is_fetched_once_from_its_pinned_commit_and_a_wrong_file_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("OTP_OCR_MODEL_DIR", str(tmp_path / "models"))
    good = b"fictional detection model"
    pin = {**os_models.MODEL_FILES[0], "bytes": len(good), "sha256": hashlib.sha256(good).hexdigest()}
    monkeypatch.setattr(os_models, "MODEL_FILES", [pin])
    served = {"body": b"y" * len(good)}
    asked = []

    class Resp:
        status_code = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def iter_bytes(self, n): yield served["body"]
    import httpx
    monkeypatch.setattr(httpx, "stream", lambda method, url, **k: asked.append(url) or Resp())
    with pytest.raises(os_models.NotAvailable, match="sha256"):
        os_models.model_file("det.onnx")
    assert not list((tmp_path / "models").glob("*.onnx"))                     # never kept
    served["body"] = good
    p = os_models.model_file("det.onnx")
    assert p.read_bytes() == good and os_models.model_file("det.onnx") == p
    assert len(asked) == 2 and asked[0].startswith("https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_det_onnx/resolve/")


def test_the_model_routes_answer_signed_in_and_never_the_plan_indexer(tmp_path, monkeypatch):
    c = TestClient(main.app)
    monkeypatch.setattr(main, "STATIC_DIR", tmp_path)
    r = c.get("/models/ocr/dict.txt")
    assert r.status_code == 200 and r.content == os_models.dict_bytes()
    assert c.get("/models/ocr/nope.onnx").status_code == 404


@pytest.mark.plan_reading_locked
def test_sheet_words_are_free_without_the_plan_indexer_and_carry_an_on_device_read(client, monkeypatch):
    """The canvas reads a sheet's placed words (room labels, snapping to text, Import from schedule's box): without the
    Plan Indexer they are the page's own text runs (os_reading), never 402 — and a scan's on-device read joins them."""
    _account(monkeypatch)
    r = client.get(f"/api/projects/{client.pid}/canvas/sheet-words", params={"sheet": "scan.pdf"})
    assert r.status_code == 200, r.text
    assert r.json()["words"] == [] and r.json()["source"] == os_reading.SOURCE
    client.put(f"/api/projects/{client.pid}/canvas/ocr-text", params={"sheet": "scan.pdf"}, json={"rs": 2, "lines": WORDS})
    words = client.get(f"/api/projects/{client.pid}/canvas/sheet-words", params={"sheet": "scan.pdf"}).json()["words"]
    assert [w["str"] for w in words] == ["CORRIDOR", "114", "STORAGE"] and all(0 <= w["x0"] < w["x1"] <= 1 for w in words)
