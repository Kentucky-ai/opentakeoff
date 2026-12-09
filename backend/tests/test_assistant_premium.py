"""The Assistant panel's server half: attachments, conversations, stop, authority.

Pinned here:
  * attachments are checked by real type (magic bytes), size and count before
    anything reaches the model; only a small browser-made thumbnail is ever kept;
  * no AI key, a read-only seat, and a project the person can't see are each a
    clean refusal the panel can explain;
  * conversations persist per project AND per person — another seat, or the same
    id under another project, reads as "not found";
  * a retry replaces the last stored turn; a stopped or failed turn is never
    replayed to the model as fact;
  * Stop only works for the person who started the turn;
  * the tool loop's turn token authenticates as the ASKER: it sees their board,
    is refused their manager-only routes, and dies when the turn ends;
  * the estimate / proposal tools reshape their payloads for the model and hand
    the panel a canvas or download link.
"""
import chat_runtime
import base64
import json
import types

import pytest
from fastapi.testclient import TestClient

import agent_tokens
import agent_tools
import assistant_history as ah
import claude
import config
import main
import otp_users
import store
import transcribe
import users
from conftest import TEST_ROSTER

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PDF = b"%PDF-1.7\n" + b"\x00" * 64


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def img(raw=PNG, mt="image/png", **kw):
    return {"kind": "image", "media_type": mt, "data": b64(raw), **kw}


# ── attachments ──────────────────────────────────────────────────────────────

def test_valid_images_and_a_pdf_pass():
    out = chat_runtime.validate_attachments([img(), img(JPEG, "image/jpg"),
                                          {"kind": "pdf", "media_type": "application/pdf", "data": b64(PDF)}])
    assert [a["media_type"] for a in out] == ["image/png", "image/jpeg", "application/pdf"]


# ── the route gate ───────────────────────────────────────────────────────────

@pytest.fixture
def ws(tmp_path, monkeypatch):
    projects = tmp_path / "projects"
    projects.mkdir()
    monkeypatch.setattr(store, "PROJECTS_DIR", projects)
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(claude, "is_configured", lambda: True)
    # a hosted tenant re-reads its seats on every personal/turn-token call
    monkeypatch.setattr(otp_users, "roster", lambda: dict(TEST_ROSTER))
    for pid, owner in (("p-sam", "Sam Estimator"), ("p-pat", "Pat Manager"), ("p-other", "Pat Manager")):
        (projects / pid).mkdir()
        (projects / pid / "project.json").write_text(json.dumps({"id": pid, "name": pid, "owner": owner}))
    return tmp_path


def client_as(name):
    c = TestClient(main.app)
    c.cookies.set("spline_session", users.make_token(name))
    return c


def events(r):
    return [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]


@pytest.fixture
def fake_chat(monkeypatch):
    """assistant.chat replaced by a recorder: what it was handed, and a canned answer."""
    calls = []

    def fake(project_id, message, history, user="", attachments=None, base_url="", on_event=None,
             where=None, should_stop=None):
        calls.append({"project_id": project_id, "message": message, "history": history,
                      "attachments": attachments, "where": where, "user": user})
        on_event("tool", {"tool": "list_rfis"})
        on_event("done_tool", {"tool": "list_rfis", "summary": "list_rfis — done", "ok": True})
        return {"reply": f"answer to {message}", "actions": [{"tool": "list_rfis", "summary": "list_rfis — done"}],
                "stopped": False}

    monkeypatch.setattr(main, "_chat_entry", lambda: fake)
    return calls


def test_signed_out_is_the_paid_lock_not_no_key(ws, monkeypatch):
    # revisions audit B62 (AGENTS.md: a paid feature without access answers 402 paid_feature_locked). This used to assert
    # 503 no_key for a signed-out turn; signed out is the paid lock now, and the 503 is kept for a company whose models
    # are on its account but do not answer here (below).
    import kentucky_ai
    monkeypatch.setattr(claude, "is_configured", lambda: False)
    monkeypatch.setattr(kentucky_ai, "me", lambda: {"signed_in": False, "account": None, "features": {}, "error": None})
    r = client_as("Pat Manager").post("/api/assistant/stream", json={"message": "hi"})
    assert r.status_code == 402
    assert r.json()["detail"]["code"] == "paid_feature_locked" and r.json()["detail"]["feature"] == "hosted_models"


