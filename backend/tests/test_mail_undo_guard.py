"""Undo and the one-click answers on mail ingestion: they sit outside the per-project gate, so they check it themselves, and
Undo never deletes a job a person has worked in. Fake Gmail, corpus mail, no model."""
import pytest

import inbox
import store
from mail_ingest import pipeline
from mailboxes import sync
from mailcorpus import generator
from test_mail_ingest_providers import env, _connect, _reads  # noqa: F401

PAT = {"name": "Pat Manager", "role": "precon_manager"}


def _asked(fake, n=1):
    row = _connect("gmail")
    from mailcorpus import newsys
    scans = [e for e in generator.generate("dev") if e["scenario"] == "scanned_invite" and newsys.predict(e, mode="rules+ml")["ask"]][:n]
    assert len(scans) == n
    for i, e in enumerate(scans):
        fake.add(e["msg"], f"u{i}")
    sync.sync_mailbox(row["id"])
    pipeline.resume()
    return [q["message_id"] for q in pipeline.questions()]


def test_undo_removes_a_job_nobody_has_worked_in(env):
    (mid,) = _asked(env)
    pipeline.answer(mid, "new", PAT)
    (job,) = store.list_projects()
    pipeline.undo(mid, PAT)
    assert store.list_projects() == [] and pipeline.status(mid)["state"] == "undone"


@pytest.mark.parametrize("work", ["takeoff", "estimate", "version", "status"])
def test_undo_never_deletes_a_job_a_person_has_worked_in(env, work):
    (mid,) = _asked(env)
    pipeline.answer(mid, "new", PAT)
    (job,) = store.list_projects()
    folder = store.PROJECTS_DIR / job["id"]
    if work == "takeoff":
        (folder / "takeoff_canvas").mkdir()
        (folder / "takeoff_canvas" / "annotations.json").write_text("{}")
    elif work == "estimate":
        (folder / "model.json").write_text("{}")
    elif work == "version":
        store.update_project(job["id"], latest_version=2)
    else:
        store.update_project(job["id"], status="won")
    with pytest.raises(pipeline.AnswerError) as refused:
        pipeline.undo(mid, PAT)
    assert refused.value.status == 409 and "work in it" in refused.value.message
    assert store.get_project(job["id"]) is not None and pipeline.status(mid)["state"] == "filed"   # was: deleted for good


def test_a_person_who_cannot_edit_the_job_cannot_undo_its_filing(env):
    (mid,) = _asked(env)
    pipeline.answer(mid, "new", PAT)
    (job,) = store.list_projects()
    for stranger in ({"name": "Someone Else", "role": "estimator"}, {"name": "Viewer", "role": "owner"}):
        with pytest.raises(pipeline.AnswerError) as refused:
            pipeline.undo(mid, stranger)
        assert refused.value.status == 403
    assert store.get_project(job["id"]) is not None and pipeline.status(mid)["state"] == "filed"
    pipeline.undo(mid, PAT)                                  # the person who started it may take it back
    assert store.list_projects() == []


def test_the_read_only_seat_cannot_start_jobs_from_mail(env):
    (mid,) = _asked(env)
    with pytest.raises(pipeline.AnswerError) as refused:
        pipeline.answer(mid, "new", {"name": "Viewer", "role": "owner"})
    assert refused.value.status == 403 and store.list_projects() == [] and pipeline.status(mid)["state"] == "asked"


def test_an_unknown_kind_of_mail_is_refused_not_filed(env):
    (mid,) = _asked(env)
    rec = store.create_project("Existing Job", "Some GC", "", "2027-01-05")
    with pytest.raises(pipeline.AnswerError) as refused:
        pipeline.answer(mid, rec["id"], PAT, "weird")
    assert refused.value.status == 422 and pipeline.status(mid)["state"] == "asked"
    assert len(_reads()) == 1


def test_the_message_says_when_the_job_it_was_filed_to_has_since_been_deleted(env):
    import main
    from fastapi.testclient import TestClient
    client = TestClient(main.app)
    (mid,) = _asked(env)
    pipeline.answer(mid, "new", PAT)
    (job,) = store.list_projects()
    assert client.get(f"/api/inbox/{mid}").json()["ingest"]["job_exists"] is True
    store.delete_project(job["id"])
    shown = client.get(f"/api/inbox/{mid}").json()["ingest"]
    assert shown["state"] == "filed" and shown["job_exists"] is False             # the page then offers no link to nothing
    full = client.get(f"/api/inbox/{mid}").json()
    assert full["action"]["result"]["project_deleted"] is True                    # "Open the project" is not offered either
