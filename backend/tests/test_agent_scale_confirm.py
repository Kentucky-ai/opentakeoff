"""An agent can confirm a scale (founder, 2026-11-28: send_takeoff_to_estimate needs a confirmed scale, and the person's
own agent could never give one). It is recorded as the AGENT's confirmation — actor "agent", via "mcp/agent" — so the
canvas and the audit trail show who did it; a scale a person confirmed is never replaced by an agent; the person can
change it any time; and nothing starts or spreads from an agent's confirmation."""
import pytest
from fastapi.testclient import TestClient

import main
from test_agent_shapes import HDR, _read_doc, ws  # noqa: F401  (fixture)

Q = '1/4" = 1\'-0"'
E = '1/8" = 1\'-0"'
CONFIRM = "/api/projects/p1/canvas/confirm-scale"
SET = "/api/projects/p1/canvas/agent-scale"


@pytest.fixture(autouse=True)
def _plan_pdf(request):
    """The sheets these tests scale are pages of a real document (set_scale 404s a sheet that is not: QA)."""
    if "ws" in request.fixturenames:
        import io
        import pypdf
        w = pypdf.PdfWriter()
        for _ in range(20):
            w.add_blank_page(width=612, height=792)
        buf = io.BytesIO()
        w.write(buf)
        src = request.getfixturevalue("ws")[1] / "p1" / "source"
        src.mkdir(exist_ok=True)
        (src / "plan.pdf").write_bytes(buf.getvalue())


def _agent_confirm(client, sheet, label):
    """An agent's way in: set_scale confirm:true (the agent allow-list has agent-scale, not the person's confirm-scale).
    These blank test pages print no scale the server can read: the agent says it read the note on the sheet image."""
    return client.post(SET, json={"sheet_id": sheet, "label": label, "confirm": True, "seen_printed": True}, headers=HDR)


def _entry(root, sheet):
    return next(s for s in _read_doc(root)["sheets"] if s["sheet_id"] == sheet)


def test_an_agent_confirms_a_scale_and_the_record_says_it_was_the_agent(ws, monkeypatch):  # noqa: F811
    client, root = ws
    import floor_auto
    started = []
    monkeypatch.setattr(floor_auto, "on_scale_confirmed", lambda pid, sheets: started.append(sheets))
    r = _agent_confirm(client, "plan.pdf#3", Q)
    assert r.status_code == 200, r.text
    assert r.json()["confirmed"] is True and r.json()["confirmed_by"] == "agent"
    origin = _entry(root, "plan.pdf#3")["scale_origin"]
    assert origin["confirmed"] is True and origin["actor"] == "agent" and origin["via"] == "mcp/agent"
    assert origin["confirmed_by"] == "agent" and origin["ts"] and origin["selected_label"] == Q
    assert _entry(root, "plan.pdf#3")["units_per_px"] == 1 / 36
    assert started == [], "an agent's confirmation starts no automatic floor takeoff"


def test_set_scale_with_confirm_true_is_the_same_confirmation(ws):  # noqa: F811
    client, root = ws
    r = client.post(SET, json={"sheet_id": "plan.pdf#4", "label": E, "confirm": True, "seen_printed": True}, headers=HDR)
    assert r.status_code == 200, r.text
    assert r.json()["confirmed"] is True and r.json()["confirmed_by"] == "agent"
    assert (_entry(root, "plan.pdf#4")["scale_origin"]["via"], _entry(root, "plan.pdf#4")["scale_origin"]["actor"]) == ("mcp/agent", "agent")
    # without confirm the scale still waits for the person
    r = client.post(SET, json={"sheet_id": "plan.pdf#5", "label": E}, headers=HDR)
    assert r.json()["confirmed"] is False and _entry(root, "plan.pdf#5")["scale_origin"]["confirmed"] is False


def test_a_scale_a_person_confirmed_is_never_replaced_by_an_agent(ws):  # noqa: F811
    client, root = ws
    person = TestClient(main.app)
    assert person.post(CONFIRM, json={"sheet_id": "plan.pdf#3", "label": Q}).status_code == 200
    before = _entry(root, "plan.pdf#3")
    for url, body in ((SET, {"sheet_id": "plan.pdf#3", "label": E, "confirm": True}), (SET, {"sheet_id": "plan.pdf#3", "label": E})):
        r = client.post(url, json=body, headers=HDR)
        assert r.status_code == 200 and r.json()["kept"] is True and r.json()["units_per_px"] == 1 / 36, (url, body, r.text)
    assert _entry(root, "plan.pdf#3") == before and before["scale_origin"]["via"] == "chat"


