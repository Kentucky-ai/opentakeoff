"""Absence claims and inverted paraphrases in the answer vs the set's own text (reply_checks.check_absence,
polarity_mismatches; 2026-10-28). "No X is specified / the set doesn't name X / the only X is Y" is checked with the
bounded full-text search: a passage that prints X contradicts it (one repair round with the passages, then the sentence
is replaced in code); a correct absence, a document the set only refers to and a sheet only the drawing index lists are
left alone. Fictional fixtures (tests/test_project_record.py plus in-test lines); no customer data."""
from types import SimpleNamespace as Block

import pytest

import agent_tools
import plan_index
import reply_checks
from reply_checks import (absence_claims, absence_note, absence_replace, check_absence, polarity_mismatches,
                          source_check, source_note, source_replace)
from tests.test_project_record import project  # noqa: F401 - the fixture
from tests.test_record_relevance import _add_lines

THRESHOLD = "THRESHOLD AT CARPET TO TILE: SCHLUTER RENO-T ALUMINUM, SATIN FINISH"
HEADS = ["PENDENT SPRINKLER HEAD - CHROME, QUICK RESPONSE", "SIDEWALL SPRINKLER HEAD - WHITE, AT CORRIDOR"]
GEOTECH = "FOUNDATIONS PER GEOTECHNICAL REPORT BY FABRIKAM SOILS, DATED 03/2025"


@pytest.fixture
def built(project, monkeypatch):   # noqa: F811
    from project_record import storage
    pid, d = project
    _add_lines(d, {1: [THRESHOLD, *HEADS, GEOTECH]})
    storage.ensure(d)
    monkeypatch.setattr(plan_index, "summary", lambda p, **kw: {"sheets": [{"sheet_no": s} for s in ("A-101", "A-601", "E-601")]})
    return pid, d


def decisions(res):
    return [(c["subject"], c["decision"]) for c in res["checked"]]


# ── what counts as an absence claim ────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, subject", [
    ("No dishwasher model is specified in the set.", "dishwasher model"),
    ("The set doesn't name a threshold product.", "threshold product"),
    ("Framing is not specified anywhere in the drawings.", "Framing"),
    ("I couldn't find the toilet accessory manufacturer.", "toilet accessory manufacturer"),
    ("There's no schedule for the toilet accessories.", "toilet accessories"),
    ("The door schedule lists no threshold.", "threshold"),
    ("Sheet A-501 isn't in the uploaded set.", "Sheet A-501"),
    ("The geotechnical report itself isn't uploaded.", "geotechnical report"),
    ("- **Dishwasher model:** not specified", "Dishwasher model"),
    ("None of the sheets show a lintel schedule.", "lintel schedule"),
])
def test_absence_claims_are_found_with_their_subject(text, subject):
    got = absence_claims(text)
    assert [c["subject"] for c in got] == [subject]


@pytest.mark.parametrize("text", ["There is no change to the takeoff.", "No tool calls were needed.",
                                  "Nothing was placed on A-101: the writes were refused.", "Is no threshold specified?",
                                  "The note says \"NO SMOKING IN THE BUILDING\"."])
def test_ordinary_negations_are_not_absence_claims(text):
    assert absence_claims(text) == []


def test_a_table_cell_and_an_only_claim_are_found():
    table = "| Item | Model |\n|---|---|\n| Dishwasher | not specified |\n| Range | GE JB645 |"
    assert [(c["kind"], c["subject"]) for c in absence_claims(table)] == [("label", "Dishwasher Model")]
    got = absence_claims("The only sprinkler head on A-101 is the pendent head.")
    assert [(c["kind"], c["subject"], c["value"]) for c in got] == [("only", "sprinkler head", "pendent head")]


# ── decisions on a fictional indexed set ───────────────────────────────────────────────────────────────────────────

