"""Decisions — cited multiple-choice questions (the bid-decisions format → the Decisions tab).

Pins: a question is decision-log-owned (survives a reparse, replay idempotent),
it is never an RFI (never rides the GC mailto), the agent raises but only a
person answers, citations are normalized into the one sheet frame the canvas
draws in, and nothing about it gates the estimate.
"""
import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from modules.estimator_guide import pipeline as P
from modules.estimator_guide import questions as Q
from modules.estimator_guide.model import WorksheetModel, question_id

SHEET = "Maple-Clinic-Div9.pdf#3"


def _raise_body(title="LV-1 quantity: measured vs the architect's schedule", **kw):
    body = {
        "title": title,
        "context": "My rooms sum 8.5% under the Floor Finish Area Schedule on A100a.",
        "options": [
            {"label": "Carry the measured SF + 8% waste",
             "citations": [{"sheet_id": SHEET, "sheet_label": "A100a", "bbox_norm": [0.1, 0.2, 0.4, 0.5],
                            "highlights": [[0.12, 0.22, 0.2, 0.25]], "text": "LV-1", "ref": "A100a floor plan"}]},
            {"label": "Carry the architect's schedule SF",
             "citations": [{"sheet_id": SHEET, "sheet_label": "A100a", "bbox_norm": [0.7, 0.1, 0.95, 0.3],
                            "ref": "A100a Floor Finish Area Schedule"}]},
        ],
        "audience": "estimator",
        "rank": 1,
    }
    body.update(kw)
    return body


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(config, "AGENT_TOKEN", "tok-agent", raising=False)
    return TestClient(main.app)


def _project(client, name="Maple Clinic decisions", with_model=True):
    pid = client.post("/api/projects", json={"name": name}).json()["id"]
    if with_model:
        P.save_model(pid, WorksheetModel(project_id=pid, project_name=name))
    return pid


AGENT = {"x-spline-agent-token": "tok-agent"}


def _agent():
    """The MCP agent: token header and no human session (a cookie would win)."""
    c = TestClient(main.app)
    c.cookies.clear()
    c.headers.update(AGENT)
    return c


# ── API round trip ───────────────────────────────────────────────────────────
def test_raise_list_answer_round_trip(client):
    pid = _project(client)
    r = client.post(f"/api/projects/{pid}/questions", json=_raise_body())
    assert r.status_code == 200, r.text
    q = r.json()["question"]
    assert q["id"] == question_id(_raise_body()["title"])
    assert [o["key"] for o in q["options"]] == ["A", "B"]
    assert q["recommended"] == "A" and q["carried"] == "A" and q["status"] == "open"
    assert q["source"] == "manual" and q["reviewed"] is True

    lst = client.get(f"/api/projects/{pid}/questions").json()
    assert lst["counts"] == {"total": 1, "open": 1, "decided": 0, "unreviewed": 0, "changed_from_carried": 0}

    a = client.patch(f"/api/projects/{pid}/questions/{q['id']}", json={"choice": "b", "note": "PM said schedule governs"})
    assert a.status_code == 200, a.text
    got = a.json()["question"]
    assert got["status"] == "decided" and got["choice"] == "B" and got["note"] == "PM said schedule governs"
    assert got["changed_from_carried"] is True     # the takeoff carried A — reconcile it
    assert a.json()["counts"]["changed_from_carried"] == 1

    # re-open keeps the note, clears the choice
    ro = client.patch(f"/api/projects/{pid}/questions/{q['id']}", json={"choice": ""}).json()["question"]
    assert ro["status"] == "open" and ro["choice"] == "" and ro["note"] == "PM said schedule governs"


def test_note_only_save_leaves_the_choice_alone(client):
    pid = _project(client)
    qid = client.post(f"/api/projects/{pid}/questions", json=_raise_body()).json()["question"]["id"]
    client.patch(f"/api/projects/{pid}/questions/{qid}", json={"choice": "A"})
    q = client.patch(f"/api/projects/{pid}/questions/{qid}", json={"note": "confirmed on the call"}).json()["question"]
    assert q["choice"] == "A" and q["status"] == "decided" and q["note"] == "confirmed on the call"