def test_an_agent_may_correct_its_own_unconfirmed_or_confirmed_scale_and_the_person_overrides_it(ws):  # noqa: F811
    client, root = ws
    client.post(SET, json={"sheet_id": "plan.pdf#6", "label": E}, headers=HDR)                       # unconfirmed
    assert _agent_confirm(client, "plan.pdf#6", Q).json()["confirmed"] is True
    assert _entry(root, "plan.pdf#6")["units_per_px"] == 1 / 36
    again = client.post(SET, json={"sheet_id": "plan.pdf#6", "label": E}, headers=HDR).json()        # its own confirmed one
    assert again["confirmed"] is False and _entry(root, "plan.pdf#6")["units_per_px"] == 1 / 18
    _agent_confirm(client, "plan.pdf#6", E)
    person = TestClient(main.app)
    r = person.post(CONFIRM, json={"sheet_id": "plan.pdf#6", "label": Q})                              # the person's click wins
    assert r.status_code == 200
    origin = _entry(root, "plan.pdf#6")["scale_origin"]
    assert origin["via"] == "chat" and origin["actor"] != "agent" and _entry(root, "plan.pdf#6")["units_per_px"] == 1 / 36


def test_an_agent_confirmation_does_not_spread_to_other_sheets(ws, monkeypatch):  # noqa: F811
    client, root = ws
    import plan_index
    called = []
    monkeypatch.setattr(main, "_same_scale_sheets", lambda *a, **k: called.append(a) or ["plan.pdf#9"])
    r = _agent_confirm(client, "plan.pdf#7", Q)
    assert r.status_code == 200 and "also_confirmed" not in r.json() and not called
    assert not any(s["sheet_id"] == "plan.pdf#9" for s in _read_doc(root)["sheets"])


def test_an_unknown_scale_label_is_still_refused(ws):  # noqa: F811
    client, _ = ws
    assert client.post(SET, json={"sheet_id": "plan.pdf#3", "label": "1:49", "confirm": True}, headers=HDR).status_code == 422


def test_a_sheet_that_does_not_exist_is_404_not_ok(ws):  # noqa: F811
    # QA: "nope.pdf#1" and page 99 of a one-page file answered ok and wrote a scale onto nothing
    client, root = ws
    import pypdf
    import io
    w = pypdf.PdfWriter()
    w.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    w.write(buf)
    (root / "p1" / "source" / "one.pdf").write_bytes(buf.getvalue())
    for sheet in ("nope.pdf#1", "one.pdf#99", "one.pdf#2", "plan.pdf#21", ""):
        for confirm in (False, True):
            r = client.post(SET, json={"sheet_id": sheet, "label": Q, "confirm": confirm}, headers=HDR)
            assert r.status_code in (404, 422), (sheet, confirm, r.text)
    assert client.post(SET, json={"sheet_id": "one.pdf#1", "label": Q}, headers=HDR).status_code == 200
    assert TestClient(main.app).post(CONFIRM, json={"sheet_id": "nope.pdf#1", "label": Q}).status_code == 404
    assert not any(s["sheet_id"].startswith("nope") for s in _read_doc(root)["sheets"])


