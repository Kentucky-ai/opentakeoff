"""The relevance gate on record composites and its full-text fallback (2026-10-28): the question's subject extracted in
code, a composite result that does not contain it marked off_subject (never rendered as the answer, never handed to the
model as covering the question), and one bounded full-text search over every indexed text for the subject. Also the
routing classes: demolition / existing conditions, detail and construction questions that never start a takeoff, a
spec answer from another section's scope, and code-summary values whose units do not fit. Fictional fixtures
(tests/test_project_record.py plus in-test pages and results); no customer data."""
import gzip
import json

import pytest

from tests.test_project_record import SHA, project  # noqa: F401 - the fixture


def _add_lines(d, lines_by_page: dict):
    """Append printed lines to the fixture's indexed pages (page number -> [text...]), as the plan index stores them."""
    path = d / "index" / "pages" / f"{SHA}.v1.json.gz"
    doc = json.loads(gzip.decompress(path.read_bytes()))
    for p in doc["pages"]:
        for text in lines_by_page.get(p["page"], ()):
            i = len(p["items"])
            p["items"].append([text, .1, .5 + i * .01, .6, .51 + i * .01])
            p["lines"].append([text, [[i, 0, len(text)]], -1])
    path.write_bytes(gzip.compress(json.dumps(doc).encode()))


REBAR = {"status": "ok", "query": "q", "want": "rows", "schedules": [
    {"schedule": "FOOTING REINFORCING SCHEDULE", "sheet": "S-101", "row_count": 1, "keys": ["F1"],
     "rows": [{"row": "F1", "cells": {"MARK": "F1", "BARS": "(4) #5 E.W.", "SPACING": "12 IN"}}]}], "sources": []}


# ── the gate: what the result must contain ───────────────────────────────────────────────────────────────────────────

def test_a_product_name_the_result_does_not_contain_is_off_subject():
    from agent_v2 import record
    subject = record.subject_terms("What's the translucent panel system?")
    assert subject["words"] == ["translucent"] and "panel" in subject["common"]
    rel = record.relevance(None, "schedule_facts", REBAR, subject)
    assert rel["level"] == "off" and "translucent" in rel["why"]


def test_a_mark_the_result_does_not_contain_is_off_subject_and_a_missing_field_is_partial():
    from agent_v2 import record
    res = {"status": "ok", "query": "WC-2", "matches": [{"mark": "WC-1", "schedule_rows": [
        {"schedule": "PLUMBING FIXTURE SCHEDULE", "sheet": "P-601", "row": "WC-1",
         "cells": {"MARK": "WC-1", "DESCRIPTION": "WATER CLOSET", "MODEL": "ACME 100"}}]}]}
    off = record.relevance(None, "lookup_mark", res, record.subject_terms("What is WC-2?"))
    assert off["level"] == "off" and "WC-2" in off["why"]
    on = record.relevance(None, "lookup_mark", res, record.subject_terms("What is WC-1?"))
    assert on["level"] == "on"
    # the item is there but not the field asked for: partial, never complete
    part = record.relevance(None, "lookup_mark", res, record.subject_terms("What's the flush valve of WC-1?"))
    assert part["level"] == "partial" and "flush" in part["missing"]


def test_a_discipline_mismatch_is_off_subject(project):   # noqa: F811
    from agent_v2 import record
    pid, _ = project
    # P-1 found, but only as a paint code on an architectural finish schedule: not the plumbing fixture asked
    res = {"status": "ok", "query": "P-1", "matches": [{"mark": "P-1", "family": "paint", "schedule_rows": [
        {"schedule": "ROOM FINISH SCHEDULE", "sheet": "A-601", "row": "101", "cells": {"ROOM NO": "101", "WALLS": "P-1"}}]}]}
    subject = record.subject_terms("What's the plumbing fixture P-1?", project_id=pid)
    assert subject["disciplines"] == ["plumbing"] and subject["marks"] == ["P-1"]
    rel = record.relevance(pid, "lookup_mark", res, subject)
    assert rel["level"] == "off" and "architectural" in rel["why"] and "plumbing" in rel["why"]
    # the same mark from a plumbing sheet passes
    res["matches"][0]["schedule_rows"][0]["sheet"] = "P-601"
    res["matches"][0]["family"] = "plumbing"
    assert record.relevance(pid, "lookup_mark", res, subject)["level"] == "on"