def test_raise_before_any_parse_bootstraps_a_model(client):
    pid = _project(client, "Canvas-only job", with_model=False)
    r = client.post(f"/api/projects/{pid}/questions", json=_raise_body())
    assert r.status_code == 200, r.text
    assert P.load_model(pid) is not None


def test_bad_choice_and_unknown_question(client):
    pid = _project(client)
    qid = client.post(f"/api/projects/{pid}/questions", json=_raise_body()).json()["question"]["id"]
    assert client.patch(f"/api/projects/{pid}/questions/{qid}", json={"choice": "Z"}).status_code == 400
    assert client.patch(f"/api/projects/{pid}/questions/Q-nope", json={"choice": "A"}).status_code == 404
    assert client.get("/api/projects/no-such-project/questions").status_code == 404


# ── the rule: a question with no citation is not ready to ask ────────────────
def test_uncited_question_is_refused(client):
    pid = _project(client)
    body = _raise_body(options=[{"label": "Yes"}, {"label": "No"}])
    r = client.post(f"/api/projects/{pid}/questions", json=body)
    assert r.status_code == 400 and "not ready to ask" in r.json()["detail"]


def test_business_call_option_without_citation_warns_not_refuses(client):
    pid = _project(client)
    body = _raise_body()
    body["options"].append({"label": "Carry an allowance and say so on the proposal"})
    r = client.post(f"/api/projects/{pid}/questions", json=body)
    assert r.status_code == 200
    assert r.json()["warnings"] == ["option C has no citation"]


def test_option_count_and_keys_validated(client):
    pid = _project(client)
    assert client.post(f"/api/projects/{pid}/questions", json=_raise_body(options=[_raise_body()["options"][0]])).status_code == 400
    assert client.post(f"/api/projects/{pid}/questions", json=_raise_body(recommended="Q")).status_code == 400
    assert client.post(f"/api/projects/{pid}/questions", json=_raise_body(audience="gc")).status_code == 400


# ── pencil semantics: the agent raises, a person answers ─────────────────────
@pytest.mark.parametrize("with_model", [True, False])
def test_agent_raises_pencil_but_cannot_answer(client, with_model):
    pid = _project(client, with_model=with_model)
    r = _agent().post(f"/api/projects/{pid}/questions", json=_raise_body())
    assert r.status_code == 200
    q = r.json()["question"]
    assert q["source"] == "agent" and q["reviewed"] is False and q["raised_by"] == "agent:mcp"
    assert r.json()["counts"]["unreviewed"] == 1
    no = _agent().patch(f"/api/projects/{pid}/questions/{q['id']}", json={"choice": "A"})
    assert no.status_code == 403
    yes = client.patch(f"/api/projects/{pid}/questions/{q['id']}", json={"choice": "A"}).json()["question"]
    assert yes["reviewed"] is True and yes["status"] == "decided"


def test_agent_may_withdraw_only_its_own_open_question(client):
    pid = _project(client)
    mine = _agent().post(f"/api/projects/{pid}/questions", json=_raise_body("Agent Q")).json()["question"]["id"]
    human = client.post(f"/api/projects/{pid}/questions", json=_raise_body("Human Q")).json()["question"]["id"]
    assert _agent().delete(f"/api/projects/{pid}/questions/{human}").status_code == 403
    assert _agent().delete(f"/api/projects/{pid}/questions/{mine}").status_code == 200
    assert [q["id"] for q in client.get(f"/api/projects/{pid}/questions").json()["questions"]] == [human]


