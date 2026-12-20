"""The money and the acknowledgement of addenda (research plan 0.1, 0.2, 0.6, 3.1-3.3, 3.5, 3.6; D08 §6.4 tests 1-13
and 15; bugs B01, B07, B21-B24, B58, B60). Fictional "Maple Street Clinic" data; free tier (no Plan Indexer, no sign-in).

The estimate here is built by hand (scope items and lines priced from fictional finish prices) and the takeoff is
written as the canvas stores it, so each test moves one thing — a room redrawn on the addendum's sheet, a takeoff on
another sheet — and reads what the addendum's money view attributes it to.
"""
import json

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import addenda_ack
import addenda_included
import addenda_money
import bid_gate
import change_orders
import config
import main
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine, ScopeItem, WorksheetModel

pytestmark = pytest.mark.plan_reading_locked
TOKEN = "test-agent-token"
W, H = 2592.0, 1728.0


def _pdf(n, tag=""):
    doc = fitz.open()
    for i in range(n):
        pg = doc.new_page(width=W, height=H)
        pg.insert_text((200, 300), f"MAPLE STREET CLINIC {tag} SHEET {i + 1}", fontsize=12)
    return doc.tobytes()


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    monkeypatch.setenv("SPLINE_PRICING_FILE", str(tmp_path / "no-price-list.json"))
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps(
        {"id": "p1", "name": "Maple Street Clinic", "status": "in_review", "source_files": [], "addenda": []}))
    c = TestClient(main.app)
    for name, n in (("Bid.pdf", 3), ("ADD1.pdf", 1), ("ADD2.pdf", 1), ("ADD3.pdf", 1)):
        r = c.post("/api/projects/p1/upload", files=[("files", (name, _pdf(n, name), "application/pdf"))])
        assert r.status_code == 200, r.text
    return c, tmp_path


# ── the takeoff and the estimate, by hand ───────────────────────────────────────────────────────────────────────────

def _shape(sid, sheet, cond, area):
    return {"id": sid, "sheet_id": sheet, "condition_id": cond, "measure_role": "floor_area",
            "verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3]], "computed": {"area_sf": area}}


def _canvas(tmp, shapes):
    doc = {"schema": "spline.takeoff_canvas.v1", "project_id": "p1", "rev": 3, "units": "imperial",
           "sheets": [], "conditions": [{"id": "c-vct", "finish_tag": "VCT-1"}, {"id": "c-sv", "finish_tag": "SV-1"},
                                        {"id": "c-cpt", "finish_tag": "CPT-1"}],
           "shapes": shapes, "markups": []}
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps(doc))


def _model(vct, sv, cpt=100.0, *, prices=None, extra=()):
    scope = [ScopeItem(id="si-vct", finish_tag="VCT-1"), ScopeItem(id="si-sv", finish_tag="SV-1"),
             ScopeItem(id="si-cpt", finish_tag="CPT-1")]
    for si, q in zip(scope, (vct, sv, cpt)):
        si.measure.area_sf = q
    lines = [EstimateLine(id="EL-1", scope_item_ref="si-vct", item="Vinyl composition tile VCT-1", role="finish", unit="sf", qty=vct),
             EstimateLine(id="EL-2", scope_item_ref="si-sv", item="Sheet vinyl SV-1", role="finish", unit="sf", qty=sv),
             EstimateLine(id="EL-3", scope_item_ref="si-cpt", item="Carpet tile CPT-1", role="finish", unit="sf", qty=cpt),
             *extra]
    return WorksheetModel(project_id="p1", labor_margin_pct=0, material_margin_pct=20, tax_rate_pct=0, freight_rate_pct=0,
                          profit_pct=10, scope_items=scope, estimate_lines=lines,
                          finish_price_overrides=prices or {"vinyl composition tile vct-1": 3.25, "sheet vinyl sv-1": 6.10,
                                                            "carpet tile cpt-1": 4.00})


def _bid_state(tmp):
    """Rooms 104 (VCT-1, 320 SF) and 105 (SV-1, 320 SF) on bid A2.1 (Bid.pdf p.2); carpet on A2.2 (Bid.pdf p.3)."""
    _canvas(tmp, [_shape("s104", "Bid.pdf#2", "c-vct", 320.0), _shape("s105", "Bid.pdf#2", "c-sv", 320.0),
                  _shape("s201", "Bid.pdf#3", "c-cpt", 100.0)])
    pipeline.save_model("p1", _model(320.0, 320.0))


def _add1_state(tmp, cpt=100.0, cpt_sheet="Bid.pdf#3"):
    """Addendum 1 moves the wall 6 ft: 104 is 416 SF and 105 is 224 SF, redrawn on the addendum's A2.1 (ADD1.pdf)."""
    _canvas(tmp, [_shape("s104b", "ADD1.pdf", "c-vct", 416.00004), _shape("s105b", "ADD1.pdf", "c-sv", 224.000007),
                  _shape("s201", cpt_sheet, "c-cpt", cpt)])
    pipeline.save_model("p1", _model(416.00004, 224.000007, cpt))


def _record(c, name="ADD1.pdf", number="1", date="2026-11-16", kind="addendum", revises="Bid.pdf#2", client=None):
    r = (client or c).post("/api/projects/p1/addenda", json={"files": [name], "kind": kind, "number": number, "date": date})
    assert r.status_code == 200, r.text
    rec = r.json()["recorded"]
    if revises:
        link = c.post("/api/projects/p1/sheet-revisions/link", json={"sheet_id": name, "revises": revises})
        assert link.status_code == 200, link.text
    return rec


def _money(c, aid):
    r = c.get(f"/api/projects/p1/addenda/{aid}/money")
    assert r.status_code == 200, r.text
    return r.json()