def test_a_contradicted_absence_claim_carries_the_passage(built):
    pid, _ = built
    res = check_absence("Carpet is CPT-1. No threshold product is specified in the set.", pid)
    assert decisions(res) == [("threshold product", "contradicted")]
    p = res["contradicted"][0]["passages"][0]
    assert p["sheet"] == "A-101" and "SCHLUTER RENO-T" in p["text"]
    note = absence_note(res["contradicted"])
    assert note.startswith("[OpenTakeoff] Before this is shown") and "SCHLUTER RENO-T" in note and "A-101" in note


def test_a_correct_absence_is_untouched(built):
    pid, _ = built
    reply = "No zinc anode is specified in the set."
    res = source_check(reply, pid)
    assert decisions(res["absence"]) == [("zinc anode", "stands")] and not res["found"]
    assert source_replace(reply, res) == reply


def test_only_the_words_that_name_the_subject_contradict_it(built):
    """A passage printing "threshold" does not contradict "no threshold sealant is specified": every distinctive word."""
    pid, _ = built
    res = check_absence("No threshold sealant is specified in the set.", pid)
    assert decisions(res) == [("threshold sealant", "stands")]


def test_an_only_claim_is_contradicted_by_another_type(built):
    pid, _ = built
    res = check_absence("The only sprinkler head on A-101 is the pendent head.", pid)
    assert decisions(res) == [("sprinkler head", "contradicted")]
    alt = res["contradicted"][0]["passages"]
    assert [p["alternative"] for p in alt] == ["SIDEWALL"] and "SIDEWALL SPRINKLER HEAD" in alt[0]["text"]
    fixed = absence_replace("The only sprinkler head on A-101 is the pendent head.", res["contradicted"])
    assert fixed.startswith("The set also prints other sprinkler head than pendent head: A-101 — \"SIDEWALL")


def test_an_only_claim_that_is_true_stands(built):
    pid, _ = built
    res = check_absence("The only threshold on A-101 is the Schluter RENO-T.", pid)
    assert decisions(res) == [("threshold", "stands")]


def test_a_document_the_set_only_refers_to_is_not_contradicted(built):
    pid, _ = built
    res = check_absence("The geotechnical report itself isn't uploaded; the foundation note refers to it.", pid)
    assert decisions(res) == [("geotechnical report", "stands")]
    assert "not uploaded" in res["checked"][0]["why"]
    # ...but "no geotechnical report is referenced" is contradicted by the reference itself
    res = check_absence("No geotechnical report is referenced in the set.", pid)
    assert decisions(res) == [("geotechnical report", "contradicted")]
    assert "FABRIKAM SOILS" in res["contradicted"][0]["passages"][0]["text"]


def test_a_sheet_is_judged_against_the_inventory_uploaded_vs_index():
    rec = {"entities": {"sheet:set.pdf": {"kind": "sheet", "facts": {"number": "A-101", "title": "FIRST FLOOR PLAN"}},
                        "sheet:set.pdf#2": {"kind": "sheet", "facts": {"number": "A-601", "title": "FINISH SCHEDULES"}}},
           "parts": {"plans": {"inventory": {"index": {"entries": [
               {"number": "A-101", "title": "FIRST FLOOR PLAN", "listed_on": "G-001", "in_set": True},
               {"number": "A-501", "title": "DETAILS", "listed_on": "G-001", "in_set": False}]}}}}}
    kw = {"rec": rec, "project_dir": "/nonexistent"}
    res = check_absence("Sheet A-501 isn't in the uploaded set.", None, **kw)
    assert decisions(res) == [("Sheet A-501", "stands")] and res["checked"][0]["why"].startswith("listed in the drawing index")
    res = check_absence("Sheet A-601 isn't in the uploaded set.", None, **kw)
    assert decisions(res) == [("Sheet A-601", "contradicted")]
    assert res["contradicted"][0]["passages"][0]["text"] == "A-601 FINISH SCHEDULES"
    res = check_absence("The drawing index doesn't list A-501.", None, **kw)
    assert decisions(res) == [("A-501", "contradicted")] and res["contradicted"][0]["passages"][0]["sheet"] == "G-001"


