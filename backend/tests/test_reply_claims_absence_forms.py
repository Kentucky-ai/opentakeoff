"""Absence claims, round 4 (reply_checks.absence_claims / check_absence; 2026-10-28): the claim forms live tests showed
slipping through, for every trade — "nothing in it says what X may carry", "X is left blank / TBD", "the set only tells
you Y; nothing says X" — property words of a thing that count when printed or when the passage prints a value of the
property's kind (a dimension, a model token, a load), and a subject that is never a discipline word alone. Fictional
fixtures (tests/test_project_record.py plus in-test lines); no customer data."""
import pytest

import plan_index
from reply_checks import absence_claims, check_absence
from tests.test_project_record import project  # noqa: F401 - the fixture
from tests.test_record_relevance import _add_lines

LINES = ["ACOUSTICAL CEILING GRID SHALL SUPPORT LIGHT FIXTURES UP TO 2 LB/SF; HEAVIER ITEMS HUNG INDEPENDENTLY",
         'GRAB BARS: MOUNT AT 34" AFF WITH 3/8" TOGGLE BOLTS INTO WOOD BLOCKING',
         "ELECTRICAL WORKING SPACE IN FRONT OF PANEL: 30 IN X 36 IN MIN, KEEP CLEAR",
         "RANGE HOOD: BROAN BCDF130SS, STAINLESS, DUCT TO EXTERIOR",
         "FLOOR JOISTS: 2X10 @ 16 IN O.C., LIVE LOAD 40 PSF",
         "WATER HEATER WH-1, SEE PLUMBING RISER",
         "PANTRY CABINETS - SEE INTERIOR ELEVATIONS",
         "BEAM SIZE: BY STRUCTURAL ENGINEER",
         "MEZZANINE DECK: 1 1/2 IN 20 GA COMPOSITE DECK ON STEEL BEAMS",
         "SPRINKLER HEADS: RECESSED PENDENT IN ACT CEILINGS"]


@pytest.fixture
def built(project, monkeypatch):   # noqa: F811
    from project_record import storage
    pid, d = project
    _add_lines(d, {1: LINES})
    storage.ensure(d)
    monkeypatch.setattr(plan_index, "summary", lambda p, **kw: {"sheets": [{"sheet_no": s} for s in ("A-101", "A-601")]})
    return pid, d


def decisions(res):
    return [(c["subject"], c["decision"]) for c in res["checked"]]


def claim(text):
    return [(c["subject"], c.get("predicate", ""), bool(c.get("blank"))) for c in absence_claims(text)]


# ── 1. claim forms ─────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, expected", [
    ("Nothing in the set says what the ceiling grid may carry.", [("ceiling grid", "carry", False)]),
    ("Nothing on the sheets shows how the grab bars attach to the wall.", [("grab bars", "attach", False)]),
    ("Nothing here states whether the sprinkler heads are recessed.", [("sprinkler heads", "recess", False)]),
    ("Nothing in it covers what size the floor joists are.", [("floor joists size", "", False)]),
    ("The drawings say nothing about the grab bar blocking.", [("grab bar blocking", "", False)]),
    ("The joist sizes and loads are left blank.", [("joist sizes and loads", "", True)]),
    ("Joist sizes are blank on S-201.", [("Joist sizes", "", True)]),
    ("The hardware groups are left open.", [("hardware groups", "", True)]),
    ("The water heater capacity is TBD.", [("water heater capacity", "", True)]),
    ("The panel feeder size is to be determined.", [("panel feeder size", "", True)]),
    ("The footing pad dimensions are not filled in.", [("footing pad dimensions", "", True)]),
])
def test_new_claim_forms_are_found_with_their_subject(text, expected):
    assert claim(text) == expected


def test_ordinary_open_and_blank_words_are_not_claims():
    for text in ("The office is open to the corridor.", "Leave the cell blank if you don't know.",
                 "Nothing here needs a change."):
        assert absence_claims(text) == []


def test_an_exclusivity_names_the_thing_the_absence_is_about():
    text = "The set only tells you the ceiling grid layout; nothing in it says what the grid may carry."
    assert claim(text) == [("ceiling grid", "carry", False)]
    text = "The reflected ceiling plan only shows the ceiling grid layout. Nothing says what it may carry."
    assert claim(text) == [("ceiling grid", "carry", False)]
    # a pronoun nothing names is not checkable
    assert absence_claims("Nothing in the set says what it may carry.") == []


