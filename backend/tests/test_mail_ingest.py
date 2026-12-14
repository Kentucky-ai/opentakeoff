"""Automatic job-mail ingestion in the app (mail_ingest.pipeline): read once per provider message, filed or asked,
crash- and retry-safe, billed exactly once per message read, never billed for filtered mail, never sending mail.
Messages come from the synthetic corpus (tests/mailcorpus); every company and person is fictional."""
import json
import time

import pytest

import inbox
import kentucky_ai
import store
from mail_ingest import pipeline
from mailboxes import sync
from mailcorpus import generator, mime

MAILBOX = {"id": "mb_t", "provider": "gmail", "address": "estimating@bluegrassfloor.test", "owner": "id:1",
           "owner_name": "Terry Ballard", "shared": 1}


@pytest.fixture(autouse=True)
def _workspace(tmp_path, monkeypatch):
    import config
    import plan_index
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(plan_index, "schedule", lambda pid: None)     # no background plan read in tests


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    import main
    return TestClient(main.app)


@pytest.fixture(autouse=True)
def _paid(paid, monkeypatch):
    paid("mail_ingestion")
    monkeypatch.setattr(pipeline, "_llm", lambda: None)            # deterministic: no model in these tests
    monkeypatch.setattr(inbox, "_ask", lambda *a, **k: None)       # the model triage reads nothing here
    import mail_transport
    from mailboxes import gmail, outlook

    def never(*a, **k):
        raise AssertionError("ingestion must never send mail")
    for mod, name in ((mail_transport, "send"), (gmail, "send"), (outlook, "send"), (gmail, "create_draft"),
                      (outlook, "create_draft")):
        monkeypatch.setattr(mod, name, never)


def _example(scenario: str, split: str = "dev", nth: int = 0, files: bool | None = None) -> dict:
    """The nth corpus example of a scenario; with ``files`` True only one the reader files on its own."""
    hits = [e for e in generator.generate(split) if e["scenario"] == scenario]
    if files:
        from mailcorpus import newsys
        hits = [e for e in hits if not newsys.predict(e, mode="rules+ml")["ask"]]
    return hits[nth]


def _world(example: dict) -> dict:
    """The example's existing jobs as real projects; {corpus key: project id}."""
    ids = {}
    for j in example["world"]["jobs"]:
        rec = store.create_project(j["name"], j["gc"], "", j["bid_due"][:10])
        from mail_ingest import platforms
        store.update_project(rec["id"], address=j["address"], gc_email=j["gc_email"], project_number=j["number"],
                             mail_refs=[r for r in (platforms.project_ref(u) for u in j.get("links") or []) if r])
        ids[j["key"]] = rec["id"]
    for h in example["world"]["history"]:
        with inbox.connection() as conn:
            if h["kind"] == "outbound_rfi":
                conn.execute("INSERT INTO outbound (id, mailbox_id, via, mode, rfc_message_id, thread_kind, project_id, "
                             "ref_id, at) VALUES (?,?,?,?,?,?,?,?,?)", ("ob" + h["message_id"][1:9], MAILBOX["id"],
                             "gmail", "send", h["message_id"], "rfi", ids[h["job"]], h.get("ref", ""), time.time()))
            else:
                conn.execute("INSERT INTO messages (id, provider_id, received_at, stored_at, from_addr, subject, body, "
                             "project_id, files_json, rfc_message_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
                             ("msg_h" + h["message_id"][1:9], "h:" + h["message_id"], "2026-08-01T00:00:00Z",
                              time.time(), "", h["subject"], "", ids[h["job"]], "[]", h["message_id"]))
    return ids


def _deliver(example: dict, pid: str = "g1", box: dict = MAILBOX) -> str | None:
    return sync.store_message(box, mime.meta(example["msg"], pid), mime.to_mime(example["msg"]))


def _reads() -> list:
    return [e for e in kentucky_ai.usage_events() if e["feature"] == "mail_ingestion" and e["event"] == "message_read"]


# ── filing ───────────────────────────────────────────────────────────────────