def _live_total():
    import bid_freeze
    return bid_freeze.priced_for("p1", live=True)["totals"]["bid_total"]


# ── 0.2 acknowledgement ─────────────────────────────────────────────────────────────────────────────────────────────

def test_recording_never_acknowledges_and_the_estimator_does_once(ws):
    c, tmp = ws
    _bid_state(tmp)
    rec = _record(c)
    assert store.get_project("p1")["addenda"] == []                                  # (1) unchanged
    listed = c.get("/api/projects/p1/addenda").json()["addenda"][0]
    assert listed["ack"] == "pending" and listed["ack_suggested"] == "Addendum No. 1 dated 2026-11-16"
    for _ in range(2):                                                                # (2) idempotent
        r = c.post(f"/api/projects/p1/addenda/{rec['id']}/acknowledge", json={"acknowledged": True})
        assert r.status_code == 200, r.text
    assert store.get_project("p1")["addenda"] == ["Addendum No. 1 dated 2026-11-16"]
    assert c.get("/api/projects/p1/addenda").json()["addenda"][0]["ack"] == "acknowledged"
    # the proposal prints it once, with the date as people read it
    html = c.get("/api/projects/p1/proposal?format=html&draft=1").text
    assert html.count("Addendum No. 1 dated Nov 16, 2026") == 1
    # (3) delete the record: the line goes with it (B07)
    assert c.delete(f"/api/projects/p1/addenda/{rec['id']}").status_code == 200
    assert store.get_project("p1")["addenda"] == []
    assert "Addendum No. 1" not in c.get("/api/projects/p1/proposal?format=html&draft=1").text


def test_whole_token_matching_addendum_1_is_not_addendum_10(ws):
    c, _ = ws
    store.update_project("p1", addenda=["Addendum 10 — 2026-12-01", "Typed by the estimator"])
    rec1 = {"kind": "addendum", "number": "1", "label": "Addendum 1"}
    rec10 = {"kind": "addendum", "number": "10", "label": "Addendum 10"}
    proj = store.get_project("p1")
    assert addenda_ack.state(proj, rec1)["ack"] == "pending"                          # (4)
    assert addenda_ack.state(proj, rec10)["ack"] == "acknowledged"
    for line in ("Addendum No. 1 dated 2026-11-16", "ADDENDUM #1", "Addendum 1 — 2026-11-16", "Add. 1", "addendum  1."):
        assert addenda_ack.names_record(line, rec1), line
    for line in ("Addendum 10", "Addendum 1.2", "Addendum 11 dated 2026-11-16", "Addenda 1-3"):
        assert not addenda_ack.names_record(line, rec1), line
    proj["addenda"].append("Addendum 1")
    addenda_ack.unacknowledge(proj, rec1)                                             # unticking 1 leaves 10
    assert proj["addenda"] == ["Addendum 10 — 2026-12-01", "Typed by the estimator"]


def test_agent_record_leaves_acknowledgements_alone_and_cannot_acknowledge(ws):
    c, tmp = ws
    _bid_state(tmp)
    agent = TestClient(main.app)
    agent.cookies.clear()
    agent.headers.update({"X-Spline-Agent-Token": TOKEN})
    store.update_project("p1", addenda=["Typed line"])
    rec = _record(c, client=agent, revises=None)                                      # (5)
    assert store.get_project("p1")["addenda"] == ["Typed line"]
    r = agent.post(f"/api/projects/p1/addenda/{rec['id']}/acknowledge", json={"acknowledged": True})
    assert r.status_code == 403 and store.get_project("p1")["addenda"] == ["Typed line"]


def test_mail_logged_addendum_is_not_acknowledged_and_warns_until_recorded(ws):
    store.update_project("p1", addenda_log=[{"label": "Addendum 3", "at": 1}])
    proj = store.get_project("p1")
    assert proj["addenda"] == []
    keys = {k: sev for k, sev, _, _ in addenda_ack.gate_items(proj)}
    assert keys == {"addenda_numbering": "warn"}


def test_send_gate_blocks_until_acknowledged_and_warns_on_numbering_gaps(ws):
    c, tmp = ws
    _bid_state(tmp)
    a1 = _record(c)
    _record(c, name="ADD3.pdf", number="3", date="2026-11-30", revises=None)
    items = addenda_ack.gate_items(store.get_project("p1"))                           # (6)
    block = next(i for i in items if i[0] == "addenda_unacknowledged")
    assert block[1] == "block" and "Addendum 1" in block[3] and "Addendum 3" in block[3]
    gap = next(i for i in items if i[0] == "addenda_numbering")
    assert gap[1] == "warn" and "1, 3 recorded; 2 missing" in gap[3]
    ev = bid_gate.evaluate(readiness=None, ctx={}, ann={}, record=store.get_project("p1"))
    assert any(i["key"] == "addenda_unacknowledged" for i in ev["blockers"]) and not ev["client_ready"]
    assert any(i["key"] == "addenda_numbering" for i in ev["warnings"])
    for aid in (a1["id"], "addendum-3"):
        assert c.post(f"/api/projects/p1/addenda/{aid}/acknowledge", json={}).status_code == 200
    keys = [k for k, *_ in addenda_ack.gate_items(store.get_project("p1"))]
    assert keys == ["addenda_numbering"]


def test_an_asi_after_award_needs_no_acknowledgement(ws):
    c, tmp = ws
    _bid_state(tmp)
    rec = _record(c, kind="asi", number="001", revises=None)
    listed = c.get("/api/projects/p1/addenda").json()["addenda"][0]
    assert listed["ack"] == "not_required" and listed["phase"] == "post_award"
    assert addenda_ack.gate_items(store.get_project("p1")) == []
    assert rec["label"] == "ASI 001"