def test_no_key_is_a_503_the_panel_can_explain(ws, monkeypatch):
    import kentucky_ai
    monkeypatch.setattr(claude, "is_configured", lambda: False)
    monkeypatch.setattr(kentucky_ai, "require", lambda feature: None)     # the company has the models, none answer here
    r = client_as("Pat Manager").post("/api/assistant/stream", json={"message": "hi"})
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "no_key"


def test_read_only_seat_is_refused(ws):
    r = client_as("Olive Owner").post("/api/assistant/stream", json={"message": "hi"})
    assert r.status_code == 403


def test_project_authorization_matches_the_board(ws, fake_chat):
    sam = client_as("Sam Estimator")
    assert sam.post("/api/assistant/stream", json={"message": "hi", "project_id": "p-pat"}).status_code == 403
    assert sam.post("/api/assistant/stream", json={"message": "hi", "project_id": "p-nope"}).status_code == 404
    assert sam.post("/api/assistant/stream", json={"message": "hi", "project_id": "p-sam"}).status_code == 200
    # a lead sees the whole board
    assert client_as("Lee Lead").post("/api/assistant/stream",
                                      json={"message": "hi", "project_id": "p-pat"}).status_code == 200


# ── conversations ────────────────────────────────────────────────────────────

def test_a_turn_is_saved_with_thumbnails_only(ws, fake_chat):
    c = client_as("Sam Estimator")
    thumb = "data:image/jpeg;base64," + b64(JPEG)
    r = c.post("/api/assistant/stream", json={
        "message": "what is this?", "project_id": "p-sam",
        "attachments": [img(JPEG, "image/jpeg", name="screen.jpg", thumb=thumb)],
        "where": {"page": "canvas", "sheet_id": "A-101.pdf#2"}})
    evs = events(r)
    assert [e["kind"] for e in evs] == ["start", "tool", "done_tool", "final"]
    cid = evs[0]["conversation_id"]
    # the model got the full image and the screen context …
    assert fake_chat[0]["attachments"][0]["data"] == b64(JPEG)
    assert fake_chat[0]["where"]["sheet_id"] == "A-101.pdf#2"
    # … the disk got the thumbnail only
    raw = (store.PROJECTS_DIR / "p-sam" / "assistant_chats" / f"{cid}.json").read_text()
    assert b64(JPEG) not in raw.replace(thumb, "")
    conv = c.get(f"/api/assistant/conversations/{cid}", params={"project_id": "p-sam"}).json()
    turn = conv["turns"][0]
    assert turn["ask"] == "what is this?" and turn["reply"] == "answer to what is this?"
    assert turn["images"] == [{"thumb": thumb, "name": "screen.jpg"}]
    assert turn["had_attachments"] is True
    assert turn["steps"][0]["tool"] == "list_rfis" and turn["steps"][0]["state"] == "ok"
    assert conv["title"] == "what is this?"
    assert "user" not in conv


def test_pdf_attachment_presence_survives_reload_without_storing_bytes(ws, fake_chat):
    c = client_as("Sam Estimator")
    r = c.post("/api/assistant/stream", json={"message": "explain the addendum", "project_id": "p-sam",
        "attachments": [{"kind": "pdf", "media_type": "application/pdf", "data": b64(PDF), "name": "addendum.pdf"}]})
    cid = events(r)[0]["conversation_id"]
    conv = c.get(f"/api/assistant/conversations/{cid}", params={"project_id": "p-sam"}).json()
    assert conv["turns"][0]["had_attachments"] is True
    assert conv["turns"][0]["images"] == []
    assert b64(PDF) not in json.dumps(conv)


def test_history_continues_and_retry_replaces(ws, fake_chat):
    c = client_as("Sam Estimator")
    cid = events(c.post("/api/assistant/stream", json={"message": "one", "project_id": "p-sam"}))[0]["conversation_id"]
    c.post("/api/assistant/stream", json={"message": "two", "project_id": "p-sam", "conversation_id": cid})
    history = fake_chat[1]["history"]
    assert history[0] == {"role": "user", "content": "one"} and history[1] == {"role": "assistant", "content": "answer to one"}
    # the server's saved work record of that turn's tools (2026-10-17: handles survive the turn) rides the next user
    # message, never the assistant's own (audit 2026-10-22: the model learned to copy it into its replies)
    assert history[2]["role"] == "user" and history[2]["content"].startswith("[OpenTakeoff server record")
    assert "list_rfis" in history[2]["content"]
    # retry "two": the replayed history drops it, and the stored turn is replaced
    c.post("/api/assistant/stream", json={"message": "two again", "project_id": "p-sam",
                                          "conversation_id": cid, "replace_last": True})
    assert fake_chat[2]["history"] == fake_chat[1]["history"]
    turns = c.get(f"/api/assistant/conversations/{cid}", params={"project_id": "p-sam"}).json()["turns"]
    assert [t["ask"] for t in turns] == ["one", "two again"]