def test_a_platform_invite_starts_the_job_with_its_zone_and_is_billed_once():
    e = _example("bc_invite", files=True)
    _world(e)
    mid = _deliver(e)
    st = pipeline.process(mid)
    assert st["state"] == "filed" and st["decision"]["kind"] == "bid_invite"
    rec = store.get_project(st["applied"]["project_id"])
    lab = e["label"]["fields"]
    assert rec["name"] == lab["project_name"] and rec["gc"] == lab["gc_company"]
    assert rec["bid_due_at"] == lab["bid_due"] and rec["bid_tz"] == lab["bid_tz"]
    assert rec["mail_refs"] and rec["plan_links"] == lab["links"]
    assert len(_reads()) == 1
    assert inbox.get_message(mid)["thread"]["project_id"] == rec["id"]       # the invite is filed to its new job


def test_an_addendum_in_the_jobs_thread_is_staged_on_that_job_and_not_acknowledged():
    # revisions plan 4.3 changed this on purpose: an addendum read from mail used to be listed as ACKNOWLEDGED on the
    # proposal; now it is staged as a draft record for a person to record, and nothing is acknowledged
    e = next(x for x in generator.generate("dev") if x["scenario"] == "addendum" and x["msg"]["in_reply_to"])
    ids = _world(e)
    mid = _deliver(e)
    st = pipeline.process(mid)
    assert st["state"] == "filed" and st["applied"]["project_id"] == ids["J1"]
    # logged on the job as arrived; acknowledging it on the proposal stays the estimator's own act (research plan 0.2,
    # B07: this test used to assert the mail ticked it acknowledged)
    rec = store.get_project(ids["J1"])
    assert any(str(a.get("label")).startswith("Addendum") for a in rec["addenda_log"])
    assert not any(str(a).startswith("Addendum") for a in rec.get("addenda") or [])
    assert not rec.get("addenda"), "nothing acknowledged on the proposal"
    (draft,) = rec["addendum_drafts"]
    assert draft["status"] == "staged" and draft["label"].startswith("Addendum") and draft["message_id"] == mid
    assert not rec.get("source_files"), "the plan set is unchanged until a person records it"
    pipeline.undo(mid, {"name": "Terry"})
    assert not store.get_project(ids["J1"]).get("addendum_drafts")


def test_a_bid_date_change_moves_the_date_and_undo_puts_it_back():
    e = next(x for x in generator.generate("dev") if x["scenario"] == "bid_date_change")
    ids = _world(e)
    old = store.get_project(ids["J1"])["bid_due_date"]
    mid = _deliver(e)
    st = pipeline.process(mid)
    assert st["state"] == "filed"
    assert store.get_project(ids["J1"])["bid_due_at"] == e["label"]["fields"]["bid_due"]
    pipeline.undo(mid, {"name": "Terry"})
    assert store.get_project(ids["J1"])["bid_due_date"] == old
    assert pipeline.status(mid)["state"] == "undone"
    assert inbox.get_message(mid)["thread"] is None


def test_another_gc_inviting_us_to_a_job_we_have_joins_its_bidders_list():
    e = _example("other_gc_invite", files=True)
    ids = _world(e)
    before = len(store.list_projects())
    st = pipeline.process(_deliver(e))
    assert st["state"] == "filed" and st["applied"]["project_id"] == ids["J1"]
    assert len(store.list_projects()) == before                              # no second job
    gcs = [g["gc"] for g in store.get_project(ids["J1"])["bid"]["gcs"]]
    assert e["label"]["fields"]["gc_company"] in gcs


def test_phishing_and_newsletters_never_start_a_job():
    for scenario in ("phishing", "digest", "marketing"):
        e = _example(scenario)
        _world(e)
        before = len(store.list_projects())
        st = pipeline.process(_deliver(e, pid=f"p-{scenario}"))
        assert st["state"] == "ignored", scenario
        assert len(store.list_projects()) == before


# ── asking, answering, undo ─────────────────────────────────────────────────

def test_an_unreadable_scan_is_asked_and_one_click_starts_the_job_then_undo_removes_it():
    e = _example("scanned_invite")
    _world(e)
    mid = _deliver(e)
    st = pipeline.process(mid)
    assert st["state"] == "asked" and st["decision"]["job"] == "new"           # the best guess is shown
    assert any(q["message_id"] == mid for q in pipeline.questions())
    st = pipeline.answer(mid, "new", {"name": "Terry"})
    pid = st["applied"]["project_id"]
    assert st["state"] == "filed" and store.get_project(pid) is not None
    pipeline.undo(mid, {"name": "Terry"})
    assert store.get_project(pid) is None and pipeline.status(mid)["state"] == "undone"
    st = pipeline.answer(mid, "ignore", {"name": "Terry"})
    assert st["state"] == "ignored"
    assert len(_reads()) == 1                                                  # asking, answering, undo: one read