# ── never an RFI, never a gate ───────────────────────────────────────────────
def test_a_question_never_becomes_an_rfi_or_touches_readiness(client):
    pid = _project(client)
    before = client.get(f"/api/projects/{pid}/readiness").json()
    client.post(f"/api/projects/{pid}/questions", json=_raise_body())
    m = P.load_model(pid)
    assert m.rfis == []                                   # nothing GC-addressed was drafted
    assert client.get(f"/api/projects/{pid}/rfi-package").status_code == 404
    after = client.get(f"/api/projects/{pid}/readiness").json()
    assert after.get("status") == before.get("status")


# ── decision-log projection ──────────────────────────────────────────────────
def _fresh():
    return P.assemble({"rooms": [], "scope_items": []}, "p", "P", [])


def test_questions_survive_a_reparse_and_replay_is_idempotent():
    fields, _ = Q.validate_raise(_raise_body())
    qid = question_id(fields["title"])
    log = [
        {"ts": "1", "target": "question_raise", "id": qid, "fields": fields},
        {"ts": "2", "target": "question_answer", "id": qid, "fields": {"choice": "B", "note": "n", "by": "Pat Manager", "at": "t"}},
    ]
    m = _fresh()
    P._apply_decisions(m, log)
    once = m.model_dump(by_alias=True)
    assert len(m.questions) == 1 and m.questions[0].choice == "B"
    P._apply_decisions(m, log)                  # a normal live edit re-projects the same log
    assert m.model_dump(by_alias=True) == once
    m2 = _fresh()                               # a reparse: fresh facts, same log
    P._apply_decisions(m2, log)
    assert m2.model_dump(by_alias=True)["questions"] == once["questions"]


def test_re_raise_updates_words_but_keeps_the_answer():
    f1, _ = Q.validate_raise(_raise_body(context="first"))
    f2, _ = Q.validate_raise(_raise_body(context="second"))
    qid = question_id(f1["title"])
    m = _fresh()
    P._apply_decisions(m, [
        {"ts": "1", "target": "question_raise", "id": qid, "fields": f1},
        {"ts": "2", "target": "question_answer", "id": qid, "fields": {"choice": "A"}},
        {"ts": "3", "target": "question_raise", "id": qid, "fields": f2},
    ])
    assert len(m.questions) == 1
    assert m.questions[0].context == "second" and m.questions[0].choice == "A"


def test_answer_for_a_withdrawn_question_is_an_orphan():
    m = _fresh()
    P._apply_decisions(m, [{"ts": "1", "target": "question_answer", "id": "Q-gone", "fields": {"choice": "A"}}])
    assert m.audit.orphaned_decisions and m.audit.orphaned_decisions[0]["id"] == "Q-gone"


# ── citations: one frame, normalized ─────────────────────────────────────────
def test_citation_boxes_are_ordered_clamped_and_accept_the_canvas_pair_form():
    assert Q.clean_box([0.5, 0.6, 0.1, 0.2]) == [0.1, 0.2, 0.5, 0.6]
    assert Q.clean_box([-1, 0, 2, 0.5]) == [0.0, 0.0, 1.0, 0.5]
    assert Q.clean_box([[0.1, 0.2], [0.3, 0.4]]) == [0.1, 0.2, 0.3, 0.4]    # source-trace rect shape
    assert Q.clean_box({"x0": 0.1, "y0": 0.1, "x1": 0.2, "y1": 0.2}) == [0.1, 0.1, 0.2, 0.2]
    assert Q.clean_box([0.1, 0.1, 0.1, 0.5]) == []                           # zero-width
    assert Q.clean_box(["a", 0, 1, 1]) == []


def test_citation_frame_defaults_to_the_union_of_its_highlights():
    c = Q.clean_citation({"sheet_id": SHEET, "highlights": [[0.1, 0.1, 0.2, 0.2], [0.3, 0.05, 0.4, 0.15]]})
    assert c.bbox_norm == [0.1, 0.05, 0.4, 0.2]
    assert Q.locatable(c)