# ── 0.6 / 3.1 the money view ────────────────────────────────────────────────────────────────────────────────────────

def test_change_since_rounds_with_units_and_keeps_raw_values(ws):
    c, tmp = ws
    _bid_state(tmp)
    rec = _record(c)
    _add1_state(tmp)
    v = _money(c, rec["id"])
    rows = {r["item"]: r for r in v["lines"]}
    vct = rows["Vinyl composition tile VCT-1"]
    assert vct["after_qty"] == 416.0 and vct["qty_delta"] == 96.0 and vct["raw_after_qty"] == 416.00004
    assert vct["unit"] == "sf" and vct["category"] == "material"
    assert rows["Sheet vinyl SV-1"]["qty_delta"] == -96.0
    # every row this addendum's, the headline counts them, measures counted apart
    assert {r["attributed"] for r in v["lines"]} == {"this_addendum"}
    assert v["counts"]["lines"] == len(v["lines"]) == 2 and v["counts"]["this_addendum"] == 2
    assert v["counts"]["measures"] >= 2
    # money basis: rows add up to the direct change; sell minus direct is the markup
    t = v["totals"]
    assert round(sum(r["delta_direct"] for r in v["lines"]), 2) == t["delta_direct"] == round(96 * 3.25 - 96 * 6.10, 2)
    assert round(t["delta_sell"] - t["delta_direct"], 2) == t["delta_markup"]
    assert t["delta_sell"] == round(t["after_sell"] - t["before_sell"], 2)
    assert t["this_addendum"]["delta_sell"] == t["delta_sell"] and v["unattributed"]["count"] == 0
    # CSV keeps the raw values
    csv = c.get(f"/api/projects/p1/addenda/{rec['id']}/money.csv").text
    assert "416.00004" in csv and "this_addendum" in csv
    # the plain estimate diff is rounded too (B21: 100.80000000000001)
    d = c.get(f"/api/projects/p1/estimate-diff?from={rec['estimate_baseline']['id']}").json()
    assert all(isinstance(r["qty_delta"], (int, float)) and r["qty_delta"] == round(r["qty_delta"], 2) for r in d["lines"])
    assert d["counts"]["lines"] == len(d["lines"])


def test_a_change_on_a_sheet_the_addendum_did_not_deliver_is_unattributed(ws):
    c, tmp = ws
    _bid_state(tmp)
    rec = _record(c)
    _add1_state(tmp, cpt=150.0)                     # carpet on A2.2 grew too: not Addendum 1's sheet
    v = _money(c, rec["id"])
    other = [r for r in v["lines"] if r["attributed"] != "this_addendum"]
    assert [r["item"] for r in other] == ["Carpet tile CPT-1"]
    assert other[0]["sheets"][0]["sheet_id"] == "Bid.pdf#3"
    assert v["unattributed"]["count"] == 1 and v["unattributed"]["delta_direct"] == 200.0
    assert any(w["code"] == "unattributed" and w["count"] == 1 for w in v["warnings"])
    t = v["totals"]
    assert round(t["this_addendum"]["delta_sell"] + v["unattributed"]["delta_sell"], 2) == t["delta_sell"]


def test_more_than_fifty_rows_are_all_returned(ws):
    c, tmp = ws
    _bid_state(tmp)
    extra = [EstimateLine(id=f"EX-{i}", item=f"Fictional patch {i}", role="finish", unit="ea", qty=1) for i in range(60)]
    pipeline.save_model("p1", _model(320.0, 320.0, extra=extra))
    rec = _record(c)
    more = [EstimateLine(id=f"EX-{i}", item=f"Fictional patch {i}", role="finish", unit="ea", qty=2) for i in range(60)]
    pipeline.save_model("p1", _model(320.0, 320.0, extra=more))
    v = _money(c, rec["id"])
    assert v["counts"]["lines"] == len(v["lines"]) == 60


def test_empty_baselines_say_so_instead_of_billing_the_first_takeoff(ws):
    c, tmp = ws
    # no estimate and an empty canvas: nothing to seed
    rec = _record(c, revises=None)
    assert rec["estimate_baseline"]["empty"] is True
    _add1_state(tmp)
    v = _money(c, rec["id"])
    assert v["empty"] is True and v["reason"] == "empty_baseline" and v["lines"] == []
    # a $0 estimate with no quantity (H06 project D): the same, never "$0.00 → $4,782.40"
    c.delete(f"/api/projects/p1/addenda/{rec['id']}")
    pipeline.save_model("p1", _model(0.0, 0.0, 0.0))
    rec = _record(c)
    _add1_state(tmp)
    v = _money(c, rec["id"])
    assert v["empty"] is True and v["totals"]["delta_sell"] is None
    co = None
    assert c.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    assert c.post("/api/projects/p1/accept-bid", json={}).status_code == 200
    r = c.post("/api/projects/p1/change-orders", json={"from_takeoff": True, "addendum_id": rec["id"]})
    assert r.status_code == 409 and co is None


def test_canvas_only_takeoff_is_seeded_before_the_addendum(ws):
    """D08 test 1: a takeoff with no estimate yet is seeded from the canvas, so "before" is its price, not $0."""
    c, tmp = ws
    _canvas(tmp, [_shape("s104", "Bid.pdf#2", "c-vct", 320.0)])
    assert pipeline.load_model("p1") is None
    rec = _record(c)
    assert rec["estimate_baseline"]["auto"] == "before_addendum_estimate"
    v = _money(c, rec["id"])
    assert v["empty"] is False and v["totals"]["before_sell"] == v["totals"]["after_sell"]