def test_a_claim_the_reply_attributes_itself_stands(built):
    pid, _ = built
    reply = "The finish schedule doesn't list a threshold; A-101 calls out the threshold as Schluter RENO-T."
    res = check_absence(reply, pid)
    assert [d for _s, d in decisions(res)] == ["stands"]


def test_this_turns_tool_results_contradict_too(built):
    pid, _ = built
    results = [{"rows": [{"sheet": "A-601", "text": "DISHWASHER DW-1: BOSCH SHX88 MODEL 800 SERIES"}]}]
    res = check_absence("No dishwasher model is specified in the set.", pid, results)
    assert decisions(res) == [("dishwasher model", "contradicted")]
    assert res["contradicted"][0]["passages"][0]["kind"] == "tool result"
    # the question's own words echoed back are never evidence
    res = check_absence("No dishwasher model is specified in the set.", pid, [{"query": "dishwasher model"}])
    assert decisions(res) == [("dishwasher model", "stands")]


def test_the_cost_is_bounded_to_three_claims_one_search_each(built):
    pid, _ = built
    calls = []
    from agent_v2 import retrieval

    def counted(*a, **kw):
        calls.append(1)
        return retrieval.search(*a, **kw)
    reply = ("No dishwasher model is specified in the set. The set doesn't name a threshold product. "
             "No zinc anode is specified in the set. No lintel schedule is shown in the set.")
    res = check_absence(reply, pid, search=counted)
    assert len(res["checked"]) == 3 and len(calls) == 3 and res["not_checked"] == ["lintel schedule"]


def test_replacement_rewrites_the_sentence_and_the_table_cell(built):
    pid, _ = built
    reply = "Carpet is CPT-1.\n\nNo threshold product is specified in the set. Ask if you want the tile base."
    res = check_absence(reply, pid)
    fixed = absence_replace(reply, res["contradicted"])
    assert "No threshold product" not in fixed and fixed.startswith("Carpet is CPT-1.\n\n")
    assert 'The set does print threshold product: A-101 — "THRESHOLD AT CARPET TO TILE: SCHLUTER RENO-T' in fixed
    assert fixed.endswith("Ask if you want the tile base.")
    table = "| Item | Threshold |\n|---|---|\n| Corridor | not specified |"
    res = check_absence(table, pid)
    fixed = absence_replace(table, res["contradicted"])
    assert "not specified" not in fixed and "| Corridor | A-101: \"THRESHOLD AT CARPET" in fixed


# ── polarity: a paraphrase that inverts its source ─────────────────────────────────────────────────────────────────

NOTES = [{"notes": [{"sheet": "C-101", "text": "ADJUST UTILITY LIDS FLUSH WITH NEW CONCRETE."},
                    {"sheet": "C-101", "text": "DO NOT DISTURB EXISTING TREES WITHIN THE DRIP LINE."}]}]


def test_an_inverted_note_is_flagged_and_a_faithful_one_is_not():
    bad = polarity_mismatches("Per the civil notes, do not adjust the utility lids to the new concrete.", NOTES)
    assert [(f["source"], f["sheet"]) for f in bad] == [("ADJUST UTILITY LIDS FLUSH WITH NEW CONCRETE.", "C-101")]
    bad = polarity_mismatches("Trees within the drip line may be disturbed during grading.", NOTES)
    assert [f["source"] for f in bad] == ["DO NOT DISTURB EXISTING TREES WITHIN THE DRIP LINE."]
    assert polarity_mismatches("Adjust the utility lids flush with the new concrete.", NOTES) == []
    assert polarity_mismatches("Do not disturb the existing trees within the drip line.", NOTES) == []
    # sharing words without the note's verb is not a paraphrase of it
    assert polarity_mismatches("The utility lids are not in my scope, but the concrete is new.", NOTES) == []


