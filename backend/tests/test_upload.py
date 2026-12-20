"""Chunked-upload reassembly test (no Claude, no network).

Verifies the /upload-chunk endpoint stitches multi-chunk files back together and
processes them like a normal upload — the path that lets big plansets bypass the
Cloudflare ~100MB proxy body cap.
"""
from pdf_fixtures import real_pdf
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
    (tmp_path / "proj1" / "project.json").write_text(json.dumps({"id": "proj1", "name": "P", "source_files": []}))
    return TestClient(main.app)


def _post_chunk(client, uid, name, index, total, blob):
    return client.post(
        "/api/projects/proj1/upload-chunk",
        data={"upload_id": uid, "name": name, "index": str(index), "total": str(total)},
        files={"chunk": ("chunk", blob, "application/octet-stream")},
    )


def test_chunked_pdf_reassembles(client, tmp_path):
    body = real_pdf("chunked", pad=5000)
    mid = len(body) // 2
    r1 = _post_chunk(client, "u1", "Big Planset.pdf", 0, 2, body[:mid])
    assert r1.status_code == 200 and r1.json().get("received") == 1   # interim ack, not done
    r2 = _post_chunk(client, "u1", "Big Planset.pdf", 1, 2, body[mid:])
    assert r2.status_code == 200
    j = r2.json()
    assert j["added"] == 1 and j["done"] is True
    saved = (tmp_path / "proj1" / "source" / "Big Planset.pdf").read_bytes()
    assert saved == body                          # exact reassembly, no corruption
    # this upload's chunk scratch dir is cleaned up
    assert not (tmp_path / "proj1" / "source" / ".chunks" / "u1").exists()


def test_chunk_bad_metadata_rejected(client):
    r = _post_chunk(client, "u2", "x.pdf", 5, 2, b"data")   # index >= total
    assert r.status_code == 400


def test_single_chunk_behaves_like_plain_upload(client, tmp_path):
    body = real_pdf("small")
    r = _post_chunk(client, "u3", "one.pdf", 0, 1, body)
    assert r.status_code == 200 and r.json()["added"] == 1
    assert (tmp_path / "proj1" / "source" / "one.pdf").read_bytes() == body


def test_final_chunk_retry_returns_the_original_completed_receipt(client, tmp_path):
    body = real_pdf("fictional plan", pad=7000)
    middle = len(body) // 2
    assert _post_chunk(client, "retry", "plan.pdf", 0, 2, body[:middle]).status_code == 200
    first = _post_chunk(client, "retry", "plan.pdf", 1, 2, body[middle:])
    assert first.status_code == 200 and first.json()["done"]
    replay = _post_chunk(client, "retry", "plan.pdf", 1, 2, body[middle:])
    assert replay.status_code == 200, replay.text
    assert replay.json() == first.json()
    assert (tmp_path / "proj1/source/plan.pdf").read_bytes() == body
    assert len(store.get_project("proj1")["source_files"]) == 1


def test_processing_failure_keeps_landed_parts_for_retry(client, tmp_path, monkeypatch):
    body = real_pdf("fictional recoverable plan")
    middle = len(body) // 2
    original = main._store_plan_file
    def fail(*args, **kwargs):
        raise RuntimeError("Fictional processing interruption")
    assert _post_chunk(client, "processing", "plan.pdf", 0, 2, body[:middle]).status_code == 200
    monkeypatch.setattr(main, "_store_plan_file", fail)
    with pytest.raises(RuntimeError, match="Fictional processing interruption"):
        _post_chunk(client, "processing", "plan.pdf", 1, 2, body[middle:])
    monkeypatch.setattr(main, "_store_plan_file", original)
    retried = _post_chunk(client, "processing", "plan.pdf", 1, 2, body[middle:])
    assert retried.status_code == 200, retried.text
    assert retried.json()["done"]
    assert (tmp_path / "proj1/source/plan.pdf").read_bytes() == body


@pytest.mark.parametrize("change", ["name", "total", "bytes"])
def test_upload_id_cannot_be_reused_for_different_content(client, change):
    assert _post_chunk(client, "identity", "plan.pdf", 0, 1, real_pdf("original")).status_code == 200
    replay = _post_chunk(client, "identity", "other.pdf" if change == "name" else "plan.pdf", 0,
                         2 if change == "total" else 1,
                         real_pdf("changed") if change == "bytes" else real_pdf("original"))
    assert replay.status_code == 409, replay.text


