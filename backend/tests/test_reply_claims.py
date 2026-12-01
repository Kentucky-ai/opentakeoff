"""Sheet numbers, quantities, counts and "placed / landed" claims in the answer vs this turn's results (reply_checks
unbacked_claims; audit 2026-10-27, D3). Fictional project: sheets A101A, A161A, E201, ID051."""
from types import SimpleNamespace as Block

import agent_tools
import plan_index
from reply_checks import Evidence, claims_caveat, claims_note, unbacked_claims

SHEETS = ["A101A", "A161A", "A501", "E201", "ID051"]
NONE_PROPOSED = {"status": "none_proposed", "sheet_id": "set.pdf#12", "proposed_count": 0, "proposed": [],
                 "refused": [{"room": f"{100 + i}", "why": "401 invalid agent token"} for i in range(31)]}
FLOOR_DONE = {"status": "done", "sheet_id": "set.pdf#12", "proposed_count": 3,
              "proposed": [{"condition_id": "c1", "finish": "LVT-1", "rooms": ["101", "102", "103"]}],
              "areas": [{"room": "101", "sf": 812.44}, {"room": "102", "sf": 1527.9}],
              "polygon": [[2340.0, 118.0], [3110.0, 118.0]]}


def ev(results=(), texts=(), receipts=()):
    return Evidence(results, texts, SHEETS, receipts)


def kinds(found):
    return [f["kind"] for f in found]


def test_a_sheet_number_that_is_not_in_the_project_is_flagged_and_real_ones_pass():
    found = unbacked_claims("The floors are on A116A, next to A161A and ID051.", ev())
    assert [(f["kind"], f["said"]) for f in found] == [("sheet", "A116A")]
    assert unbacked_claims("Sheet A-161A and A101A carry the rooms; see E201.", ev()) == []
    # not shaped like this project's sheets (a fixture type, a door tag): not judged
    assert unbacked_claims("Fixture type A1 and A12 are on the schedule.", ev()) == []
    # a sheet the person named or a tool returned (even a wrong one) may be repeated
    assert unbacked_claims("A999 is not in this set.", ev(texts=["take off A999"])) == []


def test_a_quantity_no_result_holds_is_flagged_even_when_a_vertex_has_the_number():
    found = unbacked_claims("LVT-1 comes to 2,340 SF on A161A.", ev([FLOOR_DONE]))
    assert [(f["kind"], f["said"]) for f in found] == [("quantity", "2,340 SF")]


def test_a_quantity_in_the_results_passes_with_formatting_variants():
    e = ev([FLOOR_DONE, '{"total_sf": 2340.34, "base_lf": 418.6}'])
    for said in ("2,340 SF", "2340 sf", "2,340.3 SF", "2340.34 sq ft", "812 SF", "1,528 square feet", "419 LF",
                 "418.6 linear feet", "about 2,300 SF"):
        assert unbacked_claims(f"Room total {said}.", e) == [], said
    assert kinds(unbacked_claims("Room total 2,400 SF.", e)) == ["quantity"]   # not a rounding of anything


def test_a_sum_passes_only_when_it_is_a_total_the_results_give():
    e = ev([{"rows": [{"sf": 812.44}, {"sf": 1527.9}]}])
    # the reply's own total of backed values is arithmetic the checker does itself; a wrong total is flagged
    assert unbacked_claims("812 SF + 1,528 SF = 2,340 SF.", e) == []
    assert kinds(unbacked_claims("812 SF + 1,528 SF = 2,400 SF.", e)) == ["quantity"]
    assert kinds(unbacked_claims("The floors total 2,340 SF.", e)) == ["quantity"]
    assert unbacked_claims("812 SF + 1,528 SF = 2,340 SF.", ev([{"rows": [{"sf": 812.44}, {"sf": 1527.9}],
                                                                  "total_sf": 2340.34}])) == []


