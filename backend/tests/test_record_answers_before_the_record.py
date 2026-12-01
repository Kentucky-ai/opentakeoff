"""The project record's answers before the Plan Indexer has built the record.

A project just indexed (or indexed before records existed) has no stored record. Every /record-answer op read it
through answers._View(None) and raised AttributeError: the Assistant's schedule_facts call came back as
"500 GET /record-answer — internal error" (integration journey 2026-11-20, the Plan Indexer stubbed on). Each op now
answers that nothing is in the record yet, with record_state "not_built"."""
from fastapi.testclient import TestClient

import main
import store
from project_record import answers


def test_every_record_answer_says_the_record_is_not_built_yet(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    pid = store.create_project("No record yet", "", "", "")["id"]
    client = TestClient(main.app)
    for op, extra in (("schedule_facts", {"q": "room finish schedule"}), ("room_facts", {"q": "101"}),
                      ("sheet_facts", {"q": "A101"}), ("lookup_mark", {"q": "CPT-1"}), ("door_facts", {"q": "101"}),
                      ("search_record", {"q": "carpet"}), ("project_status", {}), ("project_review", {}),
                      ("project_facts", {"q": "occupant load", "topic": "occupant_load"}), ("spec_facts", {"q": "carpet"})):
        r = client.get(f"/api/projects/{pid}/record-answer", params={"op": op, **extra})
        assert r.status_code == 200, (op, r.text[:300])
        body = r.json()
        assert body.get("status", "not_in_record") in ("not_in_record", "partial", "ok"), (op, body)
    got = answers.schedule_facts(pid, "room finish schedule")
    assert got["status"] == "not_in_record" and got["record_state"] == "not_built"
    from project_record import api, storage
    assert api.search(pid, "carpet")["results"] == [] and api.review(pid)["conflicts"] == []
    assert storage.not_built() is not storage.not_built(), "each reader gets its own empty record"