def test_the_assistant_cannot_answer_or_undo():
    e = _example("scanned_invite")
    _world(e)
    mid = _deliver(e)
    pipeline.process(mid)
    with pytest.raises(pipeline.AnswerError):
        pipeline.answer(mid, "new", {"name": "Assistant", "role": "agent"})


def test_the_api_answers_and_undoes(client):
    e = _example("scanned_invite")
    _world(e)
    mid = _deliver(e)
    pipeline.process(mid)
    got = client.get(f"/api/inbox/{mid}").json()
    assert got["ingest"]["state"] == "asked"
    assert client.get("/api/inbox/ingest/questions").json()["questions"][0]["message_id"] == mid
    r = client.post(f"/api/inbox/{mid}/ingest", json={"choice": "new"})
    assert r.status_code == 200 and r.json()["state"] == "filed"
    assert client.post(f"/api/inbox/{mid}/ingest", json={"choice": "new"}).status_code == 409   # once
    assert client.post(f"/api/inbox/{mid}/ingest/undo").json()["state"] == "undone"


# ── exactly once ─────────────────────────────────────────────────────────────

def test_a_redelivered_or_reprocessed_message_is_read_filed_and_billed_once():
    e = _example("gc_direct_invite", files=True)
    _world(e)
    mid = _deliver(e)
    assert _deliver(e) is None                                    # the same provider message again
    assert _deliver(e, box={**MAILBOX, "id": "mb_other"}) is None   # the same Message-ID in a second mailbox
    pipeline.process(mid)
    pipeline.process(mid)
    pipeline.resume()
    inbox.read_and_route(mid)
    assert len([p for p in store.list_projects() if (p.get("from_inbox") or {}).get("message_id") == mid]) == 1
    assert len(_reads()) == 1


def test_a_crash_mid_read_is_recovered_once_the_lease_expires():
    e = _example("planhub_invite", files=True)
    _world(e)
    mid = _deliver(e)
    assert pipeline._claim(mid)                                  # a worker took it ... and died
    assert pipeline.resume() == 0 and pipeline.status(mid)["state"] == "processing"   # lease still held: not touched
    with inbox.connection() as conn:
        conn.execute("UPDATE ingest SET lease_until=? WHERE message_id=?", (time.time() - 1, mid))
    pipeline.resume()
    assert pipeline.status(mid)["state"] == "filed"
    assert len(_reads()) == 1


def test_a_failed_apply_is_retried_and_never_double_billed(monkeypatch):
    from mail_ingest import apply
    e = _example("cc_invite", files=True)
    _world(e)
    mid = _deliver(e)
    real = apply.apply
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("disk hiccup")
        return real(*a, **k)
    monkeypatch.setattr(apply, "apply", flaky)
    assert pipeline.process(mid)["state"] == "failed"
    pipeline.resume()
    assert pipeline.status(mid)["state"] == "filed"
    assert len(_reads()) == 1
    assert len([p for p in store.list_projects() if (p.get("from_inbox") or {}).get("message_id") == mid]) == 1


def test_a_message_that_keeps_failing_is_asked_not_lost(monkeypatch):
    from mail_ingest import apply
    e = _example("smartbid_invite", files=True)
    _world(e)
    mid = _deliver(e)
    monkeypatch.setattr(apply, "apply", lambda *a, **k: (_ for _ in ()).throw(OSError("still broken")))
    pipeline.process(mid)
    for _ in range(pipeline.MAX_ATTEMPTS + 2):
        pipeline.resume()
    assert pipeline.status(mid)["state"] == "asked"
    assert len(_reads()) == 1


def test_without_the_paid_feature_nothing_is_read_or_billed_and_it_is_read_once_added(monkeypatch, paid):
    e = _example("procore_invite", files=True)
    _world(e)
    mid = _deliver(e)
    paid()                                                       # the company removes job-mail ingestion
    with pytest.raises(kentucky_ai.PaidFeatureLocked):
        pipeline.process(mid)
    assert pipeline.status(mid)["state"] == "pending" and _reads() == []
    assert pipeline.resume() == 0
    paid("mail_ingestion")
    pipeline.resume()
    assert pipeline.status(mid)["state"] == "filed" and len(_reads()) == 1