def test_pending_suggestions_and_takeoff_on_replaced_sheets_are_warned(ws):
    c, tmp = ws
    _bid_state(tmp)
    rec = _record(c)
    shapes = [_shape("s104", "Bid.pdf#2", "c-vct", 320.0), _shape("s105", "Bid.pdf#2", "c-sv", 320.0),
              {**_shape("sug1", "ADD1.pdf", "c-vct", 320.0), "origin": {"reviewed": False}}]
    _canvas(tmp, shapes)
    v = _money(c, rec["id"])
    codes = {w["code"]: w for w in v["warnings"]}
    assert codes["pending_suggestions"]["count"] == 1 and codes["takeoff_on_replaced"]["count"] == 2
    assert c.post(f"/api/projects/p1/addenda/{rec['id']}/priced", json={}).status_code == 200   # allowed, but warned


# ── 3.1 windows: closed, chained, reconciled ────────────────────────────────────────────────────────────────────────

def test_mark_priced_closes_the_window(ws):
    c, tmp = ws
    _bid_state(tmp)
    rec = _record(c)
    _add1_state(tmp)
    before = _money(c, rec["id"])
    r = c.post(f"/api/projects/p1/addenda/{rec['id']}/priced", json={})
    assert r.status_code == 200 and r.json()["window"]["closed"] is True
    # later, unrelated work on another sheet: Addendum 1's change does not move
    _add1_state(tmp, cpt=180.0)
    after = _money(c, rec["id"])
    assert after["window"]["closed"] is True and after["totals"] == before["totals"]
    # the "After Addendum 1" snapshot is part of the record: it cannot be deleted
    snap = store.get_project("p1")["addendum_records"][0]["priced"]["snapshot_id"]
    import bid_snapshots
    with pytest.raises(Exception):
        bid_snapshots.delete("p1", snap)


def test_chained_addenda_sum_to_the_cent_and_reconcile(ws):
    c, tmp = ws
    _bid_state(tmp)
    a1 = _record(c)
    baseline_total = _live_total()
    _add1_state(tmp)
    assert c.post(f"/api/projects/p1/addenda/{a1['id']}/priced", json={}).status_code == 200
    a2 = _record(c, name="ADD2.pdf", number="2", date="2026-11-23", revises="Bid.pdf#3")
    # Addendum 2 replaces A2.2: the carpet is redrawn there, larger; and a stray change on A2.1 (ADD1) after A1 priced
    _canvas(tmp, [_shape("s104b", "ADD1.pdf", "c-vct", 430.0), _shape("s105b", "ADD1.pdf", "c-sv", 224.000007),
                  _shape("s201b", "ADD2.pdf", "c-cpt", 140.0)])
    pipeline.save_model("p1", _model(430.0, 224.000007, 140.0))
    v1, v2 = _money(c, a1["id"]), _money(c, a2["id"])
    assert v2["window"]["from"] == store.get_project("p1")["addendum_records"][0]["priced"]["snapshot_id"]
    assert v2["window"]["chained_from"]["id"] == a1["id"]
    assert [r["item"] for r in v2["lines"] if r["attributed"] == "this_addendum"] == ["Carpet tile CPT-1"]
    assert [r["item"] for r in v2["lines"] if r["attributed"] != "this_addendum"] == ["Vinyl composition tile VCT-1"]
    current = _live_total()
    total = sum(v["totals"]["this_addendum"]["delta_sell"] + v["unattributed"]["delta_sell"] for v in (v1, v2))
    assert round(total, 2) == round(current - baseline_total, 2)
    s = c.get("/api/projects/p1/addenda-money").json()
    rec = s["reconciliation"]
    assert rec["chained"] is True and rec["since_last_window"] == 0.0
    assert round(rec["baseline"] + rec["addenda"] + rec["unattributed"] + rec["since_last_window"], 2) == rec["current"]
    assert [r["label"] for r in s["addenda"]] == ["Addendum 1", "Addendum 2"]


# ── 0.1 / 3.2 change orders ─────────────────────────────────────────────────────────────────────────────────────────

def test_change_order_from_an_addendum_the_awarded_bid_already_includes_is_refused(ws):
    """H06 project C (B01): Add 1 recorded and taken off, THEN bid #1 sent and awarded. CO from the addendum = 409."""
    c, tmp = ws
    _bid_state(tmp)
    rec = _record(c)
    _add1_state(tmp)
    assert c.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    assert c.post("/api/projects/p1/accept-bid", json={}).status_code == 200
    v = _money(c, rec["id"])
    assert v["bid_includes_addendum"] is True and v["awarded"] is True
    for body in ({"from_takeoff": True, "addendum_id": rec["id"]},
                 {"from_takeoff": True, "from": rec["estimate_baseline"]["id"]}):
        r = c.post("/api/projects/p1/change-orders", json=body)
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["code"] == "bid_includes_change" and "Bid #1 already includes Addendum 1" in r.json()["detail"]["message"]
    # Purchasing's "Create from takeoff change": nothing changed since bid #1 → refused, no empty draft (B58)
    r = c.post("/api/projects/p1/change-orders", json={"from_takeoff": True})
    assert r.status_code == 409 and r.json()["detail"]["message"] == "Nothing changed since bid #1."
    assert change_orders.list_orders("p1") == []
    # the award defaulted to the frozen bid (B60) and can be typed over
    project = store.get_project("p1")
    assert project["award"]["total"] == _live_total() and project["award"]["total_source"] == "bid"
    r = c.post("/api/projects/p1/award", json={"total": 7600})
    assert r.status_code == 200 and r.json()["contract"]["award_total"] == "7600.00"


