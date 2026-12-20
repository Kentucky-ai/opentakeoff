"""X1b (live 2026-12-14): a one-page A101.pdf added to an indexed 45-page set became an unlinked 46th sheet "A101" beside
A-101, and no addendum was offered. The plan index summary names such pages (possible_revisions) so Documents can offer
to record the file as an addendum; a file a record already delivered, the base set and a file added as new sheets on
purpose are never offered. Fictional set; the Plan Indexer's reads are stubbed (no call)."""
import pytest

import plan_index
import store

BASE = {"name": "Fictional Bid Set.pdf", "sha256": "a" * 64, "superseded_by": ""}
NEW = {"name": "A101.pdf", "sha256": "b" * 64, "superseded_by": ""}
READS = {BASE["sha256"]: [{"page": 1, "sheet_no": "A-001", "has_text": True},
                          {"page": 2, "sheet_no": "A-101", "has_text": True},
                          {"page": 3, "sheet_no": "A-102", "has_text": True}],
         NEW["sha256"]: [{"page": 1, "sheet_no": "A101", "has_text": True}]}


@pytest.fixture
def project(monkeypatch, tmp_path):
    record = {"id": "p1", "source_files": [{"name": BASE["name"], "kind": "plan", "set": "base"},
                                           {"name": NEW["name"], "kind": "plan"}]}
    import plan_reading
    import plan_indexer_client
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(store, "get_project", lambda pid: record)
    monkeypatch.setattr(plan_reading, "allowed", lambda: True)
    monkeypatch.setattr(plan_index, "plan_files", lambda project_dir, rec: [dict(BASE), dict(NEW)])
    monkeypatch.setattr(plan_index, "_pages_for", lambda project_dir, sha: [dict(p) for p in READS.get(sha, [])])
    monkeypatch.setattr(plan_index, "file_error", lambda project_dir, sha: "")
    monkeypatch.setattr(plan_index, "state", lambda project_dir: {"state": "ready"})
    monkeypatch.setattr(plan_index, "free_reading", lambda project_dir, files: False)
    monkeypatch.setattr(plan_index, "is_stale", lambda project_dir, rec: False)
    monkeypatch.setattr(plan_index, "running", lambda pid: False)
    monkeypatch.setattr(plan_index, "available", lambda: True)
    monkeypatch.setattr(plan_indexer_client, "retry_in", lambda project_dir, files: 0)
    monkeypatch.setattr(plan_indexer_client, "status", lambda project_dir, files: {"state": "ready"})
    return record


def test_a_plain_upload_that_reuses_a_sheet_number_is_offered_as_an_addendum(project):
    got = plan_index.summary("p1")
    assert len(got["sheets"]) == 4
    assert got["possible_revisions"] == [{"file": "A101.pdf", "sheet_id": "A101.pdf", "sheet_no": "A101",
                                          "matches": [{"sheet_id": "Fictional Bid Set.pdf#2", "sheet_no": "A-101",
                                                       "file": "Fictional Bid Set.pdf"}]}]


def test_a_file_already_recorded_as_an_addendum_is_not_offered(project):
    project["addendum_records"] = [{"id": "add-1", "number": "1", "kind": "addendum", "files": ["A101.pdf"],
                                    "pages": [{"sheet_id": "A101.pdf", "sheet_no": "A101", "status": "linked",
                                               "revises": "Fictional Bid Set.pdf#2"}]}]
    got = plan_index.summary("p1")
    assert got["possible_revisions"] == []


def test_the_base_set_a_file_added_as_new_sheets_and_a_waiting_file_are_not_offered(project):
    project["source_files"][1]["revision_choice"] = {"choice": "sheets"}
    assert plan_index.summary("p1")["possible_revisions"] == []
    project["source_files"][1].pop("revision_choice")
    project["source_files"][1]["staged"] = {"as": "addendum"}
    assert plan_index.summary("p1")["possible_revisions"] == []
    # both in the base set (uploaded together into an empty project): a duplicate number is not an addendum
    project["source_files"][1].pop("staged")
    project["source_files"][1]["set"] = "base"
    assert plan_index.summary("p1")["possible_revisions"] == []


def test_a_superseded_sheet_is_not_a_match():
    rows = [{"sheet_id": "old.pdf", "file": "old.pdf", "sheet_no": "A-101", "superseded_by": "add.pdf"},
            {"sheet_id": "add.pdf", "file": "add.pdf", "sheet_no": "A-101", "addendum_id": "add-1", "revises": "old.pdf"},
            {"sheet_id": "late.pdf", "file": "late.pdf", "sheet_no": "A 101"}]
    record = {"source_files": [{"name": "old.pdf", "set": "base"}, {"name": "add.pdf"}, {"name": "late.pdf"}],
              "addendum_records": [{"id": "add-1", "files": ["add.pdf"], "pages": []}]}
    assert plan_index.possible_revisions(record, rows) == [
        {"file": "late.pdf", "sheet_id": "late.pdf", "sheet_no": "A 101",
         "matches": [{"sheet_id": "add.pdf", "sheet_no": "A-101", "file": "add.pdf"}]}]