def test_the_question_words_echoed_by_a_result_are_not_evidence():
    from agent_v2 import record
    res = {"status": "partial", "query": "What's the translucent panel system?", "say": "translucent panel system",
           "missing": ["translucent"], "schedules": [{"schedule": "PANEL LP-1", "sheet": "E-601", "rows": []}]}
    assert record.relevance(None, "schedule_facts", res, record.subject_terms(res["query"]))["level"] == "off"


# ── off-subject results and the full-text fallback ───────────────────────────────────────────────────────────────────

def test_an_off_subject_composite_is_never_the_answer_and_the_fallback_quotes_the_page(project, monkeypatch):   # noqa: F811
    from agent_v2 import record
    pid, d = project
    _add_lines(d, {1: ["TRANSLUCENT WALL PANEL SYSTEM: FABRIKAM DAYLIGHT 2-3/4 IN. INSULATED"]})
    monkeypatch.setattr(record, "_answer", lambda *a, **k: json.loads(json.dumps(REBAR)))
    q = "What's the translucent panel system?"
    res = record.answer(pid, "schedule_facts", q, {}, question=q)
    assert res["off_subject"] and res["status"] == "partial"
    dumped = json.dumps(res)
    assert "(4) #5" not in dumped and "12 IN" not in dumped          # the off-subject rows are not handed over
    assert not record.answered_in_code("schedule_facts", res)
    ts = res["text_search"]
    assert ts["passages"] and ts["passages"][0]["sheet"] == "A-101" and "FABRIKAM DAYLIGHT" in ts["passages"][0]["text"]
    note = record.handoff_note("schedule_facts", q, res, record.classify(q), None)
    assert "OFF SUBJECT" in note and "NOT the answer" in note and "FABRIKAM DAYLIGHT" in note
    assert "Quote or cite ONLY these passages" in note and "(4) #5" not in note
    assert "answer from the full-text passages above only" in note


def test_a_mark_matches_any_spelling_but_not_a_model_number():
    from agent_v2 import textsearch
    rx = textsearch._mark_rx("WC-1")
    assert all(rx.search(t) for t in ("WC-1", "WC1", "WC 1", "WC-01", "SEE WC-1."))
    assert not any(rx.search(t) for t in ("WC-12", "AWC-1", "WC1-500"))
    assert textsearch.word_rx("SPRINKLERED").search("AUTOMATICSPRINKLERSYSTEM")     # glued text, stem
    assert textsearch.word_rx("bars").search("42\" GRAB BAR")


# ── routing classes ──────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "What gets demolished on this project?", "Is the existing toilet partition being removed?",
    "Which doors are salvaged for re-use?", "What flooring is removed in room 101?",
    "Is the existing carpet in the lobby to remain?", "What existing ceilings remain?"])
def test_demolition_and_existing_conditions_are_their_own_topic_never_the_finish_reader(text):
    from agent_v2 import record
    c = record.classify(text, ["LOBBY", "OFFICE"])
    assert (c["class"], c["kind"], c["op"]) == ("lookup", "demolition", "text_search"), c
    assert not c["write"] and not record.write_allowed(text)


@pytest.mark.parametrize("text", [
    "What does the base detail show?", "What does detail 4/A-521 show at the floor transition?",
    "How is the wall base installed at the casework?", "What does the roof edge detail call out for the flashing?",
    "What's shown in the typical partition detail?", "What are the stair stringers made of?",
    "How is the roof curb flashed?", "What does the wall section at the metal wall panel show?"])
def test_a_question_about_what_a_detail_shows_or_how_an_item_is_built_never_starts_a_takeoff(text):
    from agent_v2 import record
    c = record.classify(text)
    assert c["class"] == "lookup" and not c["write"], c
    assert record.write_allowed(text) is False
    assert c["args"].get("graphics")