def test_change_order_from_a_post_award_addendum_uses_its_window_frozen_prices_and_sheets(ws):
    c, tmp = ws
    _bid_state(tmp)
    assert c.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    assert c.post("/api/projects/p1/accept-bid", json={"award_total": 9000}).status_code == 200
    rec = _record(c, kind="asi", number="001", date="2026-12-02")
    # the cost library moves after award; the change is still priced at the bid's unit prices (D08 test 8)
    _add1_state(tmp, cpt=150.0)
    pipeline.save_model("p1", _model(416.00004, 224.000007, 150.0, prices={"vinyl composition tile vct-1": 9.99,
                                                                           "sheet vinyl sv-1": 9.99, "carpet tile cpt-1": 9.99}))
    v = _money(c, rec["id"])
    assert v["bid_includes_addendum"] is False
    assert any(w["code"] == "asi_notify" for w in v["warnings"])                          # 3.5 ASI guard
    r = c.post("/api/projects/p1/change-orders", json={"from_takeoff": True, "addendum_id": rec["id"], "time_days": 3})
    assert r.status_code == 200, r.text
    co = r.json()
    lines = {ln["description"]: ln for ln in co["lines"]}
    assert set(lines) == {"Vinyl composition tile VCT-1", "Sheet vinyl SV-1"}      # carpet is not this ASI's change
    assert lines["Vinyl composition tile VCT-1"]["qty"] == "96.0" and lines["Vinyl composition tile VCT-1"]["unit_cost"] == "3.25"
    assert lines["Sheet vinyl SV-1"]["unit_cost"] == "6.1"
    assert lines["Vinyl composition tile VCT-1"]["origin"]["sheets"]                     # drawing provenance per line
    assert co["document"]["addendum_id"] == rec["id"] and co["document"]["label"] == "ASI 001"
    assert co["time_days"] == 3
    edit = [dict(ln) for ln in co["lines"]]
    edit[0]["unit_cost"] = "1.00"
    assert c.patch(f"/api/projects/p1/change-orders/{co['id']}", json={"revision": co["revision"], "lines": edit}).status_code == 422
    # the PDF: G701 block, money and quantities as people write them, the sheets
    doc = c.get(f"/api/projects/p1/change-orders/{co['id']}/document?format=html").text
    assert "$9,000.00" in doc and "The original contract sum was" in doc and "+3 days" in doc
    assert "100.80000000000001" not in doc and ">96<" in doc and "$6.10" in doc
    assert "From ASI 001" in doc
    # money state on the document (3.5)
    r = c.post(f"/api/projects/p1/addenda/{rec['id']}/money-state", json={"money_state": "pricing_requested"})
    assert r.status_code == 200 and r.json() == {"money_state": "pricing_requested", "phase": "post_award"}
    assert c.post(f"/api/projects/p1/addenda/{rec['id']}/money-state", json={"money_state": "maybe"}).status_code == 422


def test_no_double_charge_after_the_addendum_order_is_approved(ws):
    c, tmp = ws
    _bid_state(tmp)
    assert c.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    assert c.post("/api/projects/p1/accept-bid", json={"award_total": 9000}).status_code == 200
    rec = _record(c, kind="asi", number="001", date="2026-12-02")
    _add1_state(tmp)
    co = c.post("/api/projects/p1/change-orders", json={"from_takeoff": True, "addendum_id": rec["id"]}).json()
    co = c.post(f"/api/projects/p1/change-orders/{co['id']}/status", json={"revision": co["revision"], "status": "submitted"}).json()
    co = c.post(f"/api/projects/p1/change-orders/{co['id']}/status", json={"revision": co["revision"], "status": "approved"}).json()
    # the same change again, from the bid: already approved → nothing left (D08 test 9)
    r = c.post("/api/projects/p1/change-orders", json={"from_takeoff": True})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nothing_changed"
    # G701: after approval the new sum equals the contract value
    g = change_orders.g701("p1", change_orders.read("p1", co["id"]))
    contract = change_orders.contract_value("p1")
    assert g["new_sum"] == contract["contract_total"] and g["original"] == "9000.00" and g["prior_approved"] == "0.00"


def test_markup_on_credits_follows_the_company_setting(ws, monkeypatch):
    """D08 test 10, A201 §7.3.8: a net decrease is credited at net cost by default; a mixed order is marked up on the
    net increase; "full" marks credits up like additions."""
    c, tmp = ws
    _bid_state(tmp)
    assert c.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    credit = [{"description": "Credit: fictional base removed", "qty": -10, "unit_cost": 10, "category": "material"}]
    mixed = credit + [{"description": "Fictional added trim", "qty": 30, "unit_cost": 10, "category": "material"}]

    def make(lines):
        r = c.post("/api/projects/p1/change-orders", json={"lines": lines})
        assert r.status_code == 200, r.text
        return r.json()
    deduct = make(credit)
    assert deduct["credit_markup"] == "net_increase" and deduct["totals"]["total"] == "-100.00"
    both = make(mixed)
    # +300 - 100 = +200 direct, marked up as the bid does (material margin 20% then profit 10%): 200/0.8*1.1 = 275.00
    assert both["totals"]["direct_cost"] == "200.00" and both["totals"]["total"] == "275.00"
    monkeypatch.setattr(change_orders, "credit_rule_setting", lambda: "full")
    full = make(credit)
    assert full["credit_markup"] == "full" and full["totals"]["total"] == "-137.50"
    # a sealed order keeps how it was priced: the stored rule rides with it
    assert change_orders.read("p1", deduct["id"])["totals"]["total"] == "-100.00"


# ── 3.3 reprice tagged with the addendum ────────────────────────────────────────────────────────────────────────────