@pytest.mark.parametrize("chunked", [False, True])
@pytest.mark.parametrize("name", ["notes.txt", "rates.xlsx", "instructions.docx"])
def test_document_upload_keeps_reference_and_downloads_original(client, tmp_path, chunked, name):
    body = b"Fictional reference bytes; never a plan or parser input."
    if chunked:
        response = _post_chunk(client, "reference", name, 0, 1, body)
    else:
        response = client.post("/api/projects/proj1/upload", files={"files": (name, body)})
    assert response.status_code == 200
    assert response.json()["added"] == 1
    entry = response.json()["source_files"][0]
    assert entry["kind"] == "attachment"
    assert entry["role"] == "reference"
    assert entry["name"] == name
    assert "revises" not in entry
    downloaded = client.get(f"/api/projects/proj1/attachments/{name}")
    assert downloaded.status_code == 200
    assert downloaded.content == body
    repeat = _post_chunk(client, "reference-repeat", name, 0, 1, body)
    assert repeat.json()["added"] == 0
    assert len(repeat.json()["source_files"]) == 1


def test_reference_upload_collision_preserves_both_files(client, tmp_path):
    first = _post_chunk(client, "first", "../notes.txt", 0, 1, b"Fictional first reference")
    second = _post_chunk(client, "second", "notes.txt", 0, 1, b"Fictional changed reference")
    assert first.status_code == second.status_code == 200
    assert [f["name"] for f in second.json()["source_files"]] == ["notes.txt", "notes-2.txt"]
    assert second.json().get("revised") == []
    source = tmp_path / "proj1" / "source"
    assert (source / "notes.txt").read_bytes() == b"Fictional first reference"
    assert (source / "notes-2.txt").read_bytes() == b"Fictional changed reference"


def test_active_upload_rejects_changed_chunk_and_name(client):
    body = real_pdf('active')       # the assembled file is a real plan: a junk one is refused (_pdf_problem)
    first, end = body[:len(body) // 2], body[len(body) // 2:]
    assert _post_chunk(client, 'active', 'plan.pdf', 0, 2, first).status_code == 200
    assert _post_chunk(client, 'active', 'plan.pdf', 0, 2, first[:-5] + b'other').status_code == 409
    assert _post_chunk(client, 'active', 'other.pdf', 1, 2, end).status_code == 409
    assert _post_chunk(client, 'active', 'plan.pdf', 1, 2, end).status_code == 200


def test_receipts_expire_when_a_new_upload_starts(client, tmp_path):
    assert _post_chunk(client, 'old', 'old.pdf', 0, 1, real_pdf('old')).status_code == 200
    path = tmp_path / 'proj1/source/.upload-receipts/old.json'
    receipt = json.loads(path.read_text())
    receipt['created'] = 0
    path.write_text(json.dumps(receipt))
    assert _post_chunk(client, 'new', 'new.pdf', 0, 1, real_pdf('new')).status_code == 200
    assert not path.exists()


def test_parallel_uploads_preserve_both_source_records(client, tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import time
    original = main._store_plan_file
    def delayed(*args, **kwargs):
        time.sleep(.03)  # force read-modify-write overlap without the project lock
        return original(*args, **kwargs)
    monkeypatch.setattr(main, '_store_plan_file', delayed)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda n: _post_chunk(client, n, n + '.pdf', 0, 1, real_pdf(n)), ['a', 'b']))
    assert all(r.status_code == 200 for r in results)
    assert {s['name'] for s in store.get_project('proj1')['source_files']} == {'a.pdf', 'b.pdf'}


def test_parallel_plain_uploads_of_one_name_keep_both_sheets(client, tmp_path, monkeypatch):
    # Both requests read the manifest before either lands: a name chosen from that stale
    # read wrote the second A101.pdf over the first and saved only one row.
    import threading
    from concurrent.futures import ThreadPoolExecutor
    original, both_reading = main._store_plan_file, threading.Barrier(2, timeout=5)
    def overlapping(*args, **kwargs):
        both_reading.wait()
        return original(*args, **kwargs)
    monkeypatch.setattr(main, '_store_plan_file', overlapping)
    monkeypatch.setattr(main.plan_index, 'schedule', lambda pid: None)
    bodies = [real_pdf('fictional sheet one'), real_pdf('fictional sheet two')]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda body: client.post('/api/projects/proj1/upload',
                                                         files={'files': ('A101.pdf', body)}), bodies))
    assert all(r.status_code == 200 for r in results), [r.text for r in results]
    rows = store.get_project('proj1')['source_files']
    assert sorted(r['name'] for r in rows) == ['A101-2.pdf', 'A101.pdf']
    source = tmp_path / 'proj1' / 'source'
    assert {(source / r['name']).read_bytes() for r in rows} == set(bodies)
    # the later one is an addendum re-issue of the earlier, exactly as a sequential upload
    assert next(r for r in rows if r['name'] == 'A101-2.pdf')['revises'] == 'A101.pdf'
    assert not (source / '.chunks').exists()   # staging cleaned up


