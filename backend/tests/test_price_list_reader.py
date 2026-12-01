"""The Library's price-list import on Kentucky AI's free hosted price-list reader (price_list_reader.py): a scan or a quote
photo is sent to POST {platform}/api/ka/v1/documents/price-list with the sign-in token, for any account (no Plan Indexer, the
Marketplace open or not); a long document is polled as a job; when the reader cannot answer the import reads the scan on
this computer with the open-source OCR and says so. A digital PDF never leaves the computer."""
import json
from pathlib import Path

import httpx
import pytest

import costbook
import costbook_imports
import kentucky_ai
import price_list_reader

FIX = Path(__file__).parent / "fixtures" / "cost_imports"
ANSWERS = Path(__file__).parent / "fixtures" / "price_list_answers"
SCAN = (FIX / "tile_quote_scanned.pdf").read_bytes()


def _answer():
    import hashlib
    return json.loads((ANSWERS / f"{hashlib.sha256(SCAN).hexdigest()}.json").read_text())


@pytest.fixture
def platform(monkeypatch):
    """A signed-in account with no paid feature at all, the Marketplace closed: the reader is free and open regardless."""
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "0")
    monkeypatch.setattr(kentucky_ai, "access_token", lambda: "app-token")
    sent = []
    replies = []

    def request(method, url, **kw):
        sent.append((method, url, kw))
        status, body = replies.pop(0)
        return httpx.Response(status, json=body, request=httpx.Request(method, url))
    monkeypatch.setattr(kentucky_ai.httpx, "request", request)
    return sent, replies


def test_a_scan_is_read_by_the_hosted_reader_with_the_sign_in_token(platform):
    sent, replies = platform
    replies.append((200, _answer()))
    preview = costbook.preview("items", SCAN, "quote.pdf")
    preview = costbook.preview("items", SCAN, "quote.pdf", mapping=preview["suggested_mapping"])
    method, url, kw = sent[0]
    assert method == "POST" and url.endswith("/api/ka/v1/documents/price-list") and len(sent) == 1   # read once, then cached
    assert kw["headers"]["Authorization"] == "Bearer app-token" and kw["files"][0][0] == "file" and kw["data"]["max_pages"] == "60"
    got = {c["after"]["code"]: c["after"] for c in preview["diff"]}
    assert got["RT-P-0636"]["name"] == "Porcelain wall tile 6x36" and got["RT-MEM-200"]["unit_cost"] == 1460.0
    assert not any("offline" in w.lower() for w in preview["warnings"])


def test_a_long_document_is_polled_until_it_is_read(platform, monkeypatch):
    sent, replies = platform
    monkeypatch.setattr(price_list_reader, "POLL_S", 0)
    job = "c" * 32
    replies += [(202, {"id": job, "state": "running", "status_url": f"/api/ka/v1/documents/price-list/{job}"}),
                (202, {"id": job, "state": "running"}), (200, {"id": job, "state": "done", "result": _answer()})]
    read = price_list_reader.read(SCAN, ".pdf", 60)
    assert [m for m, _, _ in sent] == ["POST", "GET", "GET"] and sent[1][1].endswith(f"/v1/documents/price-list/{job}")
    assert read["lines"] == _answer()["lines"] and read["reader"] == "kentucky_ai"


@pytest.mark.parametrize("status, body", [(429, {"error": {"code": "rate_limited", "message": "Today's free price-list reading is used up."}}),
                                          (503, {"error": {"code": "unavailable", "message": "down"}})])
def test_when_the_reader_cannot_answer_the_scan_is_read_offline_and_says_so(platform, status, body, monkeypatch):
    sent, replies = platform
    replies.append((status, body))
    offline = []
    real = costbook_imports._price_document
    monkeypatch.setattr(costbook_imports, "_price_document",
                        lambda data, suffix, mode: offline.append(mode) or ({"pages": 1, "text_pages": 0, "ocr_pages": 1, "tables": [],
                                                                             "lines": _answer()["lines"]} if mode == "os-ocr" else real(data, suffix, mode)))
    read = costbook_imports.document_read(SCAN, ".pdf")
    assert offline == ["text", "os-ocr"] and read["offline"] is True
    table = costbook_imports._document(SCAN, ".pdf", None, 1000)
    assert table.warnings[0] == costbook_imports.OFFLINE_NOTE


def test_signed_out_never_calls_the_platform(monkeypatch):
    monkeypatch.setattr(kentucky_ai, "access_token", lambda: "")
    monkeypatch.setattr(kentucky_ai.httpx, "request", lambda *a, **k: pytest.fail("called the platform signed out"))
    with pytest.raises(price_list_reader.Unreachable, match="not signed in"):
        price_list_reader.read(SCAN, ".pdf", 60)


def test_a_digital_pdf_never_leaves_the_computer(monkeypatch):
    monkeypatch.setattr(price_list_reader, "read", lambda *a, **k: pytest.fail("sent a digital PDF to the hosted reader"))
    read = costbook_imports.document_read((FIX / "pricelist_typed.pdf").read_bytes(), ".pdf")
    assert read["text_pages"] == 1 and not read.get("needs_ocr") and read["lines"]


def test_the_free_reading_path_holds_none_of_the_indexers_reading_code():
    """price_documents.py (the text layer), os_ocr.py (the open-source OCR) and price_list_reader.py (the API) import no
    reading engine."""
    root = Path(__file__).resolve().parents[1]
    for name in ("price_documents.py", "os_ocr.py", "price_list_reader.py"):
        text = (root / name).read_text()
        for banned in ("vectorgrid", "ocr_text", "document_tables", "rastergrid", "rapidocr", "ocr_runtime", "celltext"):
            assert f"import {banned}" not in text and f".{banned} import" not in text and f"sidecar.{banned}" not in text, (name, banned)
    # the engines themselves stay out of the repository: scripts/check_paid_code.py (tests/test_paid_code_removed.py)
