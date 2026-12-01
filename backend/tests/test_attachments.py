"""Project attachments: store our own proposal/bidsheet without feeding the parser.

Attachments (kind="attachment") must (1) accept any file type, (2) be served back,
and (3) be invisible to both the guide parser (_source_pdfs) and the takeoff canvas.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "proj1").mkdir()
    (tmp_path / "proj1" / "project.json").write_text(
        json.dumps({"id": "proj1", "name": "P", "source_files": [
            {"name": "plans.pdf", "sha256": "abc", "kind": "plan"},
        ]})
    )
    return TestClient(main.app)


def test_attach_any_filetype_and_tagged(client, tmp_path):
    r = client.post(
        "/api/projects/proj1/attachments?role=proposal",
        files=[
            ("files", ("Proposal.pdf", b"%PDF-1.4 prop", "application/pdf")),
            ("files", ("BidSheet.xlsx", b"PK\x03\x04xlsxbytes", "application/octet-stream")),
        ],
    )
    assert r.status_code == 200, r.text
    assert r.json()["added"] == 2
    sf = r.json()["source_files"]
    atts = [s for s in sf if s.get("kind") == "attachment"]
    assert {a["name"] for a in atts} == {"Proposal.pdf", "BidSheet.xlsx"}
    assert all(a["role"] == "proposal" for a in atts)
    assert (tmp_path / "proj1" / "source" / "BidSheet.xlsx").exists()


def test_attachment_served_back(client):
    client.post("/api/projects/proj1/attachments",
                files=[("files", ("Proposal.pdf", b"%PDF-1.4 prop", "application/pdf"))])
    r = client.get("/api/projects/proj1/attachments/Proposal.pdf")
    assert r.status_code == 200
    assert r.content == b"%PDF-1.4 prop"
    assert r.headers["content-type"].startswith("application/pdf")


def test_parser_skips_attachments(client, monkeypatch):
    from modules.estimator_guide import pipeline
    client.post("/api/projects/proj1/attachments",
                files=[("files", ("Proposal.pdf", b"%PDF-1.4 prop", "application/pdf"))])
    # write the plan file so it would be picked up; attachment must NOT be
    src = store.PROJECTS_DIR / "proj1" / "source"
    (src / "plans.pdf").write_bytes(b"%PDF-1.4 plans")
    picked = pipeline._source_pdfs("proj1")
    names = {p["name"] for p in picked}
    assert "plans.pdf" in names
    assert "Proposal.pdf" not in names  # attachment never reaches the parser


def test_canvas_skips_attachments(client):
    client.post("/api/projects/proj1/attachments",
                files=[("files", ("Proposal.pdf", b"%PDF-1.4 prop", "application/pdf"))])
    (store.PROJECTS_DIR / "proj1" / "source" / "plans.pdf").write_bytes(b"%PDF-1.4 plans")
    sheets = client.get("/api/projects/proj1/canvas/sheets").json()["sheets"]
    names = {s["name"] for s in sheets}
    assert "plans.pdf" in names
    assert "Proposal.pdf" not in names