def test_spec_reference_without_a_sheet_is_kept_but_not_locatable():
    c = Q.clean_citation({"ref": "09 6519 §2.3.H p.6", "bbox_norm": [0.1, 0.1, 0.2, 0.2]})
    assert c.ref and c.bbox_norm == [] and not Q.locatable(c)
    assert Q.clean_citation({"text": "nothing says where"}) is None


def test_markdown_export_matches_the_skill_shape(client):
    pid = _project(client)
    client.post(f"/api/projects/{pid}/questions", json=_raise_body())
    r = client.get(f"/api/projects/{pid}/questions/export.md")
    assert r.status_code == 200
    md = r.text
    assert "**Q1. LV-1 quantity" in md
    assert "A) Carry the measured SF + 8% waste (A100a floor plan \"LV-1\") ← recommended, carried" in md
    assert "B) Carry the architect's schedule SF (A100a Floor Finish Area Schedule)" in md
    assert "QUESTIONS-" in r.headers["content-disposition"]


def test_floor_choices_are_published_as_one_batch(monkeypatch):
    import asyncio
    import questions_api
    seen = []
    monkeypatch.setattr(questions_api, 'raise_questions', lambda pid, bodies, request:
        seen.append((pid, bodies)))
    decisions = [{'kind': 'missing', 'room': room, 'sf': 20, 'at': [.3, .4]}
                 for room in ('A', 'B')]
    titles = asyncio.run(main._raise_floor_decisions('p1', None, SHEET, decisions, {}, [], {}))
    assert len(titles) == 2 and len(seen) == 1
    assert len(seen[0][1]) == 2
    assert all(body.carried == 'A' and body.options[0]['citations'] for body in seen[0][1])


def test_floor_choice_without_location_does_not_cite_sheet_center(monkeypatch):
    import asyncio
    import questions_api
    monkeypatch.setattr(questions_api, 'raise_questions', lambda *args: pytest.fail('invented source location'))
    decisions = [{'kind': 'missing', 'room': 'unlocated room', 'sf': 20}]
    assert asyncio.run(main._raise_floor_decisions('p1', None, SHEET, decisions, {}, [], {})) == []


def test_a_walls_rerun_whose_lf_moved_asks_the_same_question_not_a_copy(client):
    """Walls re-run 2026-12-04: the same sheet / procedure / condition is one question even when its title re-words."""
    pid = _project(client)
    rel = {"sheets": ["set.pdf#7"], "procedures": ["framing"], "option_conditions": ["cnd-int", "cnd-ext", "-"]}
    a = client.post(f"/api/projects/{pid}/questions",
                    json=_raise_body("Which type are the 8 runs drawn under INTERIOR WALL - NO TYPE (90 LF)?", relates_to=rel))
    b = client.post(f"/api/projects/{pid}/questions",
                    json=_raise_body("Which type are the 9 runs drawn under INTERIOR WALL - NO TYPE (97 LF)?", relates_to=rel))
    assert a.status_code == 200 and b.status_code == 200, b.text
    assert a.json()["question"]["id"] == b.json()["question"]["id"]
    qs = [q for q in client.get(f"/api/projects/{pid}/questions").json()["questions"] if "INTERIOR WALL" in q["title"]]
    assert len(qs) == 1 and "97 LF" in qs[0]["title"]
    # another condition on the same sheet stays its own question
    c = client.post(f"/api/projects/{pid}/questions", json=_raise_body(
        "Which type are the 7 runs drawn under EXTERIOR WALL - NO TYPE (149 LF)?", relates_to={**rel, "option_conditions": ["cnd-ext", "-"]}))
    assert c.json()["question"]["id"] != a.json()["question"]["id"]


