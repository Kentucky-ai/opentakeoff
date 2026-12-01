"""Omissions in the answer vs this turn's answer-bearing evidence (reply_checks.omission_check; 2026-10-28). The record
composite or the full-text passages held the facts that answer the question and the reply left key ones out (a second
schedule row, a model number, a rating, a list member): one repair round naming each omitted item with its source,
shared with the source check (one retry per turn), then an "Also printed:" list appended in code. A single value
answered, off-subject evidence and boilerplate notes are never required. Fictional fixtures only; no customer data."""
from types import SimpleNamespace as Block

import agent_tools
import reply_checks
from reply_checks import omission_append, omission_check, omission_event, omission_note
from tests.test_project_record import project  # noqa: F401 - the fixture
from tests.test_reply_claims_absence import built  # noqa: F401 - the fixture (an indexed set printing a threshold)

FIXTURES = {"status": "ok", "query": "q", "want": "rows", "schedules": [
    {"schedule": "PLUMBING FIXTURE SCHEDULE", "sheet": "P-601", "row_count": 3, "rows": [
        {"row": "WC-1", "cells": {"MARK": "WC-1", "MANUFACTURER": "CONTOSO", "MODEL NO.": "CT-4410-FV",
                                  "REMARKS": "FLOOR MOUNTED WATER CLOSET, 1.28 GPF"}},
        {"row": "WC-2", "cells": {"MARK": "WC-2", "MANUFACTURER": "CONTOSO", "MODEL NO.": "CT-4420-WH",
                                  "REMARKS": "WALL HUNG WATER CLOSET, ADA HEIGHT"}},
        {"row": "LAV-1", "cells": {"MARK": "LAV-1", "MANUFACTURER": "FABRIKAM", "MODEL NO.": "FB-2210",
                                   "REMARKS": "WALL HUNG LAVATORY"}}]},
    {"schedule": "PLUMBING FIXTURE CONNECTION SCHEDULE", "sheet": "P-602", "row_count": 1, "rows": [
        {"row": "WC-1", "cells": {"FIXTURE": "WATER CLOSET", "MARK": "WC-1", "CW": "1\"", "WASTE": "4\"",
                                  "VENT": "2\""}}]}],
    "relevance": {"level": "on"}}
HEATER = {"status": "ok", "schedules": [{"schedule": "WATER HEATER SCHEDULE", "sheet": "P-603", "rows": [
    {"row": "WH-1", "cells": {"MARK": "WH-1", "MANUFACTURER": "NORTHWIND", "MODEL NO.": "NW-50T2",
                              "CAPACITY": "50 GAL", "KW": "4.5", "VOLTS": "208/1"}}]}]}
REBAR_OFF = {"status": "partial", "off_subject": True, "relevance": {"level": "off", "why": "it does not contain fan"},
             "off_subject_result": {"op": "schedule_facts", "returned": "FOOTING SCHEDULE S-101"},
             "schedules": [{"schedule": "FOOTING SCHEDULE", "sheet": "S-101", "rows": [
                 {"row": "F1", "cells": {"MARK": "F1", "SIZE": "3'-0\" X 3'-0\"", "REINF": "(4) #5 E.W."}}]}],
             "text_search": {"passages": [
                 {"kind": "sheet text", "sheet": "M-101", "text": "EF-1 EXHAUST FAN: 150 CFM AT 0.25\" SP, 120V"}]}}

WC1_FULL = "WC-1 on P-601 is a Contoso CT-4410-FV floor-mounted water closet."
WC1_BOTH = WC1_FULL + " Its connections on P-602 are 1\" cold water, 4\" waste and 2\" vent."


def decisions(res):
    return [(e["key"], e["where"].split(", ")[-1], e["decision"]) for e in res["items"]]


# ── what is checked and decided ───────────────────────────────────────────────────────────────────────────────────────

def test_a_second_schedule_row_left_out_is_an_omission_with_its_source():
    res = omission_check("What is fixture WC-1?", WC1_FULL, [FIXTURES])
    assert decisions(res) == [("WC-1", "P-601", "covered"), ("WC-1", "P-602", "omitted")]
    note = omission_note(res)
    assert note.startswith("[OpenTakeoff] Before this is shown") and "PLUMBING FIXTURE CONNECTION SCHEDULE, P-602" in note
    assert "CW 1\"" in note and "never add a fact" in note and "Drop text that does not answer" in note
    assert len(note) < 1200
    assert omission_check("What is fixture WC-1?", WC1_BOTH, [FIXTURES])["found"] is False


