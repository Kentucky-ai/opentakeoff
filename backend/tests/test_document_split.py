"""Plans and specs in one PDF, sorted by the Plan Indexer (owner: the paid line is meaning; upload sorting is size only).

An upload is kept whole and shown as one document with its page sizes: the app reads no page text to sort it. After
indexing, the result's documents[] says which pages are drawings and which a specification book; a mixed file then
shows as "<stem> - Drawings.pdf" and "<stem> - Specifications.pdf" (pages copied unchanged), the original kept to undo
the split, exactly as the upload's own split did. Fictional documents only."""
import hashlib
from pathlib import Path

import pdf_fixtures as fitz
import pytest

import document_split
import page_sort
import plan_indexer_client as pic
import store
from specifications import intake
from test_inbox_actions import client  # noqa: F401  (signed-in client on a temporary store)


def _mixed_pdf(tmp_path, name="Bid Set.pdf"):
    """Four 36x24 drawing sheets, then six letter pages of a project manual."""
    doc = fitz.open()
    for i in range(4):
        page = doc.new_page(width=2592, height=1728)
        page.insert_text((40, 60), f"FLOOR PLAN - LEVEL {i + 1}", fontsize=12)
        page.insert_text((40, 1700), Path(name).stem.upper(), fontsize=12)   # each test's own file (own recordings)
        page.insert_text((2470, 1700), f"A10{i}", fontsize=22)
    for i in range(6):
        doc.new_page(width=612, height=792).insert_text((54, 72), "\n".join([
            f"SECTION 09 6{i} 13 - FLOORING", "", "PART 1 - GENERAL", "1.1 SUMMARY", "A. Section includes resilient flooring.",
            "PART 2 - PRODUCTS", "2.1 MANUFACTURERS", "A. Fictional Floors Inc.", "PART 3 - EXECUTION", "3.1 INSTALLATION",
            "A. Install per the manufacturer's written instructions.", f"FICTIONAL CLINIC 09 6{i} 13 - {i + 1}",
            "END OF SECTION"]), fontsize=10)
    path = tmp_path / name
    doc.save(path)
    doc.close()
    return path


def _documents(path, *, service_bytes=None):
    """The result's documents[] for the mixed file, as the service writes them (its pieces made by write_pages)."""
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    src = {"name": path.name, "sha256": sha, "pages": 10, "version": 1}
    out = []
    for role, kind, suffix, pages in (("drawing", "plan", "Drawings", [1, 2, 3, 4]),
                                      ("specification", "spec", "Specifications", [5, 6, 7, 8, 9, 10])):
        body = service_bytes(pages) if service_bytes else page_sort.write_pages(path, pages)
        out.append({"bytes": len(body), "document_role": role, "document_role_origin": "content", "kind": kind,
                    "name": f"{path.stem} - {suffix}.pdf", "pages": len(pages), "sha256": hashlib.sha256(body).hexdigest(),
                    "split_from": {**src, "pages_here": page_sort.ranges(pages)}})
    return out


def _upload(client, tmp_path, monkeypatch):
    monkeypatch.setattr(intake, "request", lambda pid, sha, **kw: {"state": "waiting"})
    import plan_index
    monkeypatch.setattr(plan_index, "schedule", lambda *a, **k: None)
    pid = client.post("/api/projects", json={"name": "Fictional Depot", "gc": "Fictional Builders"}).json()["id"]
    path = _mixed_pdf(tmp_path)
    r = client.post(f"/api/projects/{pid}/upload", files=[("files", ("Bid Set.pdf", path.read_bytes(), "application/pdf"))],
                    data={"document_type": "unknown"})
    assert r.status_code == 200, r.text
    return pid, path


def test_an_upload_is_kept_whole_with_its_page_sizes_and_no_text_is_read(client, tmp_path, monkeypatch):
    import sheet_index
    import specifications.sniff as sniff

    def no_reading(*a, **k):
        raise AssertionError("an upload is sorted by the Plan Indexer, not read here")
    monkeypatch.setattr(sheet_index, "index_file", no_reading)
    monkeypatch.setattr(sniff, "_marks", no_reading)
    pid, path = _upload(client, tmp_path, monkeypatch)
    rows = store.get_project(pid)["source_files"]
    assert [r["name"] for r in rows] == ["Bid Set.pdf"]
    row = rows[0]
    assert "split_from" not in row and row.get("document_role_origin") != "content"
    assert row["pages"] == 10
    assert row["page_sizes"] == [{"w_in": 36.0, "h_in": 24.0, "pages": 4}, {"w_in": 8.5, "h_in": 11.0, "pages": 6}]


