"""The one-call trade tools and the schedule readers run without the Plan Indexer, on the free readers (owner
2026-12-03, reversing the paid-only rule: "the Plan Indexer is the upgrade, not the gate"). Each reply names its
reader ("reader": "plan_indexer" | "free_text_layer" | "free_linework" ...), a free one with a line on what the Plan
Indexer would add, and a free reader that finds nothing says so. Fictional sheets only."""
import pytest
from fastapi.testclient import TestClient

import agent_tools
import config
import kentucky_ai
import main
import pdf_fixtures
import plan_reading
import served_reading
import store
from conftest import put_ann

pytestmark = pytest.mark.plan_reading_locked
AGENT = "agent-secret-for-tests-0123456789"


@pytest.fixture(autouse=True)
def _no_plan_indexer(monkeypatch):
    monkeypatch.setattr(kentucky_ai, "me", lambda force=False: {
        "signed_in": False, "account": None, "features": {n: False for n in kentucky_ai.FEATURES}, "teams": None,
        "error": None})
    plan_reading.forget()


def _plan(path, number="P-101"):
    """A fictional plumbing floor plan: a fixture schedule, a door schedule, a finish legend, tagged fixtures, a room
    with its finish tag box, a scale note."""
    doc = pdf_fixtures.open()
    p = doc.new_page(width=1224, height=792)
    p.insert_text((1080, 760), number, fontsize=18)
    p.insert_text((100, 700), "SCALE: 1/4\" = 1'-0\"", fontsize=8)
    p.insert_text((700, 100), "DOOR SCHEDULE", fontsize=10)
    for x, h in ((700, "MARK"), (760, "WIDTH"), (820, "HEIGHT"), (890, "TYPE")):
        p.insert_text((x, 120), h, fontsize=7)
    for i, (m, t) in enumerate((("101", "A"), ("102", "B"))):
        for x, v in ((700, m), (760, "3'-0\""), (820, "7'-0\""), (890, t)):
            p.insert_text((x, 134 + i * 12), v, fontsize=7)
    p.insert_text((700, 300), "PLUMBING FIXTURE SCHEDULE", fontsize=10)
    for x, h in ((700, "MARK"), (760, "DESCRIPTION")):
        p.insert_text((x, 320), h, fontsize=7)
    for i, (m, d) in enumerate((("P1", "LAVATORY"), ("P2", "WATER CLOSET"))):
        p.insert_text((700, 334 + i * 12), m, fontsize=7)
        p.insert_text((760, 334 + i * 12), d, fontsize=7)
    p.insert_text((700, 450), "FINISH LEGEND", fontsize=10)
    for x, h in ((700, "CODE"), (760, "DESCRIPTION")):
        p.insert_text((x, 470), h, fontsize=7)
    for i, (m, d) in enumerate((("CPT-2", "CARPET TILE"), ("RB-1", "RUBBER BASE"))):
        p.insert_text((700, 484 + i * 12), m, fontsize=7)
        p.insert_text((760, 484 + i * 12), d, fontsize=7)
    p.insert_text((100, 400), "OFFICE", fontsize=8)
    p.insert_text((150, 500), "101", fontsize=7)
    p.insert_text((180, 520), "CPT-2", fontsize=7)
    for xy in ((150, 450), (250, 450), (350, 450)):
        p.insert_text(xy, "P2", fontsize=7)
    p.insert_text((150, 560), "P1", fontsize=7)
    p.draw_rect((80, 380, 400, 600))
    doc.save(path)
    return path


RING = [[0.06, 0.48], [0.33, 0.48], [0.33, 0.76], [0.06, 0.76], [0.06, 0.48]]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "0")
    monkeypatch.setattr(config, "AGENT_TOKEN", AGENT)
    c = TestClient(main.app)
    c.pid = store.create_project("Free reader", "", "", "")["id"]
    with open(_plan(tmp_path / "up.pdf"), "rb") as fh:
        assert c.post(f"/api/projects/{c.pid}/upload", files={"files": ("set.pdf", fh, "application/pdf")}).status_code == 200
    assert put_ann(c, {"sheets": [{"sheet_id": "set.pdf", "units_per_px": 1 / 18.0}],
                       "conditions": [{"id": "c-f", "finish_tag": "UNASSIGNED", "flooring_type": "carpet", "measure_kind": "area"}],
                       "shapes": [{"id": "s1", "sheet_id": "set.pdf", "condition_id": "c-f", "measure_role": "floor_area",
                                   "verts_norm": RING}]}, c.pid).status_code == 200
    c.cookies.clear()
    c.h = {"X-Spline-Agent-Token": AGENT, "X-OTP-Connector": "opentakeoff-mcp/1.0.0"}
    c.base = f"/api/projects/{c.pid}"
    return c