def test_an_inverted_note_is_replaced_by_the_verbatim_source():
    reply = "Site work:\n- Do not adjust the utility lids to the new concrete.\n- Protect the trees."
    res = {"absence": {"contradicted": [], "checked": [], "claims": 0}, "polarity": polarity_mismatches(reply, NOTES)}
    assert "says verbatim: \"ADJUST UTILITY LIDS FLUSH WITH NEW CONCRETE.\"" in source_note(res)
    assert source_replace(reply, res) == ("Site work:\n- The set says: \"ADJUST UTILITY LIDS FLUSH WITH NEW CONCRETE.\" "
                                          "(C-101).\n- Protect the trees.")


# ── the v1 loop: one repair round with the passages, then replaced in code ─────────────────────────────────────────


WRONG = "No threshold product is specified in the set."
RIGHT = "A-101 calls out the threshold at carpet to tile as \"SCHLUTER RENO-T ALUMINUM, SATIN FINISH\"."


# ── guards learned on real indexed sets ────────────────────────────────────────────────────────────────────────────

def test_a_passage_that_states_the_absence_itself_does_not_contradict_it(built):
    """"STANDPIPE SYSTEM NOT REQUIRED" (spaced or glued by the text layer) supports "no standpipe"."""
    pid, d = built
    from project_record import storage
    _add_lines(d, {2: ["STANDPIPE SYSTEM NOT REQUIRED", "FIREALARMSYSTEMNOTREQUIRED",
                       "SIGNAGE NOT TO EXCEED 1/2 IN. RELIEF"]})
    storage.ensure(d)
    assert decisions(check_absence("The set doesn't specify a standpipe system.", pid)) == [("standpipe system", "stands")]
    assert decisions(check_absence("No fire alarm system is shown in the set.", pid)) == [("fire alarm system", "stands")]
    # "not to exceed" is a limit, not an absence
    assert decisions(check_absence("No signage is specified in the set.", pid)) == [("signage", "contradicted")]


def test_a_text_layer_without_spaces_still_prints_a_short_word_phrase(built):
    pid, d = built
    from project_record import storage
    _add_lines(d, {1: ['A 42"GRABBAR', "F.E.C. FIREEXTINGUISHERCABINET"]})
    storage.ensure(d)
    res = check_absence("The drawings don't show any grab bars.", pid)
    assert decisions(res) == [("grab bars", "contradicted")] and "GRABBAR" in res["contradicted"][0]["passages"][0]["text"]
    assert decisions(check_absence("There's no fire extinguisher cabinet shown on the plans.", pid)) == [
        ("fire extinguisher cabinet", "contradicted")]


def test_the_place_after_the_subject_narrows_what_contradicts_it(built):
    pid, _ = built
    res = check_absence("I couldn't find a threshold in the specifications.", pid)
    assert res["checked"][0]["scope"] == "spec" and decisions(res) == [("threshold", "stands")]   # only A-101 prints it
    assert absence_claims("I couldn't find an exit sign in the electrical sheets.")[0]["scope"] == "discipline:electrical"


def test_a_negation_of_another_predicate_is_not_an_inversion():
    src = [{"sheet": "G-002", "text": "EXISTING BASEMENT AREA IS TO REMAIN"},
           {"sheet": "A-500", "text": "PROVIDE BLOCKING AT TOILET ACCESSORIES NOT SHOWN ON PLAN"}]
    assert polarity_mismatches("The existing basement area is not part of the work and remains as is.", src) == []
    assert polarity_mismatches("Provide blocking at the toilet accessories.", src) == []
    assert [f["sheet"] for f in polarity_mismatches("The basement area does not remain; it is demolished.", src)] == ["G-002"]
    assert polarity_mismatches("The contractor should scale the drawings where dimensions are missing.",
                               [{"sheet": "G-001", "text": "DO NOT SCALE DRAWINGS. USE WRITTEN DIMENSIONS ONLY."}])