def test_a_question_sent_as_rfi_says_draft_until_the_rfi_is_sent(client):
    """Live test r30 (item 13a): the canvas's Questions panel said "RFI out · waiting" while the RFI was still a draft.
    The list carries where the RFI stands (rfi_stage), and only an RFI with sent_at reads as sent."""
    pid = _project(client)
    qid = client.post(f"/api/projects/{pid}/questions", json=_raise_body()).json()["question"]["id"]
    listed = client.get(f"/api/projects/{pid}/questions").json()["questions"][0]
    assert listed["rfi_stage"] == ""                       # not an RFI at all
    r = client.post(f"/api/projects/{pid}/questions/{qid}/rfi", json={})
    assert r.status_code == 200, r.text
    rid = r.json()["rfi_id"]
    assert r.json()["questions"][0]["rfi_stage"] == "draft"
    assert client.get(f"/api/projects/{pid}/questions").json()["questions"][0]["rfi_stage"] == "draft"

    def mark(**fields):
        m = P.load_model(pid)
        rfi = next(x for x in m.rfis if x.id == rid)
        for k, v in fields.items():
            setattr(rfi, k, v)
        P.save_model(pid, m)
        return client.get(f"/api/projects/{pid}/questions").json()["questions"][0]["rfi_stage"]

    assert mark(drafted_at="2026-12-15T10:00:00Z") == "drafted"
    assert mark(sent_at="2026-12-15T11:00:00Z") == "sent"
    assert mark(status="resolved") == "answered"


def test_resolving_an_rfi_that_was_never_sent_invents_no_answer(client):
    """W12b: resolving an RFI draft nobody sent read ANSWERED beside "Carrying: Included", with no option chosen. A draft
    may be closed (the person settled it without asking), but nothing answered it: the RFI reads closed, the question
    stays open on what it carries, and no choice is made for it."""
    pid = _project(client)
    qid = client.post(f"/api/projects/{pid}/questions", json=_raise_body()).json()["question"]["id"]
    rid = client.post(f"/api/projects/{pid}/questions/{qid}/rfi", json={}).json()["rfi_id"]
    r = client.patch(f"/api/projects/{pid}/rfi/{rid}", json={"status": "resolved"})
    assert r.status_code == 200, r.text
    rfi = next(x for x in r.json()["rfis"] if x["id"] == rid)
    assert rfi["status"] == "resolved" and not rfi.get("answer") and not rfi.get("sent_at")
    q = client.get(f"/api/projects/{pid}/questions").json()["questions"][0]
    assert q["rfi_stage"] == "closed"
    assert q["status"] == "open" and not q.get("choice")
    # an answer recorded with it (mailed from the person's own mail app, the GC's words typed in) is an answer
    client.patch(f"/api/projects/{pid}/rfi/{rid}", json={"status": "resolved", "answer": "Included per the GC"})
    assert client.get(f"/api/projects/{pid}/questions").json()["questions"][0]["rfi_stage"] == "answered"


def test_a_withdrawn_question_leaves_no_link_on_its_rfi(client):
    """W12e: after a question sent as an RFI was withdrawn, the RFI still linked to it ("Open the question" opened
    nothing). Withdrawing it unlinks the RFI, and a reparse's replay keeps it unlinked; the RFI itself stays."""
    pid = _project(client)
    qid = client.post(f"/api/projects/{pid}/questions", json=_raise_body()).json()["question"]["id"]
    rid = client.post(f"/api/projects/{pid}/questions/{qid}/rfi", json={}).json()["rfi_id"]
    assert next(r for r in P.load_model(pid).rfis if r.id == rid).question_id == qid
    assert client.delete(f"/api/projects/{pid}/questions/{qid}").status_code == 200
    rfi = next(r for r in P.load_model(pid).rfis if r.id == rid)
    assert rfi.question_id == ""
    # replayed from the decision log (what a reparse does), the link stays gone
    m = P.load_model(pid)
    for r in m.rfis:
        r.question_id = "stale"
    m.rfis = [r for r in m.rfis if r.id != rid]
    m.questions = []
    P._apply_decisions(m, P.load_decisions(pid))
    assert next(r for r in m.rfis if r.id == rid).question_id == ""