def test_explicit_takeoff_and_quantity_asks_still_write():
    from agent_v2 import record
    for text in ("measure the wall base shown in detail 2/A-501", "take off the walls on A101", "draw the base on A101"):
        assert record.classify(text)["write"], text


def test_a_material_question_reads_the_full_text_instead_of_a_trade_route():
    from agent_v2 import record
    for text in ("What gypsum board is used on the new walls?", "What sealant is used at the window perimeter?",
                 "What insulation goes in the exterior walls?", "Who provides the paper towel dispenser?"):
        c = record.classify(text)
        # a recorded fact topic (the insulation each discipline names) is as good as the full text: both are gated and
        # fall back to the full text when they hold nothing on the subject; never a trade route or a write
        assert c["class"] == "lookup" and c["op"] in ("text_search", "schedule_facts", "project_facts") and not c["write"], (text, c)


def test_the_specific_fact_topic_wins_over_generic_design_criteria():
    from agent_v2 import record
    assert record.classify("What are the sprinkler design criteria?")["args"]["topic"] == "sprinkler"
    assert record.classify("What are the design snow and wind loads?")["args"]["topic"] == "loads"
    assert record.classify("What's the sprinkler design density?")["args"]["topic"] == "sprinkler"


def test_code_summary_values_whose_units_do_not_fit_the_quantity_are_dropped():
    from agent_v2 import record
    res = {"status": "ok", "composite": "project_facts", "facts": [
        {"topic": "occupant_load", "value": "36", "unit": "in", "sheet_no": "G-002"},
        {"topic": "occupant_load", "value": "36\"", "unit": "", "sheet_no": "G-002"},
        {"topic": "occupant_load", "value": "59", "unit": "", "sheet_no": "G-002"},
        {"topic": "wind", "value": "110", "unit": "mph", "sheet_no": "S-001"},
        {"topic": "wind", "value": "12", "unit": "ft", "sheet_no": "S-001"}]}
    out = record.typed_facts(res)
    assert [(f["topic"], f["value"]) for f in out["facts"]] == [("occupant_load", "59"), ("wind", "110")]
    assert len(out["dropped_by_units"]) == 3
    only_bad = record.typed_facts({"status": "ok", "facts": [{"topic": "occupant_load", "value": "36", "unit": "in"}]})
    assert only_bad["status"] == "partial" and only_bad["facts"] == []


def test_a_demolition_question_hands_the_model_the_demolition_passages(project):   # noqa: F811
    from agent_v2 import record
    pid, d = project
    _add_lines(d, {1: ["DEMOLITION NOTE 4: REMOVE EXISTING VCT AND MASTIC IN ROOM 101", "NEW CPT-1 IN OFFICE"]})
    q = "What flooring is removed in room 101?"
    c = record.classify(q)
    res = record.answer(pid, c["op"], c["arg"], c["args"], question=q)
    assert res["status"] == "partial" and not record.answered_in_code(c["op"], res)
    assert "REMOVE EXISTING VCT" in res["text_search"]["passages"][0]["text"]
    assert "answer from the full-text passages above only" in record.handoff_note(c["op"], c["arg"], res, c, None)


def test_a_partial_result_makes_the_full_text_look_for_what_it_missed_first():
    # a room answer that matched the room's name but not the item asked: the fallback's passages must print the item;
    # a passage printing only the room's name never qualifies, and one printing the item outranks the rest
    from agent_v2 import textsearch
    subject = {"marks": [], "words": ["dishwasher", "break"], "common": ["room"], "sequence": ["dishwasher", "break", "room"],
               "focus": ["dishwasher"]}
    room_only = [("word", "break"), ("common", "room")]
    item = [("word", "dishwasher")]
    assert not textsearch.qualifies(room_only, subject)
    assert textsearch.qualifies(item, subject)
    assert textsearch._score(item, "DISHWASHER - ADA HEIGHT", subject) > textsearch._score(room_only, "BREAK ROOM", subject)
    # without a focus (an off-subject or empty result) the whole subject still qualifies a passage
    plain = {k: v for k, v in subject.items() if k != "focus"}
    assert textsearch.qualifies(room_only, plain)