def test_an_unbilled_read_is_billed_on_the_next_pass(monkeypatch):
    e = _example("pipeline_invite", files=True)
    _world(e)
    mid = _deliver(e)
    real = kentucky_ai.record_usage
    monkeypatch.setattr(kentucky_ai, "record_usage", lambda *a, **k: False)   # the usage ledger could not be written
    pipeline.process(mid)
    assert pipeline.status(mid)["billed"] == 0 and _reads() == []
    monkeypatch.setattr(kentucky_ai, "record_usage", real)
    pipeline.resume()
    assert pipeline.status(mid)["billed"] == 1 and len(_reads()) == 1
    pipeline.resume()
    assert len(_reads()) == 1


def test_the_ledger_survives_a_restart(monkeypatch):
    """A new process (fresh module state) finds what was waiting and reads it."""
    e = _example("bidnet_invite", files=True)
    _world(e)
    mid = _deliver(e)
    import importlib
    importlib.reload(pipeline)
    monkeypatch.setattr(pipeline, "_llm", lambda: None)
    assert pipeline.status(mid)["state"] == "pending"
    pipeline.resume()
    assert pipeline.status(mid)["state"] == "filed"


def test_with_auto_import_off_an_invite_is_asked_and_other_mail_is_still_filed():
    from unittest import mock
    import inbox_actions
    with mock.patch.object(inbox_actions, "auto_import_on", lambda: False):
        e = _example("bc_invite", files=True)
        _world(e)
        before = len(store.list_projects())
        st = pipeline.process(_deliver(e))
        assert st["state"] == "asked" and st["decision"]["job"] == "new" and len(store.list_projects()) == before
        e2 = next(x for x in generator.generate("dev") if x["scenario"] == "addendum" and x["msg"]["in_reply_to"])
        ids = _world(e2)
        assert pipeline.process(_deliver(e2, pid="g2"))["state"] == "filed"


# ── the model read (only for messages that would be asked about) ───────────

def test_the_model_read_goes_through_the_gateway_and_is_checked(monkeypatch):
    import httpx
    from mail_ingest import llm_read, text
    calls = []

    def call(feature, method, path, **kw):
        calls.append((feature, method, path, kw["json_body"]["model"]))
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({
            "kind": "bid_invite", "job": "p-unknown", "confidence": 0.95, "project_name": "Invented Tower",
            "gc_company": "Riverside Builders", "contact": {"email": "pm@riverside.test"}})}}]})
    monkeypatch.setattr(kentucky_ai, "call", call)
    v = text.build(subject="ITB Riverside Clinic", sender="PM <pm@riverside.test>",
                   text="Riverside Builders invites you to bid Riverside Clinic.")
    r = llm_read.read(v, [{"id": "p1", "name": "Riverside Clinic"}])
    assert calls[0][:3] == ("hosted_models", "POST", "/v1/chat/completions")   # the company's models: mail ingestion is free
    assert r["job"] is None                                   # not one of the jobs it was shown
    assert r["fields"]["project_name"] is None                # not in the message: dropped
    assert r["fields"]["gc_company"] == "Riverside Builders" and r["fields"]["contact"]["email"] == "pm@riverside.test"


def test_a_failing_model_leaves_the_question_standing(monkeypatch):
    from mail_ingest import decide as dec, text
    v = text.build(subject="Scan", sender="pm@gc.test", text="See attached.",
                   attachments=[text.Attachment("scan0001.pdf", "application/pdf", "", scanned=True)])
    def boom(system, user):
        raise kentucky_ai.PaidServiceError("Kentucky AI answered 503")
    d = dec.decide(v, [], llm=boom)
    assert d.ask


def test_the_billed_read_carries_the_message_id_and_attachment_count():
    e = _example("attachment_invite")
    _world(e)
    mid = _deliver(e)
    pipeline.process(mid)
    (ev,) = _reads()
    assert ev["message_id"] == e["msg"]["message_id"] and ev["attachments"] == len(e["msg"]["attachments"])