def test_numbers_the_person_typed_and_quoted_passages_pass():
    assert unbacked_claims("Using your 1,200 SF for the lobby.", ev(texts=["the lobby is 1,200 SF"])) == []
    assert unbacked_claims('> Provide 5,000 SF of attic stock\n\nThe spec says "not less than 3 cartons per 1,000 SF".',
                           ev()) == []


def test_placed_31_rooms_over_a_takeoff_that_proposed_nothing_is_flagged():
    receipts = [{"tool": "floor_takeoff", "json": NONE_PROPOSED}]
    found = unbacked_claims("I placed 31 rooms on A161A as pencil for your review.", ev([NONE_PROPOSED], receipts=receipts))
    assert kinds(found) == ["success"]
    assert "proposed_count 0" in found[0]["why"] and "31 refused" in found[0]["why"]
    # saying what happened is not a claim of success
    for honest in ("Nothing was placed: all 31 rooms were refused.", "I placed 0 rooms; 31 writes were refused.",
                   "The rooms will be added once the takeoff can write."):
        assert unbacked_claims(honest, ev([NONE_PROPOSED], receipts=receipts)) == [], honest
    still = [{"tool": "floor_takeoff", "json": {"status": "still_running"}}]
    assert kinds(unbacked_claims("The rooms landed on the canvas.", ev(receipts=still))) == ["success"]


def test_a_success_count_must_be_what_the_writes_report():
    receipts = [{"tool": "floor_takeoff", "json": FLOOR_DONE}]
    assert unbacked_claims("I proposed 3 rooms on A161A.", ev([FLOOR_DONE], receipts=receipts)) == []
    found = unbacked_claims("I proposed 31 rooms on A161A.", ev([FLOOR_DONE, {"rooms_found": 31}], receipts=receipts))
    assert kinds(found) == ["success"]


def test_an_electrical_count_is_checked_against_the_tools_count():
    result = {"status": "done", "by_type": [{"symbol": "duplex receptacle", "count": 42}, {"symbol": "switch", "count": 17}]}
    assert unbacked_claims("E201 has 42 duplex receptacles and 17 switches.", ev([result])) == []
    found = unbacked_claims("E201 has 46 duplex receptacles and 17 switches.", ev([result]))
    assert [(f["kind"], f["said"]) for f in found] == [("count", "46 duplex receptacles")]
    assert unbacked_claims("Room 108 doors are hollow metal; level 3 fixtures are LED.", ev()) == []   # labels


def test_the_note_and_the_caveat_name_each_item():
    found = unbacked_claims("A116A has 2,340 SF. I placed 31 rooms on the canvas.",
                            ev(receipts=[{"tool": "floor_takeoff", "json": NONE_PROPOSED}]))
    assert kinds(found) == ["sheet", "quantity", "count", "success"]
    assert "2,340 SF" in claims_note(found) and "could not confirm" in claims_note(found)
    assert claims_caveat(found) == ("_Not confirmed by this turn's results: A116A; 2,340 SF; 31 rooms; "
                                    "'I placed 31 rooms on the canvas.'._")


# ── the v1 loop: one repair round, then the server line ────────────────────────────────────────────────────────────


WRONG = "I placed 31 rooms on A161A as pencil: 2,340 SF of LVT-1."
HONEST = "Nothing was proposed on A161A: all 31 room writes were refused. Ask me to run it again."


# ── v2: server-written replies are checked against their own results ───────────────────────────────────────────────

def test_a_total_the_reply_adds_up_and_a_unit_conversion_are_checked_not_flagged():
    """The model's own arithmetic over backed values is checked: a correct total of the listed quantities and SY from
    SF pass; a wrong total is still flagged."""
    ev = Evidence(results=[{"rooms": [{"sf": 1200.0}, {"sf": 800.5}]}])
    ok = "Office 1,200 SF and lobby 800.5 SF: 2,000.5 SF in all, about 222.3 SY."
    assert unbacked_claims(ok, ev) == []
    bad = unbacked_claims("Office 1,200 SF and lobby 800.5 SF: 2,100 SF in all.", ev)
    assert [f["said"] for f in bad] == ["2,100 SF"]