def test_a_project_question_no_rule_claims_goes_to_its_schedule_or_the_full_text(monkeypatch):
    # a question that names a scheduled item no item-type rule knows ("sprinkler heads") reads that schedule; another
    # project question with a subject reads the gated full text; small talk stays with the model
    from agent_v2 import record
    doc = {"entities": {"schedule:s1": {"id": "schedule:s1", "kind": "schedule",
                                        "facts": {"title": "SPRINKLER HEAD SCHEDULE", "kind": "fire_sprinkler"}}}}
    monkeypatch.setattr(record, "_record_doc", lambda pid: doc)
    c = record.classify("What temperature rating are the sprinkler heads in the machine room?", project_id="p")
    assert (c["class"], c["op"], c["write"]) == ("lookup", "schedule_facts", False), c
    c = record.classify("What color is the exterior trellis?", project_id="p")
    assert (c["class"], c["op"], c["write"]) == ("lookup", "text_search", False), c
    for small_talk in ("what can you do?", "hi there"):
        assert record.classify(small_talk, project_id="p")["class"] == "other"


def test_ids_and_echoed_words_are_not_evidence_and_each_joined_subject_needs_its_match():
    """Round 6, 2026-10-28: "concession ceiling material and attic access?" was rated on: the result echoed its search
    words, the file name 'liberty-concession.pdf#19' counted as 'concession', and the attic-access note satisfied the
    whole question. Ids and echoes are not evidence; each joined subject needs its own match."""
    from agent_v2 import record
    res = {"status": "ok", "words": ["ATTIC", "ACCESS", "CEILING", "MATERIAL", "CONCESSION"],
           "mentions": [{"kind": "detail_callout", "text": "COORDINATE BLOCKING FOR ATTIC ACCESS.",
                         "sheet_id": "liberty-concession.pdf#19"}]}
    sub = {"text": "concession ceiling material and attic access?", "marks": [], "refs": [], "sheets": [],
           "words": ["concession", "attic", "access"], "common": ["ceiling", "material"], "disciplines": []}
    got = record.relevance(None, "product_facts", res, sub)
    assert got["level"] == "partial" and {"concession", "ceiling", "material"} <= set(got["missing"])


def test_a_noun_phrase_ask_is_a_question_and_a_courtesy_is_not():
    from agent_v2.record import _NOUN_ASK
    assert _NOUN_ASK("column anchor rods - projection, washers, grout under the base plate")
    assert _NOUN_ASK("rough-in for the exterior wall cameras")
    for t in ("thanks, that works", "ok do the flooring takeoff on A101", "we need the door counts", "great",
              "Looks good. Now the ceilings.", "looks good", "that is wrong", "you missed one"):
        assert not _NOUN_ASK(t), t


def test_how_many_each_one_needs_is_a_requirement_not_a_count():
    from agent_v2 import record
    for q in ("how many fasteners does each sign get", "how many anchors per bracket",
              "how many hinges does a door need"):
        assert record.classify(q)["op"] != "count_facts", q
    for q in ("how many exit signs on the first floor", "how many receptacles per room", "how many new manholes?"):
        assert record.classify(q)["op"] == "count_facts", q


def test_a_note_carries_the_rest_of_its_block_neighbours_first():
    from agent_v2 import retrieval
    notes = [{"heading": "GENERAL DEVELOPMENT NOTES", "key": str(k), "text": f"NOTE {k} TEXT"} for k in range(1, 16)]
    rest = retrieval.note_block(notes[11], notes)
    keys = [r.split(".")[0] for r in rest]
    assert "12" not in keys and keys[:2] in (["11", "13"], ["13", "11"])
    assert len(keys) == 14


