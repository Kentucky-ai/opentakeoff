"""Absence claims, round 5 (reply_checks.absence_claims / check_absence; 2026-10-28): a coordinated "no A, B or C are
printed" list (each member a claim), a document qualified by its sheet ("the J-hook detail on T-501 prints no spacing"),
a bold sentence, an attribute word alone ("no grade is stated") taking its thing from the next sentence, a wrapped
note's value on the next line, and a reply citing one sheet never vouching for another sheet's passage. Fictional
fixtures (tests/test_project_record.py plus in-test lines); no customer data."""
import pytest

import plan_index
from reply_checks import absence_claims, check_absence
from tests.test_project_record import project  # noqa: F401 - the fixture
from tests.test_record_relevance import _add_lines

HOURS = ["INTERRUPTIONS TO EXISTING SERVICES SHALL BE SCHEDULED OUTSIDE NORMAL OPERATING HOURS (NIGHTS AND WEEKENDS)."]
LINES = ["THE SCOPE OF WORK FOR THE EAST WING WILL BE NIGHT WORK.",
         "NOTE: SPACE CABLE HANGERS / A MAXIMUM 48\" ON CENTER",
         "CONSTRUCT CASEWORK PER THE ARCHITECTURAL WOODWORK STANDARDS, CUSTOM GRADE.",
         "OWNER: NORTHFIELD TECHNICAL COLLEGE, 100 MAIN ST",
         "CARPET SCHEDULE CPT-1 MANUFACTURER: ACME FLOORS",
         "W7 WOOD CEILING - LINEAR SOLID WOOD PANELS",
         "3. REMOVE NON-REMAINING LIGHTING AND CAP AFFECTED WIRING."]


@pytest.fixture
def built(project, monkeypatch):   # noqa: F811
    from project_record import storage
    pid, d = project
    _add_lines(d, {1: LINES, 2: HOURS})
    storage.ensure(d)
    monkeypatch.setattr(plan_index, "summary", lambda p, **kw: {"sheets": [{"sheet_no": s} for s in ("A-101", "A-601")]})
    return pid, d


def subjects(text):
    return [c["subject"] for c in absence_claims(text)]


def test_each_member_of_a_coordinated_no_list_is_a_claim():
    assert subjects("No start/stop hours, day-of-week limits, noise limits or phasing dates are printed anywhere in "
                    "the set.") == ["start/stop hours", "day-of-week limits", "noise limits", "phasing dates"]
    assert subjects("No conflict was found, so the count stands.") == []


def test_a_document_named_with_its_sheet_and_a_bold_sentence_are_claims():
    assert subjects('The J-hook detail on T-501 is marked "NTS" and prints no spacing of its own.') == ["J-hook spacing"]
    assert subjects("**No grade is stated anywhere in the set.** Nothing on the drawings names an AWI grade for the "
                    "casework.")[0] == "casework grade"


def test_work_hours_asked_in_any_words_find_the_printed_operating_hours(built):
    pid, d = built
    res = check_absence("No start/stop hours or day-of-week limits are printed anywhere in the set.", pid, project_dir=d)
    assert [c["decision"] for c in res["checked"]] == ["contradicted", "contradicted"]


def test_citing_one_sheets_line_does_not_vouch_for_another_passage(built):
    pid, d = built
    reply = ("Sheet A-101 prints night work for the east wing: night work is required.\n\n"
             "No working hours are printed anywhere in the set.")
    res = check_absence(reply, pid, project_dir=d)
    got = res["contradicted"]
    assert got and any("OPERATING HOURS" in p["text"] for p in got[0]["passages"])


def test_a_wrapped_notes_value_on_the_next_line_counts(built):
    pid, d = built
    res = check_absence("The cable hanger detail prints no spacing.", pid, project_dir=d)
    assert [c["decision"] for c in res["checked"]] == ["contradicted"]


def test_a_casework_grade_is_found_through_the_woodwork_standard(built):
    pid, d = built
    res = check_absence("No grade is stated anywhere in the set. Nothing names a construction grade for the casework.",
                        pid, project_dir=d)
    assert ("casework grade", "contradicted") in [(c["subject"], c["decision"]) for c in res["checked"]]


def test_a_passage_in_the_set_naming_a_thing_is_a_claim_on_it(built):
    pid, d = built
    res = check_absence("No passage in the indexed set names the college.", pid, project_dir=d)
    assert [(c["subject"], c["decision"]) for c in res["checked"]] == [("college", "contradicted")]