def _post(c, route, body):
    r = c.post(f"{c.base}/canvas/{route}", headers=c.h, json=body)
    assert r.status_code == 200, (route, r.status_code, r.text[:400])
    return r.json()


def test_without_the_indexer_the_free_reader_answers_and_with_it_the_indexer_does(client, monkeypatch):
    assert served_reading.free_for(project_id=client.pid)
    assert served_reading.reader_for(client.pid) == "free_text_layer"
    out = agent_tools._with_reader(client.pid, "count_takeoff", {"status": "done"})
    assert out["reader"] == "free_text_layer" and "The Plan Indexer reads every sheet" in out["reader_note"]
    assert list(out)[:2] == ["reader", "reader_note"]
    assert agent_tools._with_reader(client.pid, "roof_takeoff", {})["reader"] == "free_linework"
    monkeypatch.setattr(kentucky_ai, "me", lambda force=False: {
        "signed_in": True, "account": None, "features": {n: n == "plan_indexer" for n in kentucky_ai.FEATURES},
        "teams": None, "error": None})
    plan_reading.forget()
    out = agent_tools._with_reader(client.pid, "count_takeoff", {"status": "done"})
    assert out["reader"] == "plan_indexer" and "reader_note" not in out


def test_count_takeoff_counts_the_text_layer_tags_and_leaves_the_schedule_row(client):
    out = _post(client, "count-takeoff", {"sheet_id": "set.pdf", "trade": "plumbing", "marks": [{"mark": "P2"}]})
    row = out["counts"][0]
    assert row["tags"] == 3 and row["in_schedule"] == 1 and out["proposed_count"] == 3


def test_trade_takeoff_reads_the_fixture_schedule_and_counts_its_tags(client):
    out = _post(client, "trade-takeoff", {"trade": "plumbing"})
    assert out["schedules"] and out["schedules"][0]["title"] == "PLUMBING FIXTURE SCHEDULE"
    assert out["descriptions"] == {"P1": "LAVATORY", "P2": "WATER CLOSET"}
    assert out["totals"].get("P2") == 3 and out["totals"].get("P1") == 1, out


def test_doors_and_painter_trim_read_the_door_schedule_from_the_text_layer(client):
    out = _post(client, "doors-windows-takeoff", {"sheet_id": "set.pdf"})
    assert out["doors"]["scheduled"] == 2 and out["schedules"][0]["title"] == "DOOR SCHEDULE"
    out = _post(client, "painter-trim-takeoff", {"sheet_id": "set.pdf"})
    assert out["schedules"] and out["schedules"][0]["title"] == "DOOR SCHEDULE"


def test_plan_finishes_reads_the_code_inside_the_room_and_names_the_reader(client):
    out = _post(client, "plan-finishes", {})
    assert out["reader"] == "free_text_layer" and "The Plan Indexer reads every sheet" in out["reader_note"]
    row = next(r for r in out["rows"] if r["shape_id"] == "s1")
    assert row["floor"] == ["CPT-2"], row


def test_wall_finish_ceiling_roof_and_systems_answer_without_402(client):
    _post(client, "wall-finish-takeoff", {"sheet_id": "set.pdf"})
    _post(client, "ceiling-takeoff", {"sheet_id": "set.pdf"})
    roof = _post(client, "roof-takeoff", {"sheet_id": "set.pdf", "pitch_in_12": 6})
    # the roof outline is read off the linework (the drawn 320 x 220 pt box at 1/9 ft per pt), free as before
    assert roof["status"] == "done" and abs(roof["areas"][0]["plan_sf"] - 869.14) < 1, roof
    r = client.get(f"{client.base}/canvas/systems", headers=client.h, params={"sheet": "set.pdf"})
    assert r.status_code == 200, r.text[:300]


