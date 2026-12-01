"""A PDF that does not open is refused with the reason, never stored as a plan with no pages (sweep-04; one check with
sweep-12's, main._pdf_problem: an upload of only such files is a 422 that names each, beside a good file it is skipped).

Before: a damaged file, a text file named .pdf, an empty file and a password-protected PDF were all "added" with no
page count, and showed up as blank sheets the readers could not report on."""
import json

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import main
import store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "proj1").mkdir()
    (tmp_path / "proj1" / "project.json").write_text(json.dumps({"id": "proj1", "name": "P", "source_files": []}))
    return TestClient(main.app)


def _good() -> bytes:
    d = fitz.open()
    d.new_page(width=612, height=792).insert_text((72, 72), "A101")
    return d.tobytes()


def _encrypted(user_pw: str, owner_pw: str) -> bytes:
    import io
    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(_good())))
    writer.encrypt(user_password=user_pw, owner_password=owner_pw)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _locked() -> bytes:
    return _encrypted("pw", "pw")


def _owner_only() -> bytes:
    return _encrypted("", "own")


def _post(client, name, data):
    r = client.post("/api/projects/proj1/upload", files={"files": (name, data, "application/pdf")})
    assert r.status_code == 200, r.text
    return r.json()


def _refused(client, name, data) -> str:
    """An upload of only this file: a 422 naming it, nothing stored. Returns the reason."""
    r = client.post("/api/projects/proj1/upload", files={"files": (name, data, "application/pdf")})
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail.startswith(f"{name}: "), detail
    assert store.get_project("proj1")["source_files"] == []
    assert not (store.PROJECTS_DIR / "proj1" / "source" / name).exists()
    return detail


@pytest.mark.parametrize("name,data,words", [
    ("garbage.pdf", b"%PDF-1.7\n1 0 obj<<>>\nnot really" + bytes(range(256)), "damaged"),
    ("notes.pdf", b"hello, this is text", "damaged"),
    ("empty.pdf", b"", "damaged"),
])
def test_damaged_pdf_is_refused_with_a_reason(client, name, data, words):
    assert words in _refused(client, name, data)


def test_password_protected_pdf_is_refused_and_says_so(client):
    assert "password" in _refused(client, "locked.pdf", _locked())


def test_owner_password_only_pdf_still_opens(client):
    body = _post(client, "owner.pdf", _owner_only())
    assert body["added"] == 1 and body["source_files"][0]["pages"] == 1 and "skipped" not in body


def test_bad_file_does_not_stop_the_good_one_beside_it(client):
    r = client.post("/api/projects/proj1/upload", files=[("files", ("bad.pdf", b"nope", "application/pdf")),
                                                         ("files", ("A101.pdf", _good(), "application/pdf"))])
    body = r.json()
    assert body["added"] == 1 and [s["name"] for s in body["source_files"]] == ["A101.pdf"]
    assert [s["name"] for s in body["skipped"]] == ["bad.pdf"]


def test_same_file_again_says_it_is_already_there(client):
    pdf = _good()
    assert _post(client, "A101.pdf", pdf)["added"] == 1
    again = _post(client, "A101.pdf", pdf)
    assert again["added"] == 0
    assert [s["name"] for s in again["skipped"]] == ["A101.pdf"]
    assert "already in this project" in again["skipped"][0]["reason"]
    renamed = _post(client, "A101 copy.pdf", pdf)           # the same bytes under another name are the same sheet
    assert renamed["added"] == 0 and "already in this project" in renamed["skipped"][0]["reason"]
    assert len(store.get_project("proj1")["source_files"]) == 1


def _zip(entries):
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in entries:
            z.writestr(name, data)
    return buf.getvalue()


def test_a_zip_with_no_plan_files_says_so(client):
    body = _post(client, "set.zip", _zip([("notes.docx", b"x"), ("bid.xlsx", b"y")]))
    assert body["added"] == 0
    assert body["skipped"] == [{"name": "set.zip", "reason": "the zip holds no plan files (PDF, DXF, PNG or JPG)"}]


def test_a_zip_names_the_files_it_left_out(client):
    body = _post(client, "set.zip", _zip([("Set/A101.pdf", _good()), ("Set/notes.docx", b"x"), ("__MACOSX/._A101.pdf", b"j"),
                                          ("Set/bid.xlsx", b"y")]))
    assert body["added"] == 1 and [s["name"] for s in body["source_files"]] == ["A101.pdf"]
    assert body["skipped"] == [{"name": "set.zip: 2 other files", "reason": "not plan files (PDF, DXF, PNG or JPG): notes.docx, bid.xlsx"}]


def test_a_password_pdf_sent_in_chunks_is_refused_too(client):
    """A chunked upload is checked from disk, never read whole (sweep-04's streaming): the password case still says so."""
    blob = _locked()
    mid = len(blob) // 2
    for i, part in enumerate((blob[:mid], blob[mid:])):
        r = client.post("/api/projects/proj1/upload-chunk", data={"upload_id": "pw1", "name": "locked.pdf", "index": str(i), "total": "2"},
                        files={"chunk": ("chunk", part, "application/octet-stream")})
    assert r.status_code == 422 and r.json()["detail"].startswith("locked.pdf: ") and "password" in r.json()["detail"], r.text
    assert store.get_project("proj1")["source_files"] == []


def test_a_damaged_pdf_inside_a_zip_is_skipped_and_the_good_one_lands(client):
    body = _post(client, "set.zip", _zip([("Set/A101.pdf", _good()), ("Set/A102.pdf", b"%PDF-1.4 cut")]))
    assert body["added"] == 1 and [s["name"] for s in body["source_files"]] == ["A101.pdf"]
    assert [s["name"] for s in body["skipped"]] == ["A102.pdf"] and "damaged" in body["skipped"][0]["reason"]