def test_an_agent_cannot_confirm_a_scale_the_sheet_s_printed_scale_contradicts(ws, monkeypatch):  # noqa: F811
    # QA: confirm:true confirmed 1/8" on a sheet that prints 1/4"; the refusal names the printed scale, override:true wins
    client, root = ws
    import scale_reads
    monkeypatch.setattr(scale_reads, "lookup", lambda pid, sid: (True, {"label": Q, "printed": True, "sheet_id": sid}))
    r = client.post(SET, json={"sheet_id": "plan.pdf#7", "label": E, "confirm": True}, headers=HDR)
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "scale_contradicts_printed" and detail["printed_scales"] == [Q] and Q in detail["message"]
    assert not any(s["sheet_id"] == "plan.pdf#7" for s in _read_doc(root)["sheets"]), "nothing written"
    # unconfirmed: set, with a warning naming the printed scale (the person still confirms)
    r = client.post(SET, json={"sheet_id": "plan.pdf#7", "label": E}, headers=HDR)
    assert r.status_code == 200 and r.json()["confirmed"] is False and r.json()["printed_scales"] == [Q]
    # the printed scale confirms, and an explicit override confirms the other one and says what it overrode
    assert client.post(SET, json={"sheet_id": "plan.pdf#8", "label": Q, "confirm": True}, headers=HDR).status_code == 200
    r = client.post(SET, json={"sheet_id": "plan.pdf#7", "label": E, "confirm": True, "override": True}, headers=HDR)
    assert r.status_code == 200 and r.json()["confirmed"] is True and r.json()["overrode_printed_scale"] == [Q]
    # an AI read of the image is not a printed scale: nothing to contradict
    monkeypatch.setattr(scale_reads, "lookup", lambda pid, sid: (True, {"label": Q, "ai": True, "sheet_id": sid}))
    assert client.post(SET, json={"sheet_id": "plan.pdf#9", "label": E, "confirm": True}, headers=HDR).status_code == 200


def test_an_agent_confirms_only_a_scale_printed_on_the_sheet_and_says_where_it_came_from(ws, monkeypatch):  # noqa: F811
    # owner rule 2026-12-03 (UI run, multifamily walls: "set now at 1/4\" and confirmed"): an agent's confirm:true counts, but only
    # for a scale read printed on the sheet; a guess lands unconfirmed, and the answer says where the scale came from
    client, root = ws
    r = client.post(SET, json={"sheet_id": "plan.pdf#10", "label": Q, "confirm": True}, headers=HDR)
    assert r.status_code == 200, r.text
    assert r.json()["confirmed"] is False and "no printed scale" in r.json()["not_confirmed"]
    assert _entry(root, "plan.pdf#10")["scale_origin"]["confirmed"] is False
    assert "not confirmed" in r.json()["said"]
    import scale_reads
    monkeypatch.setattr(scale_reads, "lookup", lambda pid, sid: (True, {"label": Q, "printed": True, "sheet_id": sid}))
    monkeypatch.setattr(main, "_sheet_numbers_by_key", lambda pid: {"plan.pdf#11": "A101"})
    r = client.post(SET, json={"sheet_id": "plan.pdf#11", "label": Q, "confirm": True}, headers=HDR)
    assert r.status_code == 200 and r.json()["confirmed"] is True and r.json()["source"] == "printed"
    assert r.json()["said"] == '1/4" = 1\'-0", printed on A101, confirmed by the Assistant'
    origin = _entry(root, "plan.pdf#11")["scale_origin"]
    assert origin["printed"] is True and origin["source"] == "printed" and origin["actor"] == "agent"


def test_the_assistant_confirms_its_own_printed_read_only(monkeypatch):
    """set_verified_scale (a takeoff's own scale step): a printed read its dimensions confirm lands confirmed; a vision read
    of the image or a scale measured with no printed label lands unconfirmed, whatever "verified" says."""
    written = []
    monkeypatch.setattr(main, "_set_sheet_scale", lambda pid, sid, upp, origin: (written.append(origin) or {"sheet_id": sid}, 1))
    got = main.set_verified_scale("p1", "s.pdf#3", {"label": Q, "printed": True, "verified": True, "source": "plan",
                                                     "why": "printed under A-101 GROUND FLOOR PLAN; 29 of 50 dimension lines agree"})
    assert got["confirmed"] is True and got["printed"] is True and got["confirmed_by"] == "assistant"
    got = main.set_verified_scale("p1", "s.pdf#3", {"label": Q, "ai": True, "printed": True, "verified": True})
    assert got["confirmed"] is False and written[-1]["confirmed"] is False
    got = main.set_verified_scale("p1", "s.pdf#3", {"label": "", "measured_scale": True, "upp": 0.03, "verified": True})
    assert got["confirmed"] is False and got["printed"] is False
    import scale_labels
    said = scale_labels.provenance(Q, "A-101", printed=True, confirmed=True, by="assistant",
                                   why="printed under A-101 GROUND FLOOR PLAN; 29 of 50 dimension lines agree")
    assert said == '1/4" = 1\'-0", printed on A-101, confirmed by the Assistant (29 of 50 dimension lines agree)'