@pytest.mark.parametrize('route,field', [('attachments', 'source_files'), ('takeoff-plans', 'takeoff_files')])
def test_parallel_attachment_uploads_keep_every_row(client, monkeypatch, route, field):
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor
    original = main.upload_limits.write
    def slow(*args, **kwargs):
        time.sleep(.05)   # a stale manifest read before this write used to be saved after it
        return original(*args, **kwargs)
    monkeypatch.setattr(main.upload_limits, 'write', slow)
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda n: client.post(f'/api/projects/proj1/{route}',
                                                      files={'files': (f'{n}.pdf', real_pdf(n))}), 'abc'))
    assert all(r.status_code == 200 for r in results), [r.text for r in results]
    assert {s['name'] for s in store.get_project('proj1')[field]} == {'a.pdf', 'b.pdf', 'c.pdf'}


def test_final_chunk_is_drawn_without_holding_the_project_lock(client, monkeypatch):
    # A drawing can take minutes to convert; in collaboration mode the project lock is a
    # held Postgres row. Other writers to the project must not wait behind it.
    import threading
    from project_lock import project_write_lock
    original, free = main._store_plan_file, []
    def probe(*args, **kwargs):
        attempt = threading.Thread(target=lambda: free.append(_try_lock(project_write_lock('proj1'))))
        attempt.start(); attempt.join()
        return original(*args, **kwargs)
    monkeypatch.setattr(main, '_store_plan_file', probe)
    assert _post_chunk(client, 'drawn', 'plan.pdf', 0, 1, real_pdf('fictional')).json()['added'] == 1
    assert free == [True]


def _try_lock(lock):
    if lock.acquire(timeout=1):
        lock.release()
        return True
    return False


def test_chunk_total_is_bounded(client):
    response = _post_chunk(client, 'endless', 'plan.pdf', 0, main._MAX_CHUNKS + 1, real_pdf('part'))
    assert response.status_code == 400


def test_planset_zip_held_to_archive_budgets_for_paid_tenants(client, tmp_path, monkeypatch):
    import io
    import zipfile
    import project_archive
    monkeypatch.setattr(project_archive, 'MAX_TOTAL_ENTRIES', 2)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, 'w') as z:
        for i in range(3):
            z.writestr(f'sheets/A10{i}.pdf', real_pdf(f'fictional {i}'))
    response = client.post('/api/projects/proj1/upload', files={'files': ('set.zip', archive.getvalue())})
    assert response.status_code == 413, response.text
    assert store.get_project('proj1')['source_files'] == []
    monkeypatch.setattr(project_archive, 'MAX_TOTAL_ENTRIES', 10_000)
    monkeypatch.setattr(project_archive, 'MAX_TOTAL_BYTES', 20)   # declared inflated size
    response = client.post('/api/projects/proj1/upload', files={'files': ('set.zip', archive.getvalue())})
    assert response.status_code == 413, response.text


def test_a_chunked_pdf_is_never_held_whole_in_memory(client, tmp_path, monkeypatch):
    # sweep-04: a 1 GB plan set peaked at 1.3 GB inside the upload (assembled file read whole to hash it, again to stage
    # it, again to commit it). Assemble, hash, stage and publish in pieces: nothing reads the whole file.
    from pathlib import Path
    body = real_pdf("streamed", pad=600_000)
    parts = [body[i:i + 250_000] for i in range(0, len(body), 250_000)]
    real_read = Path.read_bytes

    def guarded(self):
        data = real_read(self)
        assert len(data) < 100_000 or self.name.endswith(".part"), f"read {self} whole ({len(data)} bytes)"
        return data
    monkeypatch.setattr(Path, "read_bytes", guarded)
    for i, part in enumerate(parts):
        r = _post_chunk(client, "stream1", "Big.pdf", i, len(parts), part)
        assert r.status_code == 200, r.text
    row = r.json()["source_files"][0]
    assert r.json()["added"] == 1 and row["bytes"] == len(body) and row["pages"] == 1
    import hashlib
    assert row["sha256"] == hashlib.sha256(body).hexdigest()
    assert real_read(tmp_path / "proj1" / "source" / "Big.pdf") == body            # byte for byte
    assert not list((tmp_path / "proj1" / "source").glob("*.tmp"))                # no temp left beside it