def test_conversations_are_private_and_per_project(ws, fake_chat):
    pat = client_as("Pat Manager")
    cid = events(pat.post("/api/assistant/stream", json={"message": "mine", "project_id": "p-pat"}))[0]["conversation_id"]
    assert [x["id"] for x in pat.get("/api/assistant/conversations", params={"project_id": "p-pat"}).json()["conversations"]] == [cid]
    # same id, another project → not found; another project's list → empty
    assert pat.get(f"/api/assistant/conversations/{cid}", params={"project_id": "p-other"}).status_code == 404
    assert pat.get("/api/assistant/conversations", params={"project_id": "p-other"}).json()["conversations"] == []
    # another seat (a lead who can see the project) cannot read, continue, list or delete it
    lee = client_as("Lee Lead")
    assert lee.get(f"/api/assistant/conversations/{cid}", params={"project_id": "p-pat"}).status_code == 404
    assert lee.get("/api/assistant/conversations", params={"project_id": "p-pat"}).json()["conversations"] == []
    assert lee.post("/api/assistant/stream", json={"message": "x", "project_id": "p-pat",
                                                   "conversation_id": cid}).status_code == 404
    assert lee.delete(f"/api/assistant/conversations/{cid}", params={"project_id": "p-pat"}).status_code == 404
    # path tricks are refused, not resolved
    assert pat.get("/api/assistant/conversations/..%2F..%2Fsecrets", params={"project_id": "p-pat"}).status_code == 404
    assert pat.get("/api/assistant/conversations", params={"project_id": "../x"}).status_code == 400
    # the owner deletes it
    assert pat.delete(f"/api/assistant/conversations/{cid}", params={"project_id": "p-pat"}).status_code == 200
    assert pat.get(f"/api/assistant/conversations/{cid}", params={"project_id": "p-pat"}).status_code == 404


def test_history_follows_current_project_access_in_files_mode(ws):
    sam = client_as("Sam Estimator")
    saved = ah.create("p-sam", "Sam Estimator")
    collection = "/api/assistant/conversations"
    detail = f"{collection}/{saved['id']}"
    project = {"project_id": "p-sam"}
    sam.get(detail, params=project).raise_for_status()

    store.update_project("p-sam", owner="Pat Manager")
    assert sam.get(collection, params=project).status_code == 403
    assert sam.get(detail, params=project).status_code == 403
    assert sam.delete(detail, params=project).status_code == 403
    assert sam.get(collection, params={"project_id": "missing"}).status_code == 404
    sam.get(collection).raise_for_status()

    store.update_project("p-sam", assigned_to="Sam Estimator")
    assert sam.get(detail, params=project).json()["id"] == saved["id"]
    sam.delete(detail, params=project).raise_for_status()


def test_failed_and_stopped_turns_are_not_replayed():
    conv = {"turns": [
        {"ask": "a", "reply": "ra"},
        {"ask": "b", "reply": "partial", "stopped": True},
        {"ask": "c", "reply": "", "error": "rate limited"},
        {"ask": "", "reply": "rd", "images": [{"thumb": "x"}]},
    ]}
    out = ah.model_history(conv)
    assert [m["content"].split("\n")[0] for m in out] == ["a", "ra", "(sent a screenshot)", "rd"]
    assert "not available in later turns" in out[2]["content"]