def test_a_claim_about_it_is_on_the_mark_the_paragraph_named_never_another_products(built):
    # "no manufacturer is printed with it" after naming W7: the carpet schedule's manufacturer is not W7's
    pid, d = built
    reply = "The basis of design for W7 is a linear solid wood panel.\n\nThat entry names the product line only — no manufacturer is printed with it."
    res = check_absence(reply, pid, project_dir=d)
    assert [(c["subject"], c["decision"]) for c in res["checked"]] == [("W7 manufacturer", "stands")]
    assert subjects("That entry names the line only — no manufacturer is printed with it.") == []


def test_no_trade_work_is_checked_against_notes_doing_that_trades_work(built):
    pid, d = built
    res = check_absence("No lighting work is shown.", pid, project_dir=d)
    assert [c["decision"] for c in res["checked"]] == ["contradicted"]


def test_a_listed_set_of_parts_for_this_door_is_a_claim_per_part_on_the_door_named_before():
    text = ('Door 101A is the main entry.\n\nNo hardware schedule defines "LEVER LOCK" — so the lockset, closer and '
            'weatherstrip for this door are not established.')
    got = subjects(text)
    assert {"lockset for Door 101A", "closer for Door 101A", "weatherstrip for Door 101A"} <= set(got)
    # nothing named before: "this door" is no checkable thing
    assert subjects("No schedule defines it — so the lockset and closer for this door are not established.") == []
    # "in this set" is the documents, not a thing named before
    assert subjects("No lighting work is shown in this set.") == ["lighting work"]
    assert subjects("What the set's text does **not** give is the feeder itself.") == ["feeder"]


def test_a_claim_replaced_in_code_takes_only_a_passage_in_the_sentences_own_context():
    """Round 6, 2026-10-28: the code replacement wrote the feeder schedule's conduit column over "no conduit size for
    the poke-thrus", and demolition text over a surge-device count. Only a passage sharing the sentence's context is
    written, one of them; none, and the sentence stays."""
    from reply_checks import absence_replace
    sent = "No conduit size is set for the poke-thru devices."
    feeder = {"sheet": "E-500", "kind": "sheet text", "text": "FEEDER SCHEDULE: CONDUIT SIZE 1-1/4 IN"}
    poke = {"sheet": "T-701", "kind": "sheet text", "text": "PROVIDE (2) 2 IN CONDUITS FOR EVERY POKE-THRU DEVICE"}
    claim = {"kind": "absence", "subject": "conduit size", "span": (0, len(sent)), "passages": [feeder, poke]}
    got = absence_replace(sent, [claim])
    assert "T-701" in got and "E-500" not in got
    assert absence_replace(sent, [{**claim, "passages": [feeder]}]) == sent


def test_round6_claim_forms_are_read_with_their_thing():
    assert subjects("Nothing in the set draws or dimensions an underground telecom pathway.") == ["underground telecom pathway"]
    assert subjects("Neither the drawings nor the manual state what drives DCV.") == ["DCV"]
    assert subjects("None of the indexed text states the AP supplier, and the projector's power is open.") == ["AP supplier"]
    assert subjects("No sheet gives a curb or angle-frame detail at a roof-deck opening.") == [
        "curb detail of roof-deck opening", "angle-frame detail of roof-deck opening"]
    assert subjects("Nothing in the set gives any further treated-lumber trigger.") == ["treated-lumber"]


def test_who_supplies_it_is_answered_by_a_by_owner_note(built):
    pid, d = built
    from tests.test_record_relevance import _add_lines  # noqa: F401 - the fixture lines are page 1
    res = check_absence("No sheet states the W7 supplier.", pid, project_dir=d)
    assert [c["decision"] for c in res["checked"]] == ["stands"]