def test_after_indexing_a_mixed_file_shows_as_drawings_and_specifications(client, tmp_path, monkeypatch):
    queued = []
    pid, path = _upload(client, tmp_path, monkeypatch)
    monkeypatch.setattr(intake, "request", lambda p, sha, **kw: queued.append(sha) or {"state": "waiting"})
    project_dir = store.PROJECTS_DIR / pid
    data = path.read_bytes()
    docs = _documents(path)
    blocks = [[[0, 0, 10, 10, f"A10{i}\n", 0, 0]] for i in range(4)]
    wrote = pic.store_result(pid, project_dir, {"schema": pic.RESULT_SCHEMA, "documents": docs,
                                                "drawings": {"page_blocks": {docs[0]["sha256"]: blocks}}})
    assert wrote["documents"]["split"] == ["Bid Set - Drawings.pdf", "Bid Set - Specifications.pdf"]
    rows = {r["name"]: r for r in store.get_project(pid)["source_files"]}
    assert set(rows) == {"Bid Set - Drawings.pdf", "Bid Set - Specifications.pdf"}
    d, sp = rows["Bid Set - Drawings.pdf"], rows["Bid Set - Specifications.pdf"]
    assert (d["document_role"], sp["document_role"]) == ("drawing", "specification")
    assert (d["split_from"]["pages_here"], sp["split_from"]["pages_here"]) == ("1-4", "5-10")
    assert d["sha256"] == docs[0]["sha256"] and "indexer_sha256" not in d          # the same bytes as the service's
    src = project_dir / "source"
    assert not (src / "Bid Set.pdf").exists()
    assert (src / ".split-originals" / f"{hashlib.sha256(data).hexdigest()}.pdf").read_bytes() == data
    assert len(fitz.open(src / "Bid Set - Specifications.pdf")) == 6
    import sheet_image
    assert sheet_image._blocks_file(src / "Bid Set - Drawings.pdf").exists()        # the piece's own result parts land
    assert queued == [sp["sha256"]]                                                 # the specs go to the spec reader
    import plan_index
    assert [f["name"] for f in plan_index.plan_files(project_dir, store.get_project(pid))] == ["Bid Set - Drawings.pdf"]
    # the set stays indexed under its new files: no second job
    led = pic.ledger(project_dir)
    assert not pic.store_result(pid, project_dir, {"schema": pic.RESULT_SCHEMA, "documents": docs}).get("documents")
    assert pic.ledger(project_dir) == led
    # undo: the file as it came, typed as the person says; it is never split again
    back = client.post(f"/api/projects/{pid}/documents/unsplit", json={"source_sha256": d["split_from"]["sha256"],
                                                                       "keep_as": "drawing"})
    assert back.status_code == 200, back.text
    pic.store_result(pid, project_dir, {"schema": pic.RESULT_SCHEMA, "documents": docs})
    assert [(r["name"], r.get("document_role")) for r in store.get_project(pid)["source_files"]] == [("Bid Set.pdf", "drawing")]


def test_a_piece_whose_bytes_differ_from_the_services_is_found_by_the_services_hash(client, tmp_path, monkeypatch):
    pid, path = _upload(client, tmp_path, monkeypatch)
    project_dir = store.PROJECTS_DIR / pid
    docs = _documents(path, service_bytes=lambda pages: b"%PDF-1.7 service copy " + bytes(str(pages), "ascii"))
    pic.store_result(pid, project_dir, {"schema": pic.RESULT_SCHEMA, "documents": docs})
    d = next(r for r in store.get_project(pid)["source_files"] if r["name"] == "Bid Set - Drawings.pdf")
    assert d["indexer_sha256"] == docs[0]["sha256"] != d["sha256"]
    assert document_split.indexer_sha(project_dir, d["sha256"]) == docs[0]["sha256"]
    assert pic._source_path(project_dir, docs[0]["sha256"]) == project_dir / "source" / "Bid Set - Drawings.pdf"