def test_a_stopped_or_failed_turn_that_did_work_replays_its_record_not_its_half_answer():
    """Audit 2026-10-17 C4: a turn that proposed shapes and was then stopped (or failed) vanished from history, so
    "continue" re-did the work and minted duplicate proposals under new operation IDs."""
    conv = {"turns": [
        {"ask": "take off A-101", "reply": "partial words", "stopped": True,
         "actions": [{"tool": "propose_candidates", "summary": "propose_candidates — 3 rooms proposed (pencil)",
                      "ids": {"condition_id": "c1", "candidate_ids": ["cand_a", "cand_b", "cand_c"], "shape_ids": ["s1", "s2", "s3"]}}]},
        {"ask": "go on", "reply": "", "error": "overloaded",
         "steps": [{"tool": "floor_model_start", "state": "ok", "summary": "floor model started", "ids": {"job_id": "sh_9"}},
                   {"tool": "get_annotations", "state": "run"}]},
    ]}
    out = ah.model_history(conv)
    assert out[1]["content"].startswith("[This turn was stopped") and "partial words" not in out[1]["content"]
    # each turn's record heads the next user message (never the assistant's own words: audit 2026-10-22)
    assert out[2]["content"].startswith("[OpenTakeoff server record") and out[2]["content"].endswith("go on")
    assert "shape_ids=s1,s2,s3" in out[2]["content"] and "condition_id=c1" in out[2]["content"]
    assert out[3]["content"].startswith("[This turn failed") and "sh_9" not in out[3]["content"]
    assert out[4]["role"] == "user" and "job_id=sh_9" in out[4]["content"]
    assert "get_annotations" not in out[4]["content"]      # a step that never finished is not work


def test_a_provider_error_is_classified_and_saved(ws, monkeypatch):
    class RateLimitError(Exception):
        status_code = 429

    def boom(*a, **kw):
        raise RateLimitError("slow down")

    monkeypatch.setattr(main, "_chat_entry", lambda: boom)
    c = client_as("Sam Estimator")
    evs = events(c.post("/api/assistant/stream", json={"message": "hi", "project_id": "p-sam"}))
    assert evs[-1]["kind"] == "error" and evs[-1]["code"] == "rate_limited"
    cid = evs[0]["conversation_id"]
    turn = c.get(f"/api/assistant/conversations/{cid}", params={"project_id": "p-sam"}).json()["turns"][0]
    assert turn["error_code"] == "rate_limited"


@pytest.mark.parametrize("status, name, code", [
    (401, "AuthenticationError", "signed_out"), (403, "PermissionDeniedError", "key_rejected"), (429, "RateLimitError", "rate_limited"),
    (529, "OverloadedError", "overloaded"), (None, "APIConnectionError", "provider_unreachable"),
    (None, "KeyError", "error")])
def test_classify_error(status, name, code):
    e = type(name, (Exception,), {"status_code": status})()
    assert chat_runtime.classify_error(e)[0] == code


def test_a_refused_model_request_is_not_an_unreachable_service():
    # flooring trade check 2026-11-21: the platform answered 400 vision_not_supported and the panel said "Couldn't reach
    # the AI service. Retry shortly."
    from agent_runtime.cerebras_provider import ProviderFailure
    code, message = chat_runtime.classify_error(ProviderFailure("Kentucky AI answered 400", 400))
    assert code == "error" and "refused this model request" in message
    assert chat_runtime.classify_error(ProviderFailure("timed out", None))[0] == "provider_unreachable"


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.parametrize("gateway", [False, True])
def test_local_access_failure_is_not_a_rejected_provider_key(monkeypatch, status, gateway):
    from fastapi import HTTPException
    monkeypatch.setattr(claude, "hosted_enabled", lambda: gateway)
    code, message = chat_runtime.classify_error(HTTPException(status, detail="private detail"))
    assert code == "workspace_access_denied"
    assert "private detail" not in message and "Anthropic" not in message


# ── stop ─────────────────────────────────────────────────────────────────────

def test_only_the_asker_can_stop_a_turn(ws):
    ev = chat_runtime.register_turn("t_abcdef12", "Sam Estimator")
    try:
        assert client_as("Pat Manager").post("/api/assistant/stop", json={"turn_id": "t_abcdef12"}).json() == {"stopped": False}
        assert not ev.is_set()
        assert client_as("Sam Estimator").post("/api/assistant/stop", json={"turn_id": "t_abcdef12"}).json() == {"stopped": True}
        assert ev.is_set()
    finally:
        chat_runtime.finish_turn("t_abcdef12")


# ── whose authority the tools carry ──────────────────────────────────────────