def test_a_mention_claim_counts_a_negated_mention_and_a_parenthetical_place_is_read():
    """Round 6, 2026-10-28: "nothing in the indexed text (396 rows, 206 notes) mentions series ratings" over a note
    "SERIES RATING IS NOT ACCEPTABLE": the prohibition is a mention; "series-rated" keeps both words."""
    from reply_checks import _prints, _subject
    from agent_v2 import textsearch
    got = subjects("Nothing in the indexed text (396 rows, 206 notes, all sheets) mentions series ratings.")
    assert got == ["series ratings"]
    sub = _subject("series ratings", None)
    terms = textsearch.compile_terms({**sub, "mark_forms": {}})
    note = "ALL EQUIPMENT SHALL BE FULLY RATED. SERIES RATING IS NOT ACCEPTABLE."
    assert _prints(note, terms, sub["words"], negated_ok=True)
    assert set(_subject("series-rated panels", None)["words"]) >= {"series", "rated"}
    assert subjects("Neither the drawings nor the manual state what drives DCV (CO2 or occupancy sensing).") == ["DCV"]


def test_corpus_round6_claim_forms_and_list_members_in_context():
    assert subjects("What the section does **not** state: overall unit thickness and air-space width.") == [
        "overall unit thickness", "air-space width"]
    assert subjects("What none of it states: a trim material, profile or size.") == ["trim material", "trim profile", "trim size"]
    assert subjects("No membrane, dampproofing or bentonite prints anywhere on the sheets.") == ["membrane", "dampproofing", "bentonite"]
    assert subjects("None of these passages sets a notification lead time.") == ["notification lead time"]
    assert subjects("CPT-3A itself has no legend colour line.") == ["CPT-3A legend colour line"]
    assert subjects("What the schedule lists: three doors.") == []
    from reply_checks import _term_list
    assert _term_list("MEDIUM / MEMBRANE / MEZZANINE / MANUFACTURER") and not _term_list("BITUMINOUS / DAMPROOFING PER / SECTION 071113 @ / BELOW GRADE")


def test_a_note_wrapped_over_lines_without_next_links_is_one_passage():
    """SUNY round 6, 2026-10-28: FA-001's note '…AT LEAST FIVE (5) DAYS IN' / 'ADVANCE OF SHUTDOWN' wrapped with a
    neighbouring column printed between in reading order and no `next` link: the line under it by position continues it;
    a short line, or a line ending its sentence, or the next item's label, never does."""
    from agent_v2 import retrieval, textsearch
    page = {"w": 1, "h": 1, "items": [
        ["OF TIME WITHOUT PRIOR NOTIFICATION AND APPROVAL OF THE BUILDING ENGINEER, AT LEAST FIVE (5) DAYS IN", .30, .370, .50, .376],
        ["5", .54, .372, .542, .376],
        ["ADVANCE OF SHUTDOWN. PHASING OF THE WORK SHALL BE PLANNED.", .30, .3775, .48, .382],
        ["WATER HEATER WH-1, SEE PLUMBING RISER", .30, .40, .40, .405],
        ["PANTRY CABINETS - SEE INTERIOR ELEVATIONS", .30, .406, .42, .411]]}
    lines = [[it[0], [[i, 0, len(it[0])]], -1] for i, it in enumerate(page["items"])]
    geo = retrieval._geometric_next(page, lines)
    assert geo.get(0) == 2 and 3 not in geo
    sub = {"words": ["notice period"], "common": [], "marks": [], "refs": [], "sheets": [],
           "aliases": {"notice period": ("DAYS IN ADVANCE",)}, "mark_forms": {}}
    terms = textsearch.compile_terms(sub)
    assert textsearch._hits(f"{lines[0][0]} / {lines[2][0]}", terms)


def test_a_tools_own_note_is_never_what_the_set_prints():
    """Round 7, 2026-10-28: 'The set does print confirmed scale: … "The sheet is open on the person's canvas…"' — a
    tool's note to the model was quoted as drawing text. Only the documents' own fields are passages."""
    from reply_checks import _result_passages, _subject
    from agent_v2 import textsearch
    sub = _subject("confirmed scale", None)
    terms = textsearch.compile_terms({**sub, "mark_forms": {}})
    res = {"note": "The sheet is open on the person's canvas: the confirmed scale applies to it.",
           "lines": ["SCALE: 1/8\" = 1'-0\" CONFIRMED SCALE"], "sheet": "A-101"}
    got = _result_passages([res], terms, sub["words"])
    assert [p["field"] for p in got] == ["lines"]