def test_roles_the_result_reads_type_an_unsplit_file_unless_a_person_typed_it(client, tmp_path, monkeypatch):
    pid, path = _upload(client, tmp_path, monkeypatch)
    project_dir = store.PROJECTS_DIR / pid
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    one = [{"name": "Bid Set.pdf", "sha256": sha, "kind": "spec", "document_role": "specification",
            "document_role_origin": "content", "sorted": {"decision": "specification", "pages": 10}}]
    pic.store_result(pid, project_dir, {"schema": pic.RESULT_SCHEMA, "documents": one})
    row = store.get_project(pid)["source_files"][0]
    assert (row["document_role"], row["document_role_origin"]) == ("specification", "content")

    def typed(rec):
        rec["source_files"][0].update(document_role="drawing", document_role_origin="human")
    store.mutate_project(pid, typed)
    pic.store_result(pid, project_dir, {"schema": pic.RESULT_SCHEMA, "documents": one})
    assert store.get_project(pid)["source_files"][0]["document_role"] == "drawing"


def test_the_indexers_sort_replaces_the_upload_boxs_type(client, tmp_path, monkeypatch):
    """A spec book dropped in the plans box (typed by the box, not by a person) takes the type the Plan Indexer read
    from its pages, as the indexer already indexed it; the box's type is not sent to the indexer."""
    pid, path = _upload(client, tmp_path, monkeypatch)
    project_dir = store.PROJECTS_DIR / pid
    sha = hashlib.sha256(path.read_bytes()).hexdigest()

    def plans_box(rec):
        rec["source_files"][0].update(document_role="drawing", document_role_origin="upload")
    store.mutate_project(pid, plans_box)
    assert pic._typed_roles(project_dir, store.get_project(pid)["source_files"]) == {}
    one = [{"name": "Bid Set.pdf", "sha256": sha, "kind": "spec", "document_role": "specification",
            "document_role_origin": "content", "sorted": {"decision": "specification", "pages": 10}}]
    pic.store_result(pid, project_dir, {"schema": pic.RESULT_SCHEMA, "documents": one})
    row = store.get_project(pid)["source_files"][0]
    assert (row["document_role"], row["document_role_origin"]) == ("specification", "content")


@pytest.mark.parametrize("ranges, pages", [("1-3", [1, 2, 3]), ("1-3, 7-8", [1, 2, 3, 7, 8]), ("5", [5])])
def test_pages_here_ranges(ranges, pages):
    assert document_split.pages_of(ranges) == pages and page_sort.ranges(pages) == ranges


def test_indexing_a_mixed_upload_splits_it_end_to_end(client, tmp_path, monkeypatch):
    """Upload whole, index (the stand-in answers the drawings job with documents[]), then the two documents."""
    pid, path = _upload(client, tmp_path, monkeypatch)
    import plan_index
    assert plan_index.build(pid)["state"] != "error"
    rows = {r["name"]: r for r in store.get_project(pid)["source_files"]}
    assert set(rows) == {"Bid Set - Drawings.pdf", "Bid Set - Specifications.pdf"}
    assert rows["Bid Set - Drawings.pdf"]["split_from"]["pages_here"] == "1-4"
    assert rows["Bid Set - Specifications.pdf"]["document_role"] == "specification"
    files = plan_index.plan_files(store.PROJECTS_DIR / pid, store.get_project(pid))
    led = pic.ledger(store.PROJECTS_DIR / pid)
    assert [v["state"] for k, v in led["sets"].items() if k == pic.set_key(files)] == ["ready"]   # no second job


def test_an_emailed_bid_set_is_imported_whole_and_split_when_indexed(client, tmp_path, monkeypatch, paid):
    import inbox_actions
    from test_inbox_actions import _mail
    paid("mail_ingestion", "plan_indexer")
    monkeypatch.setattr(intake, "request", lambda pid, sha, **kw: {"state": "waiting"})
    path = _mixed_pdf(tmp_path, "Pier Bid Set.pdf")
    mid = _mail(subject="ITB: Fictional Pier", body="Bid set attached.", files={"Pier Bid Set.pdf": path.read_bytes()},
                triage={"category": "bid_invite", "extract": {"project_name": "Fictional Pier", "gc_company": "Fictional GC"}})
    state = inbox_actions.auto_import(mid)
    assert state["result"]["drawings"] == ["Pier Bid Set.pdf"] and state["result"]["split"] == []
    pid = state["result"]["project_id"]
    import plan_index
    plan_index.build(pid)
    names = sorted(r["name"] for r in store.get_project(pid)["source_files"])
    assert names == ["Pier Bid Set - Drawings.pdf", "Pier Bid Set - Specifications.pdf"]