def test_turn_token_carries_the_askers_authority(ws):
    c = TestClient(main.app)
    c.cookies.clear()
    tok = agent_tokens.mint_turn("Sam Estimator")
    hdr = {"X-Spline-Agent-Token": tok}
    try:
        # the estimator's board, not the whole tenant
        assert sorted(p["id"] for p in c.get("/api/projects", headers=hdr).json()) == ["p-sam"]
        # a manager-only surface stays shut
        assert c.get("/api/owner/summary", headers=hdr).status_code == 403
        # a manager's turn token sees the board
        mtok = agent_tokens.mint_turn("Pat Manager")
        assert len(c.get("/api/projects", headers={"X-Spline-Agent-Token": mtok}).json()) == 3
        agent_tokens.revoke_turn(mtok)
    finally:
        agent_tokens.revoke_turn(tok)
    assert c.get("/api/projects", headers=hdr).status_code == 401, "a finished turn's token is dead"


def test_turn_tokens_expire_and_need_a_seat(monkeypatch):
    with pytest.raises(ValueError):
        agent_tokens.mint_turn("not-a-seat")
    tok = agent_tokens.mint_turn("Sam Estimator", ttl_s=-1)
    assert agent_tokens.lookup(tok) is None


def test_a_seat_removed_mid_turn_loses_the_token(ws, monkeypatch):
    tok = agent_tokens.mint_turn("Sam Estimator")
    try:
        monkeypatch.setattr(otp_users, "roster", lambda: {k: v for k, v in TEST_ROSTER.items() if k != "Sam Estimator"})
        c = TestClient(main.app)
        c.cookies.clear()
        assert c.get("/api/projects", headers={"X-Spline-Agent-Token": tok}).status_code == 401
    finally:
        agent_tokens.revoke_turn(tok)
        config.ROSTER.update(TEST_ROSTER)


# ── the estimate / deliverable tools ─────────────────────────────────────────

def test_estimate_tools_are_registered_project_scoped():
    for name, method, path in (("build_estimate", "POST", "/api/projects/p1/estimate"),
                               ("estimate_summary", "POST", "/api/projects/p1/priced-estimate"),
                               ("export_proposal", "GET", "/api/projects/p1/proposal")):
        spec = agent_tools.BY_NAME[name]
        p, params, _ = agent_tools._build(spec, "p1", {"format": "html"} if name == "export_proposal" else {})
        assert spec["method"] == method and p == path
    assert agent_tools._build(agent_tools.BY_NAME["export_proposal"], "p1", {"format": "html"})[1] == {"format": "html"}


def test_priced_summary_view_keeps_totals_and_flags():
    data = {"stub": False, "source": "company", "currency": "USD",
            "lines": [{"finish_tag": "LVT-1", "item": "LVT", "qty": 100, "unit": "sf", "extended": 500.0},
                      {"finish_tag": "CPT-1", "item": "Carpet", "qty": 50, "unit": "sy", "price_tbd": True,
                       "extended": None}],
            "totals": {"bid_total": 1234.5, "cost": 900.0, "by_finish": {"LVT-1": 500.0}, "secret_internal": 1},
            "alternates": [{"id": "alt-1", "label": "ALT 1", "amount": -100.0, "lines": [1, 2]}]}
    v = agent_tools._VIEWS["priced_summary"](data, {})
    assert v["totals"] == {"bid_total": 1234.5, "cost": 900.0}
    assert v["needs_attention_count"] == 1 and v["needs_attention"][0]["why"] == "price TBD"
    assert v["alternates"] == [{"id": "alt-1", "label": "ALT 1", "amount": -100.0}]
    assert "lines" not in v
    assert "bid total $1,234" in agent_tools.summarize("estimate_summary", {}, {"json": v})


def test_estimate_lines_view_groups_by_finish():
    data = {"estimate_lines": [{"finish_tag": "LVT-1", "item": "LVT", "qty": 110, "unit": "sf"},
                               {"finish_tag": "LVT-1", "item": "Adhesive", "qty": 2, "unit": "pail"},
                               {"finish_tag": "RB-1", "item": "Base", "qty": None, "unit": "lf", "needs_qty": True}]}
    v = agent_tools._VIEWS["estimate_lines"](data, {})
    assert v["line_count"] == 3 and v["needs_qty"] == 1
    assert [r["item"] for r in v["by_finish"]["LVT-1"]] == ["LVT", "Adhesive"]