def test_a_short_callout_carries_the_callouts_beside_it_in_its_detail():
    """'2x PT SILL PLATE' answers how the plate is anchored only with the fastener callout printed under it."""
    from agent_v2 import retrieval
    page = {"w": 1000, "h": 1000, "items": [
        [0, 100, 100, 220, 110], [1, 100, 113, 200, 123], [2, 100, 126, 330, 136], [3, 700, 113, 900, 123]]}
    lines = [["2x PT SILL PLATE", [[0]]], ["INTERIOR WALL", [[1]]],
             ["0.133\" POWDER DRIVEN FASTENER @ 24\" OC", [[2]]], ["KEYNOTES", [[3]]]]
    units = [{"text": ln[0], "bbox_norm": retrieval._line_box(page, ln), "_end": retrieval._line_box(page, ln)}
             for ln in lines]
    retrieval._layout_blocks(units)
    near = " / ".join(units[0]["near"])
    assert "POWDER DRIVEN FASTENER" in near and "INTERIOR WALL" in near
    assert "KEYNOTES" not in near            # another column of the sheet


def test_an_of_phrase_says_which_one_and_is_not_required_words():
    import reply_checks as rc
    sub = rc._subject("bottom plate of an interior non-bearing wall", None)
    assert sub["words"] == ["bottom plate"]
    assert {"interior", "bearing"} <= set(sub["common"])


def test_a_whether_clause_states_no_absence():
    import reply_checks as rc
    t = ("The door leaf type is not resolved: whether it's a flush FRP face with no glazing cut or a framed lite "
         "needs an RFI.")
    assert not [c for c in rc.absence_claims(t) if "glazing" in c["subject"]]


def test_code_never_answers_a_one_word_subject():
    import reply_checks as rc
    c = {"span": (0, 30), "subject": "density", "kind": "absence",
         "passages": [{"sheet": "p57", "kind": "specification book", "text": "ASTM C642 density"}]}
    reply = "No density is printed for it."
    assert rc.absence_replace(reply, [c]) == reply


def test_a_statement_after_a_whether_clause_is_still_a_claim():
    import reply_checks as rc
    t = ("It is unclear whether it's a flush FRP face or a framed lite — no type F elevation or door glazing diagram "
         "is drawn.")
    assert [c for c in rc.absence_claims(t) if "elevation" in c["subject"] or "diagram" in c["subject"]]


def test_a_dash_ends_a_claimed_subject():
    import reply_checks as rc
    subs = [c["subject"] for c in rc.absence_claims(
        "It may be a flush face with no glazing cut — no type F elevation or door glazing diagram is drawn.")]
    assert "type F elevation" in subs


def test_a_one_letter_mark_needs_the_thing_it_marks():
    import reply_checks as rc
    sub = rc._subject("type F elevation", None)
    need = rc._required(sub)
    assert any(w.lower().startswith("elev") for w in need) and not any(w.lower() == "type" for w in need)


def test_a_quoted_word_is_the_subject_and_a_word_about_x_is_x():
    import reply_checks as rc
    assert [c["subject"] for c in rc.absence_claims('The set never prints the word "boring" anywhere.')] == ["boring"]
    assert [c["subject"] for c in rc.absence_claims("Nothing gives a word about sole proprietors.")] == ["sole proprietors"]


def test_a_count_claim_needs_a_printed_quantity_not_the_thing():
    import reply_checks as rc
    core, props = rc._split_properties(rc._subject("count of penetrations", None))
    assert props == ["count"]
    from agent_v2 import textsearch
    terms = textsearch.compile_terms({**core, "mark_forms": {}})
    ok = rc._part_check(props, "", False, terms, rc._required(core))
    assert not ok("GENERAL NOTES: SEAL ALL PENETRATIONS THROUGH RATED WALLS")
    assert ok("(4) PENETRATIONS THROUGH ROOF")


def test_code_writes_over_a_property_claim_only_with_a_printed_value():
    import reply_checks as rc
    c = {"subject": "fastener size or spacing", "parts": ["size", "spacing"], "kind": "absence", "span": (0, 39),
         "passages": [{"sheet": "G001", "kind": "note", "text": "J. PROVIDE WALL BACKING. VERIFY SIZE AND TYPE OF FASTENER"}]}
    reply = "No fastener size or spacing is printed."
    out = rc.absence_replace(reply, [c])
    assert out.startswith("No fastener size or spacing is printed.") and "check G001" in out
    c["passages"] = [{"sheet": "S5.01", "kind": "sheet text", "text": "FASTENER #10 SCREWS @ 12\" O.C., 1 1/2\" LONG"}]
    assert rc.absence_replace(reply, [c]).startswith("The set does print fastener size or spacing: S5.01")