def test_reprice_from_an_addendum_tags_the_freeze(ws):
    c, tmp = ws
    _bid_state(tmp)
    assert c.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    rec = _record(c)
    _add1_state(tmp)
    r = c.post(f"/api/projects/p1/addenda/{rec['id']}/reprice", json={})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["freeze"]["number"] == 2 and out["freeze"]["addendum_id"] == rec["id"]
    import bid_freeze
    assert bid_freeze.latest("p1")["addendum_id"] == rec["id"] and bid_freeze.latest("p1")["verified"]
    log = [d for d in pipeline.load_decisions("p1") if d.get("target") == "bid_reprice"]
    assert log[-1]["fields"]["addendum_id"] == rec["id"] and "delta" in log[-1]["fields"]
    versions = c.get("/api/projects/p1/estimate-versions").json()["versions"]
    assert any(v["ref"] == "bid:2" and v.get("addendum_id") == rec["id"] for v in versions)
    assert store.get_project("p1")["addendum_records"][0]["reprice_bid_number"] == 2
    # Bid #2 includes Addendum 1 now: a change order from it would re-bill it
    assert _money(c, rec["id"])["bid_includes_addendum"] is True


def test_reprice_waits_while_suggestions_are_pending(ws):
    c, tmp = ws
    _bid_state(tmp)
    assert c.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    rec = _record(c)
    _canvas(tmp, [_shape("s104", "Bid.pdf#2", "c-vct", 320.0), {**_shape("sug", "ADD1.pdf", "c-vct", 320.0), "origin": {"reviewed": False}}])
    r = c.post(f"/api/projects/p1/addenda/{rec['id']}/reprice", json={"reason": "Addendum 1"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "addendum_not_priced_yet"


# ── 3.6 sub quotes ──────────────────────────────────────────────────────────────────────────────────────────────────

VECTORS = [("Addenda 1-2 included", [1, 2]), ("Addenda 1 thru 3", [1, 2, 3]), ("Add. #1, #2, #3", [1, 2, 3]),
           ("Price includes addenda 1 through 3.", [1, 2, 3]), ("Addendum No. 2 acknowledged", [2]),
           ("Our bid includes Addendum 1 and Addendum 2", [1, 2]), ("Addenda Nos. 1 and 2", [1, 2]),
           ("add 2 coats of paint", []), ("Base bid $12,500 for 3 rooms", [])]


@pytest.mark.parametrize("text,numbers", VECTORS)
def test_sub_quote_addenda_parse(text, numbers):
    assert addenda_included.parse(text)["numbers"] == numbers


def test_sub_quote_lagging_the_recorded_addenda_is_flagged():
    lag = addenda_included.missing("Addenda 1-2 included", [1, 2, 3])
    assert lag["missing"] == [3] and lag["stated"] is True
    assert addenda_included.missing("Addenda 1 thru 3", [1, 2, 3])["missing"] == []
    assert addenda_included.missing("Add. #1, #2, #3", [1, 2, 3])["missing"] == []
    assert addenda_included.missing("No addenda", [1])["missing"] == [1]


# ── 15 free tier ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_money_path_makes_no_paid_call(ws, monkeypatch):
    c, tmp = ws
    _bid_state(tmp)
    rec = _record(c)
    _add1_state(tmp)
    import kentucky_ai
    import plan_reading
    calls = []

    def refuse(*a, **k):
        calls.append(a)
        raise kentucky_ai.PaidFeatureLocked("plan_reading", signed_in=False)
    monkeypatch.setattr(plan_reading, "require", refuse)
    monkeypatch.setattr(kentucky_ai, "call", refuse)
    assert c.get(f"/api/projects/p1/addenda/{rec['id']}/money").status_code == 200
    assert c.post(f"/api/projects/p1/addenda/{rec['id']}/acknowledge", json={}).status_code == 200
    assert c.post(f"/api/projects/p1/addenda/{rec['id']}/priced", json={}).status_code == 200
    assert c.get("/api/projects/p1/addenda-money").status_code == 200
    assert c.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    assert c.post("/api/projects/p1/accept-bid", json={}).status_code == 200
    r = c.post("/api/projects/p1/change-orders", json={"from_takeoff": True, "addendum_id": rec["id"]})
    assert r.status_code == 409    # bid #1 includes it
    assert calls == []


def test_a_window_never_chains_across_a_bid_freeze(ws):
    """Addendum 1 priced, then bid #1 sent and awarded, then ASI 001: the ASI's window starts at its own record (the
    bid holds everything before it), so its change order is allowed and bills only the ASI's change."""
    c, tmp = ws
    _bid_state(tmp)
    a1 = _record(c)
    _add1_state(tmp)
    assert c.post(f"/api/projects/p1/addenda/{a1['id']}/priced", json={}).status_code == 200
    assert c.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    assert c.post("/api/projects/p1/accept-bid", json={}).status_code == 200
    asi = _record(c, name="ADD2.pdf", kind="asi", number="001", date="2026-12-02", revises="ADD1.pdf")
    _canvas(tmp, [_shape("s104b", "ADD2.pdf", "c-vct", 450.0), _shape("s105b", "ADD1.pdf", "c-sv", 224.000007),
                  _shape("s201", "Bid.pdf#3", "c-cpt", 100.0)])
    pipeline.save_model("p1", _model(450.0, 224.000007))
    v = _money(c, asi["id"])
    assert v["window"]["chained_from"] is None and v["window"]["from"] == asi["estimate_baseline"]["id"]
    assert v["bid_includes_addendum"] is False
    assert [(r["item"], r["qty_delta"]) for r in v["lines"]] == [("Vinyl composition tile VCT-1", 34.0)]
    r = c.post("/api/projects/p1/change-orders", json={"from_takeoff": True, "addendum_id": asi["id"]})
    assert r.status_code == 200, r.text
    assert [(ln["description"], ln["qty"]) for ln in r.json()["lines"]] == [("Vinyl composition tile VCT-1", "34.0")]


def test_a_locked_bid_with_canvas_changes_not_in_the_estimate_says_so_and_waits(ws):
    """B23 / H06 project B: the bid went out before the addendum; the rooms were redrawn on the canvas but not saved to
    the locked estimate. The view says so (it never reads "$0.00 · 0 changes" as if nothing moved) and Reprice waits."""
    c, tmp = ws
    _bid_state(tmp)
    assert c.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    rec = _record(c)
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    for cond in doc["conditions"]:
        cond["committed_fp"] = "sent-before-the-addendum"      # what the canvas stamped at the last Save to estimate
    doc["shapes"] = [_shape("s104b", "ADD1.pdf", "c-vct", 416.0), _shape("s105b", "ADD1.pdf", "c-sv", 224.0),
                     _shape("s201", "Bid.pdf#3", "c-cpt", 100.0)]
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    v = _money(c, rec["id"])
    unsent = next(w for w in v["warnings"] if w["code"] == "unsent_canvas")
    assert unsent["locked"] is True and "VCT-1" in unsent["tags"]
    r = c.post(f"/api/projects/p1/addenda/{rec['id']}/reprice", json={"reason": "Addendum 1"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "addendum_not_priced_yet"


def test_records_sealed_from_a_library_priced_estimate_carry_no_placeholder_warning(ws):
    """verify-b H06-15: every line is priced from the project's own rates (no line at the $1.00 sample price), so neither
    the estimate nor the addendum's estimate baseline nor the frozen bid says "Placeholder prices"; a frozen bid's
    pricing_source.stub follows stub_lines, the rule every reader of a priced estimate uses."""
    c, tmp = ws
    _bid_state(tmp)
    import bid_freeze
    live = bid_freeze.priced_for("p1", live=True)
    assert live["stub"] is True and live["stub_lines"] == 0          # the sample list is the source, unused
    assert "Placeholder prices" not in live["note"] and "No sample prices were used" in live["note"]
    assert c.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    rec = _record(c)
    snap = store.get_project("p1")["addendum_records"][0]["estimate_baseline"]["priced_snapshot"]
    assert "Placeholder prices" not in snap["note"], snap["note"]
    _add1_state(tmp)
    r = c.post(f"/api/projects/p1/addenda/{rec['id']}/reprice", json={})
    assert r.status_code == 200, r.text
    frozen = bid_freeze.latest("p1")
    assert frozen["pricing_source"]["stub"] is False and frozen["pricing_source"]["stub_lines"] == 0
    assert frozen["verified"] and "Placeholder prices" not in frozen["priced"]["note"]


# ── review fixes: money, acknowledgement, documents ─────────────────────────────────────────────────────────────────

def _approve(c, co):
    co = c.post(f"/api/projects/p1/change-orders/{co['id']}/status", json={"revision": co["revision"], "status": "submitted"}).json()
    co = c.post(f"/api/projects/p1/change-orders/{co['id']}/status", json={"revision": co["revision"], "status": "approved"})
    assert co.status_code == 200, co.text
    return co.json()


def test_an_addendum_order_never_rebills_what_a_takeoff_order_already_billed(ws):
    """Award, +100 SF drawn on the ASI's sheet, CO-001 from takeoff approved: the ASI's own order bills 0 for it, then
    only what was added since; and a second order for the same ASI is refused."""
    c, tmp = ws
    _bid_state(tmp)
    assert c.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    assert c.post("/api/projects/p1/accept-bid", json={"award_total": 9000}).status_code == 200
    asi = _record(c, kind="asi", number="001", date="2026-12-02")
    _canvas(tmp, [_shape("s104b", "ADD1.pdf", "c-vct", 420.0), _shape("s105", "Bid.pdf#2", "c-sv", 320.0),
                  _shape("s201", "Bid.pdf#3", "c-cpt", 100.0)])
    pipeline.save_model("p1", _model(420.0, 320.0))
    r = c.post("/api/projects/p1/change-orders", json={"from_takeoff": True})
    assert r.status_code == 200, r.text
    assert [(ln["description"], ln["qty"]) for ln in r.json()["lines"]] == [("Vinyl composition tile VCT-1", "100.0")]
    _approve(c, r.json())
    r = c.post("/api/projects/p1/change-orders", json={"from_takeoff": True, "addendum_id": asi["id"]})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nothing_changed"
    # 20 SF more on the ASI's sheet: only that is billed
    _canvas(tmp, [_shape("s104b", "ADD1.pdf", "c-vct", 440.0), _shape("s105", "Bid.pdf#2", "c-sv", 320.0),
                  _shape("s201", "Bid.pdf#3", "c-cpt", 100.0)])
    pipeline.save_model("p1", _model(440.0, 320.0))
    r = c.post("/api/projects/p1/change-orders", json={"from_takeoff": True, "addendum_id": asi["id"]})
    assert r.status_code == 200, r.text
    assert [(ln["description"], ln["qty"]) for ln in r.json()["lines"]] == [("Vinyl composition tile VCT-1", "20.0")]
    again = c.post("/api/projects/p1/change-orders", json={"from_takeoff": True, "addendum_id": asi["id"]})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "addendum_has_change_order"
    # voided, the ASI can be priced again
    co = r.json()
    assert c.post(f"/api/projects/p1/change-orders/{co['id']}/status", json={"revision": co["revision"], "status": "void"}).status_code == 200
    assert c.post("/api/projects/p1/change-orders", json={"from_takeoff": True, "addendum_id": asi["id"]}).status_code == 200


def test_after_the_bid_the_money_view_prices_changes_at_the_bid_unit_prices(ws):
    c, tmp = ws
    _bid_state(tmp)
    assert c.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    assert c.post("/api/projects/p1/accept-bid", json={"award_total": 9000}).status_code == 200
    asi = _record(c, kind="asi", number="001", date="2026-12-02")
    _add1_state(tmp)
    pipeline.save_model("p1", _model(416.00004, 224.000007, prices={"vinyl composition tile vct-1": 9.99,
                                                                    "sheet vinyl sv-1": 9.99, "carpet tile cpt-1": 9.99}))
    v = _money(c, asi["id"])
    rows = {r["item"]: r for r in v["lines"]}
    assert rows["Vinyl composition tile VCT-1"]["unit_price_frozen"] == 3.25
    assert rows["Vinyl composition tile VCT-1"]["delta_direct"] == 312.0          # 96 SF x $3.25, as its change order
    co = c.post("/api/projects/p1/change-orders", json={"from_takeoff": True, "addendum_id": asi["id"]}).json()
    assert co["totals"]["direct_cost"] == f"{v['totals']['this_addendum']['delta_direct']:.2f}"


def test_reprice_is_refused_after_award_and_an_earlier_bid_is_no_baseline(ws):
    c, tmp = ws
    _bid_state(tmp)
    assert c.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    rec = _record(c)
    _add1_state(tmp)
    assert c.post(f"/api/projects/p1/addenda/{rec['id']}/reprice", json={}).status_code == 200       # bid #2
    assert c.post("/api/projects/p1/accept-bid", json={}).status_code == 200
    r = c.post(f"/api/projects/p1/addenda/{rec['id']}/reprice", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "awarded"
    r = c.post("/api/projects/p1/change-orders", json={"from_takeoff": True, "from": "bid:1"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "bid_includes_change"


def test_a_sent_bid_includes_only_addenda_priced_into_it(ws):
    import bid_freeze
    c, tmp = ws
    _bid_state(tmp)
    a1 = _record(c)
    assert c.post(f"/api/projects/p1/addenda/{a1['id']}/acknowledge", json={}).status_code == 200
    assert c.post(f"/api/projects/p1/addenda/{a1['id']}/priced", json={}).status_code == 200
    assert c.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    a2 = _record(c, name="ADD2.pdf", number="2", date="2026-11-23", revises=None)
    assert c.post(f"/api/projects/p1/addenda/{a2['id']}/acknowledge", json={}).status_code == 200
    assert c.post(f"/api/projects/p1/addenda/{a2['id']}/priced", json={}).status_code == 200
    project = store.get_project("p1")
    freeze = bid_freeze.latest("p1")
    assert addenda_ack.included_sentence(project) == "Addenda 1–2 acknowledged and included."
    assert addenda_ack.included_sentence(project, freeze) == "Addendum 1 acknowledged and included."
    import proposal_export
    assert proposal_export._addenda_included(project) == "Addendum 1 acknowledged and included."
    # a reprice made for Addendum 2 brings it in
    a2_rec = next(a for a in project["addendum_records"] if a["id"] == a2["id"])
    assert addenda_ack.included(project, {**freeze, "addendum_id": a2["id"]})[-1]["id"] == a2_rec["id"]


def test_pricing_an_asi_leaves_its_money_state_to_the_estimator(ws):
    c, tmp = ws
    _bid_state(tmp)
    asi = _record(c, kind="asi", number="001", date="2026-12-02")
    assert c.post(f"/api/projects/p1/addenda/{asi['id']}/priced", json={}).status_code == 200
    assert store.get_project("p1")["addendum_records"][0].get("money_state", "") == ""


def test_a_generic_label_names_no_record():
    rec = {"kind": "addendum", "label": "Addendum"}
    assert not addenda_ack.names_record("Addendum No. 3 dated 2026-11-16", rec)
    assert addenda_ack.names_record("Addendum 3", {"kind": "addendum", "number": "3", "label": "Addendum 3"})


def test_money_csv_is_formula_safe_and_its_filename_is_encoded(ws):
    c, tmp = ws
    _bid_state(tmp)
    rec = _record(c)
    _add1_state(tmp)
    view = _money(c, rec["id"])
    view["lines"][0]["item"] = '=HYPERLINK("http://example.invalid")'
    out = addenda_money.csv_text(view)
    assert "'=HYPERLINK" in out and "\n=HYPERLINK" not in out
    r = c.get(f"/api/projects/p1/addenda/{rec['id']}/money.csv")
    assert r.status_code == 200
    head = r.headers["content-disposition"]
    assert 'filename="Addendum 1 price impact.csv"' in head
    assert "filename*=UTF-8''Addendum%201%20price%20impact.csv" in head


def test_change_order_api_carries_the_g701_figures(ws):
    c, tmp = ws
    _bid_state(tmp)
    assert c.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    co = c.post("/api/projects/p1/change-orders", json={"lines": [
        {"description": "Fictional added trim", "qty": 10, "unit_cost": 10, "category": "material"}]})
    assert co.status_code == 200, co.text
    g = co.json()["g701"]
    assert g == change_orders.g701("p1", change_orders.read("p1", co.json()["id"]))
    assert g["original_source"] == "bid" and g["original"] is not None        # no award: the frozen bid's total
    listed = c.get("/api/projects/p1/change-orders").json()["orders"]
    assert listed[0]["g701"]["this_change"] == co.json()["totals"]["total"]