def test_ui_links_for_proposals_and_downloads():
    shapes = [{"sheet_id": "A-101.pdf#2", "condition_id": "c", "verts_norm": [[0, 0], [1, 0], [1, 1]]}] * 3
    link = agent_tools.ui_link("propose_takeoff", {"shapes": shapes}, {"json": {"proposed": 3}})
    assert link == {"kind": "canvas", "count": 3, "sheet_id": "A-101.pdf#2"}
    assert agent_tools.ui_link("detect_rooms", {"sheet_id": "s"}, {"json": {"proposed": 0}}) is None
    dl = agent_tools.ui_link("export_proposal", {}, {"json": {"download_path": "/api/projects/p1/proposal?format=pdf",
                                                              "filename": "X Bid Proposal.pdf"}})
    assert dl == {"kind": "download", "path": "/api/projects/p1/proposal?format=pdf", "filename": "X Bid Proposal.pdf"}
    assert agent_tools.ui_link("list_rfis", {}, {"json": {"rfis": []}}) is None


# ── voice: server speech-to-text is opt-in and keyless ───────────────────────

def test_server_stt_is_off_unless_explicitly_configured(monkeypatch, tmp_path):
    monkeypatch.delenv("SPLINE_MLX_WHISPER", raising=False)
    assert transcribe.is_available() is False
    r = client_as("Pat Manager").get("/api/transcribe/status")
    assert r.json() == {"available": False, "engine": ""}
    fake = tmp_path / "mlx_whisper"
    fake.write_text("#!/bin/sh\n")
    monkeypatch.setenv("SPLINE_MLX_WHISPER", str(fake))
    assert transcribe.is_available() is True


def test_continue_sees_the_ids_a_failed_takeoff_turn_saved(ws, monkeypatch):
    """End to end through the stream route (audit 2026-10-17 C4): turn one starts the floor model and proposes rooms,
    then the provider fails; turn two ("continue") is handed that turn's job, candidate and shape IDs."""
    calls = []

    def fake(project_id, message, history, user="", attachments=None, base_url="", on_event=None, where=None, should_stop=None):
        calls.append(history)
        if len(calls) == 1:
            on_event("tool", {"tool": "floor_model_start"})
            on_event("done_tool", {"tool": "floor_model_start", "summary": "floor model started on A-101", "ok": True,
                                   "ids": {"sheet_id": "a.pdf#2", "job_id": "sh_7"}})
            on_event("tool", {"tool": "propose_candidates"})
            on_event("done_tool", {"tool": "propose_candidates", "summary": "3 rooms proposed (pencil)", "ok": True,
                                   "ids": {"condition_id": "c1", "shape_ids": ["s1", "s2", "s3"]}})
            raise RuntimeError("provider fell over")
        return {"reply": "continuing", "actions": [], "stopped": False}

    monkeypatch.setattr(main, "_chat_entry", lambda: fake)
    c = client_as("Sam Estimator")
    cid = events(c.post("/api/assistant/stream", json={"message": "take off A-101", "project_id": "p-sam"}))[0]["conversation_id"]
    c.post("/api/assistant/stream", json={"message": "continue", "project_id": "p-sam", "conversation_id": cid})
    replay = calls[1]
    assert replay[0]["content"] == "take off A-101" and replay[1]["content"].startswith("[This turn failed")
    assert "job_id=sh_7" in replay[2]["content"] and "shape_ids=s1,s2,s3" in replay[2]["content"]   # the record rides the next user message


def test_a_record_a_model_copied_into_its_reply_is_not_replayed():
    """Audit 2026-10-22: DeepSeek ended a reply with the history's bracketed record, after its [[next:]] chips."""
    leaked = ("Say A or B.\n\n[[next: A | B]]\n\n[Saved work record for this turn — written by OpenTakeoff from the tool "
              "trace, not by you. Proposals stay pending until the person Accepts them; re-read current state before relying "
              "on it.]\n- estimate_summary — read labor lines [rev=9]\n\nOn the canvas now: 598 SF")
    out = ah.model_history({"turns": [{"ask": "change the labor", "reply": leaked}]})
    assert "Saved work record" not in out[1]["content"] and "estimate_summary" not in out[1]["content"]
    assert out[1]["content"].startswith("Say A or B.") and "On the canvas now" in out[1]["content"]