def test_an_answer_value_missing_from_an_item_the_reply_mentions_is_an_omission():
    res = omission_check("What is the water heater?", "WH-1 on P-603 is a 50 gallon Northwind heater.", [HEATER])
    assert [(o["label"], [v["value"] for v in o["missing"]]) for o in res["omitted"]] == [("WH-1", ["NW-50T2"])]
    assert omission_check("What is the water heater?", "WH-1 (P-603): Northwind NW 50T2, 50 gal.", [HEATER])["found"] is False


def test_a_single_value_question_answered_is_not_flagged():
    res = omission_check("What is the model number of WC-1?", "WC-1 is a Contoso CT-4410-FV (P-601).", [FIXTURES])
    assert decisions(res) == [("WC-1", "P-601", "covered"), ("WC-1", "P-602", "not required")] and not res["found"]
    res = omission_check("What is the model number of the water closet?", "It is a Contoso CT-4410-FV (P-601).",
                         [FIXTURES])
    # not flagged: either skipped as one value given, or each row checked (the concept map makes every water closet row
    # on subject) with the row the reply names covered
    assert not res["found"] and (res["skipped"] == "the question asks for one value and the reply gives it"
                                 or any(e["decision"] == "covered" for e in res["items"]))
    # the value asked, missing: flagged
    res = omission_check("What is the model number of WC-1?", "WC-1 is a Contoso floor-mounted water closet.", [FIXTURES])
    assert [(o["label"], [v["value"] for v in o["missing"]]) for o in res["omitted"]] == [("WC-1", ["CT-4410-FV"])]
    # a rating asked, written in another spelling
    assert not omission_check("What is the voltage of the water heater?", "WH-1 is 208/1, 4.5 kW.", [HEATER])["found"]


def test_off_subject_evidence_and_boilerplate_are_never_required():
    res = omission_check("What is exhaust fan EF-1?", "EF-1 on M-101 is an exhaust fan, 150 cfm at 0.25 in. SP, 120 V.",
                         [REBAR_OFF])
    # only the full-text passage is evidence (covered); the off-subject footing rows are not
    assert [(e["kind"], e["where"], e["decision"]) for e in res["items"]] == [("passage", "M-101", "covered")]
    assert not res["found"]
    assert all("F1" not in str(o) for o in res["omitted"])
    note = {"status": "ok", "notes": [{"heading": "GENERAL NOTES", "number": "4", "sheet": "G-001",
                                       "text": "ALL FIXTURES SHALL BE INSTALLED PER MANUFACTURER'S INSTRUCTIONS."}]}
    res = omission_check("What plumbing fixtures are scheduled?", "P-601 schedules WC-1, WC-2 and LAV-1.", [FIXTURES, note])
    assert not res["found"] and "G-001" not in str(res["items"])


def test_a_list_question_with_one_member_left_out_is_flagged():
    q = "What are the plumbing fixtures?"
    res = omission_check(q, "P-601 lists WC-1 (Contoso CT-4410-FV) and LAV-1 (Fabrikam FB-2210).", [FIXTURES])
    assert res["list"] and [(o["label"], o["where"], o["whole"]) for o in res["omitted"]] == \
        [("WC-2", "PLUMBING FIXTURE SCHEDULE, P-601", True)]
    assert omission_append(res).startswith("Also printed:\n- WC-2 — PLUMBING FIXTURE SCHEDULE, P-601: MANUFACTURER CONTOSO")
    assert not omission_check(q, "P-601 lists WC-1, WC-2 and LAV-1.", [FIXTURES])["found"]


def test_not_a_question_or_a_clarifying_reply_is_not_checked():
    assert omission_check("Take off the floors on A-101", "Done.", [FIXTURES])["skipped"] == "not a question"
    assert omission_check("What is fixture WC-1?", "Which WC-1 do you mean, P-601 or P-602?", [FIXTURES])["skipped"]


def test_the_check_never_raises_and_its_event_says_what_was_checked(monkeypatch):
    res = omission_check("What is fixture WC-1?", WC1_FULL, [FIXTURES])
    ev = omission_event(res, where="v1")
    assert ev["omitted"] == 1 and ev["checked"][1]["decision"] == "omitted" and ev["where"] == "v1"
    monkeypatch.setattr(reply_checks, "_evidence_items", lambda *a: 1 / 0)
    res = omission_check("What is fixture WC-1?", WC1_FULL, [FIXTURES])
    assert not res["found"] and res["skipped"].startswith("error: ZeroDivisionError")