def test_a_sheet_line_carries_the_lines_printed_in_its_column():
    from agent_v2 import retrieval
    texts = ["2. ALL WALLS TO BE PAINTED PT1.", "3. ALL DOOR FRAMES PAINTED PT5.", "4. FLOORING TRANSITIONS AT CENTERLINE "
             "OF DOOR.", "KEYNOTES"]
    boxes = [[0.10, 0.20, 0.30, 0.21], [0.10, 0.22, 0.30, 0.23], [0.10, 0.24, 0.30, 0.25], [0.60, 0.20, 0.70, 0.21]]
    units = [{"text": t, "bbox_norm": b, "_end": b} for t, b in zip(texts, boxes)]
    retrieval._layout_blocks(units)
    assert units[1]["near"][:2] in ([texts[0], texts[2]], [texts[2], texts[0]])
    assert all("KEYNOTES" not in n for n in units[1]["near"]) and "near" not in units[3]


def test_a_question_about_the_documents_is_never_an_edit_or_takeoff():
    from agent_v2 import record
    for q in ("can we use PVC for DWV inside? and what water pipe", "split system condenser on the roof - how is it mounted",
              "acoustical light fixtures in the teen area?", "turf area base section at concrete edge"):
        c = record.classify(q)
        assert c["class"] != "action" and not c["write"], q
    for q in ("take off the flooring on A101", "how much wall base in the classrooms", "can you measure the corridor carpet",
              "add a condition for VCT", "floor area of the gym", "do the base and transitions"):
        assert record.classify(q)["class"] == "action", q


def test_a_rooms_ceiling_tag_printed_under_its_name_is_handed_with_it(project):   # noqa: F811
    """Held-out set 29: "and its ceiling?" read the ceiling plan four times; the tag under the room's name answers it.
    The hand-off search carries the lines printed with the name (formerly a separate pre-question ceiling note)."""
    from agent_v2 import record, retrieval
    pid, d = project
    _add_lines(d, {1: ["HAM RADIO/COMM", "GB", "10'-0\" A.F.F."]})
    got = retrieval.search(pid, record.subject_terms("What is the ceiling in the ham radio room?"))
    hit = next(p for p in got["passages"] if "HAM RADIO" in p["text"] or "HAM RADIO" in " ".join(p.get("block", {}).get("notes") or []))
    assert "A.F.F." in json.dumps(hit)


def test_a_question_about_two_things_hands_each_parts_passages(monkeypatch):
    """A question about several things is searched part by part and the parts' passages are taken in turn with the
    whole question's, so one part never crowds out another ("construction type + sprinklered?")."""
    from agent_v2 import retrieval
    lanes = {"What is the construction type?": [{"unit": 1, "text": "TYPE VB"}, {"unit": 7, "text": "CONSTRUCTION TYPE"}],
             "Is it sprinklered?": [{"unit": 9, "text": "SPRINKLERED: YES"}]}
    monkeypatch.setattr(retrieval, "search", lambda pid, sub, **kw: {"passages": lanes[sub["text"]], "terms": [sub["text"]]})
    whole = {"passages": [{"unit": 1, "text": "TYPE VB"}, {"unit": 2, "text": "OCCUPANCY B"}, {"unit": 3, "text": "AREA"}],
             "terms": ["construction"]}
    got = retrieval._by_part("p", whole, list(lanes), [], 4)
    assert [p["unit"] for p in got["passages"]] == [1, 9, 2, 7] and got["count"] == 4


def test_a_passage_that_sends_you_to_another_sheet_brings_that_sheets_passage(project):   # noqa: F811
    """"BASE AT RUBBER FLOORING: SEE A-601" — the base product is on the sheet the note refers to."""
    from agent_v2 import record, retrieval
    pid, d = project
    _add_lines(d, {1: ["RUBBER BASE AT RESILIENT FLOORING: SEE A-601"], 2: ["RUBBER BASE: 4 INCH COVED, ROPPE 700 SERIES"]})
    got = retrieval.search(pid, record.subject_terms("What rubber base goes at the resilient flooring?"), limit=1)
    assert "SEE A-601" in got["passages"][0]["text"]
    via = [p for p in got["passages"] if p.get("via")]
    assert via and via[0]["via"] == "referred to as A-601" and via[0]["sheet"] == "A-601"
