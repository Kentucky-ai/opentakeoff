"""Questions from the project record (engines/record_questions.py): real questions for the bid trades, noise left out."""
from modules.estimator_guide.engines import record_questions as RQ
from modules.estimator_guide.model import WorksheetModel


def _scope(trades, tables=5):
    return {"trades": trades, "tables_read": tables, "sheets_read": 9}


def _trade(t, title, keys, kind="plumbing_fixture", sheet_no="P-601"):
    return {"trade": t, "tables": [{"title": title, "kind": kind, "sheet_number": sheet_no, "rows": [{"key": k} for k in keys]}]}


def titles(found):
    return [f["title"] for f in found]


P_SET = {"entities": {"sheet:p1": {"facts": {"number": "P-101"}}, "sheet:a1": {"facts": {"number": "A-101"}}}}


def test_missing_schedule_is_asked_only_for_a_bid_trade():
    found = RQ.findings(P_SET, _scope([]), {"plumbing"})
    assert titles(found) == ["There is no plumbing fixture schedule in the set. What does the plumbing bid price from?"]
    assert RQ.findings({"entities": {}}, _scope([]), {"paint"}) == []          # paint has no schedule of its own to miss
    assert RQ.findings(P_SET, _scope([], tables=0), {"plumbing"}) == []   # nothing read yet: nothing to say


def test_missing_schedule_needs_that_trades_sheets_in_the_set():
    # a mechanical set with no E-sheets is not asked where the company's electrical bid prices from (trade walk 2026-12-11)
    m_set = {"entities": {"sheet:h1": {"facts": {"number": "H0.2"}}, "sheet:m1": {"facts": {"number": "M-101"}}}}
    assert RQ.findings(m_set, _scope([]), {"electrical"}) == []
    e_set = {"entities": {"sheet:e1": {"facts": {"number": "E1.01"}}}}
    assert len(RQ.findings(e_set, _scope([]), {"electrical"})) == 1


def test_missing_sheets_go_to_the_trade_that_reads_them():
    rec = {"entities": {}, "unresolved": [
        {"kind": "index_sheet_missing", "why": "The drawing index lists M1.0 MECHANICAL PLAN-GROUND LEVEL, which is not in the uploaded set."},
        {"kind": "index_sheet_missing", "why": "The drawing index lists S0.1 GENERAL NOTES, which is not in the uploaded set."}]}
    found = RQ.findings(rec, _scope([_trade("mechanical", "FAN SCHEDULE", ["EF-1"])]), {"mechanical"})
    assert len(found) == 1 and "M1.0 Mechanical Plan-Ground Level" in found[0]["context"]
    assert "S0.1" not in found[0]["context"]


def test_undrawn_tag_in_a_scheduled_family_is_asked_with_its_sheet():
    rec = {"entities": {
        "code:P-8": {"key": "P-8", "sources": [{"sheet_id": "p.pdf#3", "bbox_norm": [.1, .1, .12, .12], "text": "P-8"}]},
        "code:C33": {"key": "C33", "sources": [{"sheet_id": "p.pdf#4", "bbox_norm": [.1, .1, .12, .12]}]},
        "sheet:p.pdf#3": {"facts": {"number": "P-101"}}},
        "unresolved": [{"kind": "code_without_row", "entity_id": "code:P-8"}, {"kind": "code_without_row", "entity_id": "code:C33"}]}
    found = RQ.findings(rec, _scope([_trade("plumbing", "PLUMBING FIXTURE SCHEDULE", ["P-1", "P-2", "P-7"])]), {"plumbing"})
    assert titles(found) == ["P-8 is drawn on P-101 but the plumbing fixture schedule does not list it. What is P-8?"]
    assert found[0]["citations"][0]["bbox_norm"] == [.1, .1, .12, .12]


def test_a_sideways_table_read_as_codes_is_not_a_conflict_but_a_real_double_listing_is():
    conflicts = [
        {"about": "code:KW", "field": "definition", "values": [{"value": "RTU-G: 6.59"}, {"value": "RTU-G: 36"}]},
        {"about": "code:UHE2", "field": "definition", "values": [
            {"value": "LOCATION: RR 104", "source": {"sheet_id": "m.pdf#2", "bbox_norm": [.5, .1, .8, .12]}},
            {"value": "LOCATION: ADA RR 102", "source": {"sheet_id": "m.pdf#2", "bbox_norm": [.5, .12, .8, .14]}}]}]
    scope = _scope([_trade("mechanical", "UNIT HEATERS", ["UHE-1", "UHE-2"], kind="mechanical_equipment")])
    found = RQ.findings({"entities": {}, "conflicts": conflicts}, scope, {"mechanical"})
    assert titles(found) == ["UHE-2 is scheduled twice with a different location (RR 104 / ADA RR 102). Which is it?"]
    assert len(found[0]["citations"]) == 2


def test_fact_conflicts_need_the_trade_and_a_real_value():
    vapor = {"about": "fact:vapor_retarder", "values": [
        {"value": "15 mil", "qualifier": "architectural on grade: 15 MIL. VAPOR BARRIER", "source": {"sheet_id": "a.pdf#5"}},
        {"value": "polyethylene, 6 mil", "qualifier": "general on grade: 6-MIL POLYETHYLENE", "source": {"sheet_id": "g.pdf"}}]}
    insul = {"about": "fact:insulation", "values": [
        {"value": "R-13", "qualifier": "roof: DENSITY OF 0.9 PCF (MIN. R-13 THERMAL INSULATION RATING)"},
        {"value": "R-38", "qualifier": "roof: CEILING INSULATION (R-38 MIN.)"}]}
    rec = {"entities": {}, "conflicts": [vapor, insul]}
    assert titles(RQ.findings(rec, _scope([]), {"concrete", "insulation"})) == [
        "The drawings give the vapor retarder two ways (15 mil / polyethylene, 6 mil). Which governs?"]
    assert not [t for t in titles(RQ.findings(rec, _scope([]), {"electrical"})) if "vapor" in t]   # not the electrician's


def test_rooms_without_finish_are_one_question_and_skip_sheet_titles():
    ents = {f"room:{n}": {"label": lab, "sources": []} for n, lab in [("102", "102 CORRIDOR"), ("10", "10 PLUMBING PLAN"), ("103", "103 OFFICE")]}
    rec = {"entities": ents, "unresolved": [{"kind": "room_without_finish", "entity_id": k} for k in ents]}
    scope = _scope([_trade("flooring", "ROOM FINISH SCHEDULE", ["101"], kind="room_finish")])
    found = RQ.findings(rec, scope, {"flooring"})
    assert titles(found) == ["2 rooms have no floor finish in the finish schedule. What goes down there?"]
    assert "Plumbing Plan" not in found[0]["context"]


def test_sync_raises_cites_and_withdraws():
    m = WorksheetModel(project_id="p")
    rec = {"entities": {"sheet:a1": {"facts": {"number": "A-101"}}}, "unresolved": []}
    assert RQ.sync(m, rec, _scope([]), {"doors"}) is True
    q = next(q for q in m.questions if q.source == "engine:record")
    assert q.carried == "A" and q.status == "open" and len(q.options) == 3
    assert RQ.sync(m, rec, _scope([]), {"doors"}) is False            # nothing new
    assert RQ.sync(m, rec, _scope([_trade("doors", "DOOR SCHEDULE", ["1"], kind="door")]), {"doors"}) is True
    assert not [q for q in m.questions if q.source == "engine:record"]   # the schedule turned up: withdrawn