# ── the v1 loop: one repair round (shared with the source check), then "Also printed:" in code ──────────────────────


def test_a_requirement_clause_of_the_note_the_reply_used_is_named_when_left_out():
    """Round 5, 2026-10-28: replies quoted the note they answered from and dropped its other requirements (the paint
    spec's sample area, a joist note's field-welding clause). Each requirement clause of the best passage that the
    reply does not use is named; clauses it uses are not."""
    from reply_checks import _clauses_missing, _content
    note = ("TANK STRAPS: PROVIDE TWO 3\" WIDE STEEL STRAPS AT UPPER AND LOWER THIRD OF TANK. PROVIDE SOLID BLOCKING "
            "BETWEEN STUDS AT EACH STRAP ELEVATION SPANNING AT LEAST TWO STUDS.")
    reply = "Two 3\" wide steel straps go around the tank at the upper and lower third, braced to the wall."
    got = _clauses_missing(note, set(_content(reply)))
    assert len(got) == 1 and "SPANNING AT LEAST TWO STUDS" in got[0]
    full = reply + " Solid blocking between studs at each strap elevation spans at least two studs."
    assert _clauses_missing(note, set(_content(full))) == []


def test_a_short_noun_phrase_query_is_checked_as_a_question():
    from reply_checks import omission_check
    res = omission_check("bolt spec for steel connections", "Bolts are per the notes.", [])
    assert res["skipped"] != "not a question"


def test_a_sheet_reads_note_clause_left_out_is_named():
    """Round 7, 2026-10-28: the omission check skipped read_sheet_text results ('lines') entirely, so a requirement the
    model read on the sheet and left out ('MAXIMUM 2 PIPES PER CONDUIT') was never named. The lines are passages of three;
    a requirement after a comma is its own clause."""
    from reply_checks import omission_check
    lines = [{"text": t} for t in ["KEYED NOTES:", "1. PROVIDE (2) 2\" CONDUITS IN NEAREST WALL FOR EVERY POKE-THRU DEVICE,",
                                   "MAXIMUM 2 PIPES PER CONDUIT, ROUTE TO ACCESSIBLE CEILING.",
                                   "2. ALL DATA CABLING SHALL BE CAT 6A PLENUM RATED."]]
    res = {"sheet": "T-701", "lines": lines}
    q = "what conduit is required at the poke-thru devices?"
    short = 'T-701 keyed note 1: provide (2) 2" conduits in the nearest wall for every poke-thru device.'
    got = omission_check(q, short, [res])
    assert [m["value"] for o in got["omitted"] for m in o["missing"]] == ["MAXIMUM 2 PIPES PER CONDUIT"]
    full = short + " Maximum 2 pipes per conduit, routed to an accessible ceiling."
    assert omission_check(q, full, [res])["omitted"] == []


def test_code_written_additions_are_statements_with_a_sheet_never_scraps():
    """Round 7, 2026-10-28: 'Also printed: - this turn's results: "CLEANOUT TO GRADE"' and a sentence replaced by
    'The set says: "EXPANSION JOINT COVER PLATE,"'."""
    from reply_checks import omission_append, polarity_replace
    scrap = {"omitted": [{"label": "", "where": "this turn's results", "body": '"CLEANOUT TO GRADE"', "whole": True,
                          "kind": "passage"}]}
    assert omission_append(scrap) == ""
    real = {"omitted": [{"label": "", "where": "P-501", "body": '"16 IN SQUARE CONCRETE PAD AROUND CLEANOUT TO GRADE"',
                         "whole": True, "kind": "passage"}]}
    assert omission_append(real).startswith("Also printed:")
    sent = "Both sheets say seismic joint, see specifications."
    assert polarity_replace(sent, [{"span": (0, len(sent)), "source": "EXPANSION JOINT COVER PLATE,", "sheet": "A521"}]) == sent


def test_a_tools_raw_object_is_never_a_code_written_addition():
    import reply_checks as rc
    raw = {"whole": True, "where": "{'text': 'SS-2', 'bbox': [0.6, 0.06, 0.62, 0.07], 'sheet': 'hgt (x.pdf#32)'}",
           "body": "CIRCUIT REQUIREMENTS #12; CIRCUIT REQUIREMENTS 4\"", "label": ""}
    assert not rc._substantial(raw)
    ok = {"whole": True, "where": "E601", "body": "FACP ON PANEL C(E) CIRCUIT 8, 20A/1P RED LOCKABLE BREAKER", "label": ""}
    assert rc._substantial(ok)