# ── 3. never a discipline word alone ───────────────────────────────────────────────────────────────────────────────

def test_a_discipline_word_alone_is_never_the_subject():
    assert absence_claims("No structural information is given in the set.") == []
    assert [c["subject"] for c in absence_claims("For the mezzanine deck, no structural information is given in the "
                                                 "set.")] == ["mezzanine deck"]
    # a discipline's sheets are still judged on the sheet inventory
    assert [c["subject"] for c in absence_claims("No electrical drawings were uploaded.")] == ["electrical drawings"]


# ── decisions on a fictional indexed set ───────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, subject, decision, printed", [
    # 1a: wh-clauses — the thing and a word of the predicate's family
    ("Nothing in the set says what the ceiling grid may carry.", "ceiling grid", "contradicted", "2 LB/SF"),
    ("The set only tells you the ceiling grid layout; nothing in it says what the grid may carry.", "ceiling grid",
     "contradicted", "SUPPORT LIGHT FIXTURES"),
    ("Nothing on the sheets shows how the grab bars attach to the wall.", "grab bars", "contradicted", "TOGGLE BOLTS"),
    ("Nothing here states whether the sprinkler heads are recessed.", "sprinkler heads", "contradicted", "RECESSED"),
    ("Nothing in the set says what the grab bars may carry.", "grab bars", "stands", None),     # no load printed
    # 1b: blank fields — a value contradicts, the field's word alone does not
    ("The joist sizes and loads are left blank.", "joist sizes and loads", "contradicted", "2X10"),
    ("The water heater capacity is TBD.", "water heater capacity", "stands", None),
    ("The beam sizes are left blank.", "beam sizes", "stands", None),
    # 2: property words — a value of the property's kind near the thing
    ("No working-space dimension is given in the set.", "working-space dimension", "contradicted", "30 IN X 36 IN"),
    ("No range hood model is specified in the set.", "range hood model", "contradicted", "BCDF130SS"),
    ("No pantry cabinet dimensions are given in the set.", "pantry cabinet dimensions", "stands", None),
    ("No beam size is given in the set.", "beam size", "contradicted", "BEAM SIZE"),   # the field word is printed
    # 3: the nearest noun phrase, not "structural"
    ("For the mezzanine deck, no structural information is given in the set.", "mezzanine deck", "contradicted",
     "20 GA COMPOSITE DECK"),
])
def test_decisions(built, text, subject, decision, printed):
    pid, _ = built
    res = check_absence(text, pid)
    assert decisions(res) == [(subject, decision)]
    if printed:
        assert printed in res["contradicted"][0]["passages"][0]["text"]


def test_a_value_far_from_the_thing_does_not_count(built):
    """A dimension elsewhere on a long line is not the thing's dimension."""
    pid, d = built
    from project_record import storage
    _add_lines(d, {2: ["DISPOSAL CHUTE - SEE SPEC SECTION 14 91 00 FOR ALL REQUIREMENTS, COORDINATE WITH OWNER'S "
                       "WASTE HAULER AND BUILDING MANAGER PRIOR TO ROUGH-IN, INCLUDING ACCESS, SCHEDULE AND SEQUENCE "
                       "OF WORK ON THE ROOF LEVEL; ROOF CURB 48 IN X 48 IN"]})
    storage.ensure(d)
    res = check_absence("No disposal chute dimensions are given in the set.", pid)
    assert decisions(res) == [("disposal chute dimensions", "stands")]


def test_glued_text_and_a_singular_thing_still_match(built):
    """A text layer that glues words prints the thing and its value together ('18"X36"MIRROR'); "accessory" in the
    claim matches ACCESSORIES on the sheet."""
    pid, d = built
    from project_record import storage
    _add_lines(d, {2: ['M 18"X36"MIRROR', "LOCATION&MOUNTINGOFALLTOILETACCESSORIES"]})
    storage.ensure(d)
    assert decisions(check_absence("No mirror sizes are given in the set.", pid)) == [("mirror sizes", "contradicted")]
    assert decisions(check_absence("No mirror model is given in the set.", pid)) == [("mirror model", "stands")]
    res = check_absence("The set only tells you the toilet accessory locations; nothing in it says how they are "
                        "mounted.", pid)
    assert decisions(res) == [("toilet accessory", "contradicted")]