def test_the_room_finish_schedule_reads_the_text_layer(client):
    out = _post(client, "room-finish-schedule", {"sheet_id": "set.pdf"})
    assert out["source"] == "sheet_text" and "note" in out          # no room finish schedule on this sheet: said


def test_schedule_plan_match_uses_the_free_reader_not_sheet_graph_unavailable(client):
    r = client.get(f"{client.base}/reading/schedule-plan-match", headers=client.h)
    assert r.status_code == 200, r.text[:300]
    out = r.json()
    reasons = {f.get("reason") for f in out["coverage"]["failed"]}
    assert "sheet_graph_unavailable" not in reasons and "plan_indexer_locked" not in reasons
    assert out["coverage"]["reader"] == "free_text_layer" and out["coverage"]["searched"] == ["set.pdf"]
    assert {row["tag"] for row in out["rows"]} >= {"101", "102", "P1", "P2"}
    r = client.get(f"{client.base}/reading/find-schedule", headers=client.h, params={"kind": "door"})
    assert r.status_code == 200 and r.json()["schedules"][0]["source"] == "text_layer", r.text[:300]


def test_the_record_questions_answer_from_the_text_layer(client):
    def ask(op, q, **kw):
        r = client.get(f"{client.base}/record-answer", headers=client.h, params={"op": op, "q": q, **kw})
        assert r.status_code == 200, r.text[:300]
        out = r.json()
        assert out["reader"] == "free_text_layer" and "The Plan Indexer reads every sheet" in out["reader_note"]
        return out
    out = ask("lookup_mark", "P2")
    assert out["status"] == "partial" and out["tag_count"] == 3
    assert out["schedule_rows"][0]["table"] == "PLUMBING FIXTURE SCHEDULE"
    assert out["schedule_rows"][0]["cells"]["DESCRIPTION"]["text"] == "WATER CLOSET"
    out = ask("schedule_facts", "door schedule")
    assert [s["row_count"] for s in out["schedules"]] == [2]
    out = ask("sheet_facts", "OFFICE")
    assert out["sheets"] == ["set.pdf"]
    out = ask("room_facts", "OFFICE")
    assert out["printed"] and out["printed"][0]["sheet"] == "set.pdf"
    out = ask("lookup_mark", "ZZ-99")
    assert out["status"] == "not_found_on_text_layer" and "not found" in out["say"]


def test_the_locked_message_sells_the_indexer_and_never_oversells_the_free_read():
    msg = kentucky_ai.FEATURES["plan_indexer"]["message"]   # founder 2026-12-07: the free read is thin; say so
    assert "needs the Plan Indexer" in msg and "missing" in msg and "for free:" not in msg and "one-call takeoffs" not in msg


def test_door_swings_come_from_the_open_source_door_reader_without_the_indexer(client, monkeypatch):
    import os_reading
    monkeypatch.setattr(os_reading, "doors", lambda pid, sheet, fpp=None: {"doors": [
        {"jamb_line_norm": [[0.5, 0.5], [0.5, 0.55]], "leaves": 1, "width_ft": 3.0, "confidence": 1.0}]})
    path = store.PROJECTS_DIR / client.pid / "source" / "set.pdf"
    got = served_reading.door_swings_doors(path, 0, 1 / 18.0)
    assert len(got) == 1 and got[0]["width_in"] == 36 and got[0]["kind"] == "swing"
    assert got[0]["reader"] == "free_door_swings" and got[0]["hand"] is None          # the hand is not guessed
    assert got[0]["at"] == [0.5 * 1224, 0.525 * 792]

    def unavailable(*a, **k):
        raise os_reading.Unavailable("no node")
    monkeypatch.setattr(os_reading, "doors", unavailable)
    with pytest.raises(kentucky_ai.PaidFeatureLocked):                 # not read here: said, never an empty answer
        served_reading.door_swings_doors(path, 0, 1 / 18.0)