# ── a plan that cannot be opened is refused, in words ──────────────────────────────────────────────────────

def _real_pdf(pages=1):
    import pdf_fixtures as fz
    d = fz.open()
    for i in range(pages):
        d.new_page(width=300, height=200).insert_text((40, 60), f"A10{i + 1}")
    return d.tobytes()


@pytest.mark.parametrize("label,blob,words", [
    ("cut.pdf", _real_pdf()[:300], "cut off or damaged"),
    ("junk.pdf", b"%PDF-1.4\n" + b"junk" * 200, "cut off or damaged"),
    ("notpdf.pdf", b"hello, this is a text file", "not a PDF"),
])
def test_a_plan_that_cannot_be_opened_is_refused_not_stored(client, tmp_path, label, blob, words):
    """Plain uploads used to store anything named .pdf (a 5-byte file, a truncated download); every later view of the sheet failed."""
    r = client.post("/api/projects/proj1/upload", files={"files": (label, blob, "application/pdf")})
    assert r.status_code == 422, r.text
    assert label in r.json()["detail"] and words in r.json()["detail"]
    assert not (tmp_path / "proj1" / "source" / label).exists()
    assert json.loads((tmp_path / "proj1" / "project.json").read_text())["source_files"] == []


def test_one_bad_file_in_an_upload_does_not_stop_the_good_one(client, tmp_path):
    r = client.post("/api/projects/proj1/upload", files=[("files", ("good.pdf", _real_pdf(), "application/pdf")),
                                                          ("files", ("bad.pdf", b"%PDF-1.4 cut", "application/pdf"))])
    assert r.status_code == 200, r.text
    body = r.json()
    assert [f["name"] for f in body["source_files"]] == ["good.pdf"]
    assert body["skipped"][0]["name"] == "bad.pdf" and "cut off or damaged" in body["skipped"][0]["reason"]


def test_a_chunked_upload_of_a_damaged_pdf_is_refused_too(client, tmp_path):
    r = _post_chunk(client, "dmg", "dmg.pdf", 0, 1, _real_pdf()[:200])
    assert r.status_code == 422 and "dmg.pdf" in r.json()["detail"]
    assert not (tmp_path / "proj1" / "source" / ".chunks" / "dmg").exists()


def test_a_good_pdf_still_uploads_with_the_check_on(client, tmp_path):
    r = client.post("/api/projects/proj1/upload", files={"files": ("A101.pdf", _real_pdf(3), "application/pdf")})
    assert r.status_code == 200 and r.json()["added"] == 1


@pytest.mark.parametrize("chunked", [False, True])
def test_same_content_under_another_name_is_named_and_keeps_the_original_role(client, tmp_path, chunked):
    """W12a: the same bytes uploaded again under another name (from the Documents tab, typed "unknown") were silently
    left out, and the original's role flipped from drawing to unclassified. The answer names the file it duplicates and
    the original keeps its role."""
    body = real_pdf("w12 duplicate")
    first = client.post("/api/projects/proj1/upload", data={"document_type": "drawing"},
                        files={"files": ("A101.pdf", body, "application/pdf")})
    assert first.status_code == 200 and first.json()["source_files"][0]["document_role"] == "drawing"
    if chunked:
        r = client.post("/api/projects/proj1/upload-chunk",
                        data={"upload_id": "dup", "name": "Copy of A101.pdf", "index": "0", "total": "1", "document_type": "unknown"},
                        files={"chunk": ("chunk", body, "application/octet-stream")})
    else:
        r = client.post("/api/projects/proj1/upload", data={"document_type": "unknown"},
                        files={"files": ("Copy of A101.pdf", body, "application/pdf")})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["added"] == 0
    rows = j["source_files"]
    assert [x["name"] for x in rows] == ["A101.pdf"]
    assert rows[0]["document_role"] == "drawing"
    assert store.get_project("proj1")["source_files"][0]["document_role"] == "drawing"
    dup = [k for k in j.get("skipped", []) if k.get("code") == "duplicate"]
    assert len(dup) == 1 and dup[0]["name"] == "Copy of A101.pdf" and dup[0].get("same_as") == "A101.pdf"
