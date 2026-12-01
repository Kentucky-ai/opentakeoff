"""The deterministic front of a chat turn (Track A, 2026-10-27): every request classified (lookup / action / other), a
write only on an explicit action verb, schedule / count / room / door / code resolution for any set, conflicts and
one-letter twins printed in code-rendered replies, the bounded read seeded on a hand-off, and a takeoff on the sheet on
screen. Fictional fixtures (tests/test_project_record.py and in-test entities); no customer data. The classifier table
asserts the CLASS of each phrasing, never an answer."""
import pytest

from tests.test_project_record import project  # noqa: F401 - the fixture

# ── the classifier, across trades ─────────────────────────────────────────────────────────────────────────────────

LOOKUPS = [
    # (phrasing, kind)
    ("What is CPT-2?", "mark"), ("what's cpt 1", "mark"), ("What's light fixture type C?", "mark"),
    ("What's the LVT product?", "mark"), ("What color is PTL-2?", "mark"), ("What's the WC-2 water closet?", "mark"),
    ("What's EF-1?", "mark"), ("tell me about RTU-1", "mark"), ("What hardware is in set #3?", "mark"),
    ("What's the ACT-1 ceiling tile?", "mark"), ("What circuit feeds ERV-01?", "mark"),
    ("What are the finishes in room A204?", "room"), ("What are the finishes in the second-floor break room?", "room"),
    ("Are the first-floor offices A104-A107 in the flooring scope?", "room"),
    ("What's the restroom floor tile and base?", "room"), ("What's the ceiling in the second-floor offices and how high?", "room"),
    ("What paint goes in the restrooms?", "room"), ("What flooring goes in each room?", "room"),
    ("What are the room areas for the classrooms and offices?", "room"), ("What are the ceiling heights?", "room"),
    ("what's in room 101", "room"), ("What carpet goes in the offices?", "room"),
    ("What's door A217?", "door"), ("What hardware set goes on door A118?", "door"), ("what's on door 102", "door"),
    ("tell me about doors 101-105", "door"),
    ("How many doors are on the door schedule?", "schedule"), ("How many doors are scheduled and what hardware sets?", "schedule"),
    ("How many light fixture types are scheduled and what are they?", "schedule"), ("list the plumbing fixture types", "schedule"),
    ("How many windows of each type?", "schedule"), ("What's on panel E(E)?", "schedule"),
    ("What's the connected load on panel B?", "schedule"), ("What are the exhaust fans?", "schedule"),
    ("What are the RTUs?", "schedule"), ("Which doors are hollow metal panels and what do they need?", "schedule"),
    ("Are any doors fire rated?", "schedule"), ("How many DX fan coils and condensing units are scheduled?", "schedule"),
    ("what does the door schedule say", "schedule"), ("How many doors are there", "schedule"),
    ("Count the plumbing fixtures on the sanitary plan.", "count"), ("count the receptacles on E201", "count"),
    ("Count the new plumbing fixtures on the second floor plumbing plan.", "count"),
    ("How many C3 fixtures are in the classrooms?", "count"), ("how many sprinkler heads are on this sheet", "count"),
    ("how many diffusers in the conference room", "count"), ("How many water closets and lavatories?", "count"),
    ("Which sheet has the door schedule, and which has the panel schedules?", "sheet"), ("list the electrical sheets", "sheet"),
    ("what sheets are in the set", "sheet"), ("where is the reflected ceiling plan", "sheet"),
    ("Is there a flooring spec section in the project manual?", "spec"), ("What does the spec say about grout?", "spec"),
    ("What carpet tile is specified in Division 09?", "spec"), ("what's in section 09 65 13", "spec"),
    ("Are the plumbing and fire protection sheets released for construction?", "project_facts"),
    ("What issue is this set and has it been revised?", "project_facts"),
    ("What's the occupant load on the second floor and how is it classified?", "project_facts"),
    ("What's the construction type and is the building sprinklered?", "project_facts"),
    ("What's the floor live load and framing for the elevated lab structure?", "project_facts"),
    ("What are the design snow and wind loads?", "project_facts"), ("What's the sprinkler design density?", "project_facts"),
    ("Which codes govern?", "project_facts"), ("How big is the building?", "project_facts"),
    ("Who are the engineers on this project?", "project_facts"), ("What's the allowable soil bearing pressure?", "project_facts"),
    ("what's left?", "status"), ("project status", "status"), ("are we ready to bid?", "status"),
]

ACTIONS = [
    # (phrasing, kind, write)
    ("take off the floors", "takeoff", True), ("Take off the doors and windows on A101", "takeoff", True),
    ("please measure the walls", "takeoff", True), ("run the electrical takeoff", "takeoff", True),
    ("can you take off the plumbing fixtures on P202A?", "takeoff", True), ("do the ceiling takeoff", "takeoff", True),
    ("draw the base", "takeoff", True), ("trace this room", "takeoff", True), ("propose the light fixtures", "takeoff", True),
    ("continue", "takeoff", True), ("finish the flooring", "takeoff", True), ("start the framing takeoff", "takeoff", True),
    ("let's take off the roofing", "takeoff", True), ("place the sprinkler heads on FP201", "takeoff", True),
    ("measure the ACT on the RCP", "takeoff", True), ("do the base and transitions", "takeoff", True),
    ("price the carpet", "price", False), ("how much is the LVT per square foot", "price", False),
    ("what does carpet cost", "price", False), ("draft an RFI about the PFT-2 typo", "rfi", False),
    ("raise a decision on the missing hardware set", "rfi", False),
    ("change the flooring condition to CPT-2", "edit", True), ("delete the floor shapes on this sheet", "edit", True),
    ("accept the proposed rooms", "edit", True), ("export the bid", "edit", True), ("set the scale on this sheet", "edit", True),
]


@pytest.mark.parametrize("text,kind", LOOKUPS)
def test_every_lookup_phrasing_is_a_lookup_that_never_writes(text, kind):
    from agent_v2 import record
    c = record.classify(text, ["BREAK ROOM", "OFFICE", "MEN", "WOMEN", "CLASSROOM", "CONFERENCE", "ELEVATED LAB STRUCTURE"])
    assert (c["class"], c["kind"]) == ("lookup", kind), (text, c)
    assert c["write"] is False and c["op"]
    assert record.write_allowed(text) is False


@pytest.mark.parametrize("text,kind,write", ACTIONS)
def test_actions_need_their_verb_and_only_takeoffs_and_edits_write(text, kind, write):
    from agent_v2 import record
    c = record.classify(text)
    assert (c["class"], c["kind"], c["write"]) == ("action", kind, write), (text, c)
    assert c["op"] is None


def test_count_and_how_many_read_and_the_takeoff_is_an_offer():
    from agent_v2 import record
    for text in ("count the doors", "count the toilets", "how many receptacles are on the power plan",
                 "how many doors and windows are on this sheet", "count this symbol everywhere"):
        c = record.classify(text)
        assert c["class"] == "lookup" and c["op"] == "count_facts" and not c["write"], (text, c)
    res = {"status": "not_taken_off", "query": "Count the plumbing fixtures on the sanitary plan.", "sheets": ["P101"]}
    assert record.offer(res) == ["Take off the plumbing fixtures on P101"]
    assert record.offer({"status": "ok"}) == []


def test_a_compound_question_is_completed_by_the_model_not_cut_to_its_first_part():
    from agent_v2 import record
    c = record.classify("How many C3 fixtures are in the classrooms and how many D strip lights in the lab?")
    assert c["op"] == "count_facts" and c["args"]["compound"]
    assert not record.answered_in_code("count_facts", {"status": "not_taken_off", "compound_question": True})
    assert record.answered_in_code("count_facts", {"status": "not_taken_off"})
    assert "compound" not in record.classify("How many doors are scheduled and what hardware sets?")["args"]


def test_the_classifier_passes_the_family_a_mark_question_names():
    from agent_v2 import record
    assert record.classify("What's light fixture type C?")["args"]["family"] == "electrical"
    assert record.classify("What's diffuser type C?")["args"]["family"] == "hvac_air"
    assert "family" not in record.classify("What is CPT-2?")["args"]


# ── resolution: rooms, doors, codes ───────────────────────────────────────────────────────────────────────────────

def _room(key, name, level):
    return {"id": f"room:{key}", "kind": "room", "key": key, "label": f"{key} {name}",
            "facts": {"number": key, "name": name, "level": level, "levels": [level]}, "sources": []}


ROOMS = [_room("A100", "LOBBY", "L1"), _room("A102", "MEN", "L1"), _room("A103", "WOMEN", "L1"),
         *[_room(f"A10{i}", "OFFICE", "L1") for i in range(4, 8)], _room("A204", "BREAK ROOM", "L2"),
         *[_room(f"A2{i}", "OFFICE", "L2") for i in range(10, 14)], _room("A202", "WOMEN", "L2"),
         _room("103", "CLASSROOM", "L1"), _room("104", "CLASSROOM", "L1"), _room("112", "LAB_#2", "")]


@pytest.mark.parametrize("query,expect,how", [
    ("A204", ["A204"], "exact"), ("a-204", ["A204"], "exact"), ("room 204", ["A204"], "exact"),
    ("the second-floor break room", ["A204"], "name"), ("break room", ["A204"], "name"),
    ("A104-A107", ["A104", "A105", "A106", "A107"], "range"), ("A104 through A106", ["A104", "A105", "A106"], "range"),
    ("second-floor offices", ["A210", "A211", "A212", "A213"], "name"),
    ("first floor offices", ["A104", "A105", "A106", "A107"], "name"),
    ("the restrooms", ["A102", "A103", "A202"], "group"), ("first floor restrooms", ["A102", "A103"], "group"),
    ("the classrooms and offices", ["103", "104", "A104", "A105", "A106", "A107", "A210", "A211", "A212", "A213"], "name"),
    ("A100 and A204", ["A100", "A204"], "list"), ("every room on level 2", ["A204", "A210", "A211", "A212", "A213", "A202"], "all"),
])
def test_rooms_resolve_by_number_name_level_range_and_group(query, expect, how):
    from project_record import resolve
    got = resolve.resolve_rooms(ROOMS, query)
    assert sorted(e["key"] for e in got["rooms"]) == sorted(expect), (query, got)
    assert got["how"] == how
    assert not got.get("ambiguous")


def test_a_shared_name_is_ambiguous_and_a_miss_has_candidates():
    from project_record import resolve
    one = resolve.resolve_rooms(ROOMS, "the office")
    assert one.get("ambiguous") and len(one["rooms"]) == 8
    miss = resolve.resolve_rooms(ROOMS, "A299")
    assert miss["rooms"] == [] and miss["candidates"]
    assert resolve.levels_named("the 2nd floor and level 3") == ["L2", "L3"]
    assert resolve.levels_named("in the basement") == ["B1"]


def test_doors_resolve_by_mark_list_and_range_and_codes_by_any_spelling():
    from project_record import resolve
    doors = [{"id": f"opening:{k}", "kind": "opening", "key": k, "label": k, "facts": {}}
             for k in ("101", "102", "103", "105", "A218A", "A218B", "A218-1")]
    assert [e["key"] for e in resolve.resolve_doors(doors, "door 102")["doors"]] == ["102"]
    assert [e["key"] for e in resolve.resolve_doors(doors, "doors 101-105")["doors"]] == ["101", "102", "103", "105"]
    assert [e["key"] for e in resolve.resolve_doors(doors, "A218-1")["doors"]] == ["A218-1"]
    assert resolve.code_key("CPT 1") == resolve.code_key("cpt-1") == resolve.code_key("CPT1") == "CPT1"
    assert resolve.near_key("PTF-2", "PFT-2") == "letters transposed"
    assert resolve.near_key("PBT-1", "PTB-1") == "letters transposed"
    assert resolve.near_key("PT-1", "PTL-1") == "one letter more or less"
    assert resolve.near_key("CPT-1", "CPT-2") is None          # different numbers are different codes
    assert resolve.near_key("A1", "B1") is None                 # one-letter codes are never near


# ── composites on the fixture record ──────────────────────────────────────────────────────────────────────────────


# ── the turn: no write without a verb, the bounded read seeded on a hand-off ──────────────────────────────────────


def test_project_facts_print_each_fact_once_with_its_sheets_and_every_conflict():
    from agent_v2 import record
    facts = [{"topic": "issue_purpose", "value": "PERMIT SET", "sheet_no": s, "quote": "PERMIT SET"} for s in ("A-101", "A-102")]
    res = {"status": "ok", "composite": "project_facts", "facts": facts, "conflicts": [
        {"topic": "revision", "values": [{"value": "rev 1 2026-08-19", "sheet_no": "G-101"},
                                         {"value": "rev 1 2026-07-06", "sheet_no": "E101"}]}]}
    text = record.render("project_facts", res)
    assert text.count("PERMIT SET (") == 0 and text.count("Issue purpose: PERMIT SET") == 1 and "A-101, A-102" in text
    assert "**Conflict** (revision)" in text and "2026-08-19" in text and "2026-07-06" in text


def test_spec_facts_is_fitted_under_the_tool_limit_from_its_least_relevant_clauses():
    import json

    from project_record import answers
    res = {"status": "ok", "sections": [{"number": "09 51 13", "related": {"codes": ["ACT-1"]},
                                         "clauses": [{"ref": f"2.{i}", "text": "x" * 900} for i in range(12)]}]}
    out = answers.fit_spec_result(res, limit=4000)
    s = out["sections"][0]
    assert len(json.dumps(out)) <= 4000 or len(s["clauses"]) == 2
    assert [c["ref"] for c in s["clauses"]] == [f"2.{i}" for i in range(len(s["clauses"]))]   # the best ones, in order
    assert s["clauses_omitted"] == 12 - len(s["clauses"])


# ── a takeoff on the sheet on screen ──────────────────────────────────────────────────────────────────────────────

class _Rec:
    def __init__(self, sheets):
        self._s = {s["key"]: s for s in sheets}

    def sheets(self):
        return list(self._s.values())

    def sheet(self, key):
        return self._s.get(key)


def _sheet(key, number, disc, levels, role="plan", title="PLAN"):
    return {"key": key, "facts": {"number": number, "discipline": disc, "levels": levels, "role": role, "title": title,
                                  "view_titles": [], "sheet_type": "plans"}}


def test_the_procedure_runs_on_the_sheet_on_screen_when_it_is_one_for_the_trade(monkeypatch):
    from procedures import engine
    from procedures.trades import resolve as trade
    spec = trade("plumbing_fixtures")
    sheets = [_sheet("s#1", "P101", "plumbing", ["L1", "L2"], role="demolition", title="PLUMBING DEMOLITION PLAN"),
              _sheet("s#2", "P201", "plumbing", ["L1"], title="FIRST FLOOR PLUMBING PLAN"),
              _sheet("s#3", "P202", "plumbing", ["L2"], title="SECOND FLOOR PLUMBING PLAN"),
              _sheet("s#4", "A101", "architectural", ["L1"], title="FLOOR PLAN")]

    class Run:
        def __init__(self, options, asked=()):
            self.spec, self.record, self.scope, self.options, self.asked = spec, _Rec(sheets), {}, options, list(asked)
            self.steps, self.sheets = [], []

        def step(self, n, name, status, facts=None, sources=None, unresolved=None):
            self.steps.append({"n": n, "status": status, "facts": facts or {}})
    monkeypatch.setattr(engine, "RecordView", type("RV", (), {"titles": staticmethod(lambda s: [s["facts"]["title"]])}))
    r = Run({"screen_sheet": "s#3"})
    engine.select_sheets(r)
    assert r.sheets == ["s#3"] and "on screen" in r.steps[0]["facts"]["sheets"][0]["why"]
    r = Run({"screen_sheet": "s#4", "levels": ["L2"]})          # an A sheet on screen: the L2 plumbing plan, no rejection
    engine.select_sheets(r)
    assert r.sheets == ["s#3"] and r.steps[0]["facts"]["rejected"] == []
    r = Run({}, asked=["s#4"])                                  # a sheet the person NAMED that is not for the trade: said
    engine.select_sheets(r)
    assert r.steps[0]["facts"]["rejected"][0]["sheet"] == "s#4"


# ── quantity intent and the hand-off's stated limits (2026-10-28) ─────────────────────────────────────────────────

QUANTITY_ASKS = [
    # (phrasing, scope): a quantity of work, a takeoff when nothing is measured
    ("ceiling area per room", "ceiling"), ("How much paint do I need for room 106?", "paint"),
    ("How many SF of ACT is there?", "ceiling"), ("how many LF of base in the corridors", "base"),
    ("What's the area of these floors?", "floor"), ("how much carpet for the second-floor offices", "floor"),
    ("total square footage of LVT", "floor"), ("how much drywall on the third floor", "wall"),
]
NOT_QUANTITY = [
    # a count of schedule rows, a printed fact, a room's printed area, a type or height: lookups that never write
    ("How many doors are scheduled", "schedule"), ("How many light fixture types are scheduled and what are they?", "schedule"),
    ("how much carpet is listed on the finish schedule", "schedule"), ("How big is the building?", "project_facts"),
    ("What are the room areas for the classrooms and offices?", "room"), ("What are the ceiling heights?", "room"),
]


@pytest.mark.parametrize("text,scope", QUANTITY_ASKS)
def test_a_quantity_of_work_is_a_takeoff_when_nothing_is_measured(text, scope):
    from agent_v2 import record
    c = record.classify(text)
    assert (c["class"], c["kind"], c["write"], c["args"]["scope"]) == ("action", "quantity", True, scope), (text, c)
    assert record.write_allowed(text) and record.write_allowed(text, "no-such-project")


@pytest.mark.parametrize("text,kind", NOT_QUANTITY)
def test_a_count_of_scheduled_rows_or_a_printed_area_stays_a_lookup(text, kind):
    from agent_v2 import record
    c = record.classify(text, ["CLASSROOM", "OFFICE"])
    assert (c["class"], c["kind"], c["write"]) == ("lookup", kind, False), (text, c)


def test_a_quantity_the_record_has_measured_is_answered_from_it_and_never_rerun(monkeypatch):
    from agent_v2 import record
    rec = {"entities": {
        "condition:c1": {"id": "condition:c1", "kind": "condition", "label": "ACT-1 ceiling", "facts": {"code": "ACT-1"}},
        "condition:c2": {"id": "condition:c2", "kind": "condition", "label": "Carpet CPT-1", "facts": {"code": "CPT-1"}},
        "quantity:c1:s1": {"id": "quantity:c1:s1", "kind": "quantity", "sheet_ids": ["s1"],
                           "facts": {"value": 1234.5, "unit": "sf", "status": "pencil", "shapes": 9}},
        "sheet:s1": {"id": "sheet:s1", "kind": "sheet", "facts": {"number": "A-121"}}},
        "links": {"l1": {"from": "condition:c1", "to": "quantity:c1:s1", "rel": "measured_as"}}}
    monkeypatch.setattr(record, "_record_doc", lambda pid: rec)
    c = record.classify("How many SF of ACT is there?", project_id="p")
    assert (c["class"], c["op"], c["write"]) == ("lookup", "quantity_facts", False)
    assert not record.write_allowed("ceiling area per room", "p")
    assert record.write_allowed("how much carpet is there", "p")         # a carpet condition with no quantity: take off
    res = record.answer("p", "quantity_facts", c["arg"], c["args"])
    assert res["status"] == "ok" and res["quantities"][0]["sheet"] == "A-121"
    assert record.answered_in_code("quantity_facts", res)
    text = record.render("quantity_facts", res)
    assert "1,234.5 sf pencil on A-121" in text and "proposals until you accept" in text


def test_the_handoff_says_what_the_indexed_record_does_not_hold_and_offers_a_bounded_read():
    from agent_v2 import record
    # nothing in the record: stated in code, with the named sheet to read, never filled in
    c = record.classify("What does the hatch pattern mean on A-101?")
    assert c["args"]["graphics"] and c["op"] == "search_record"
    miss = {"status": "not_in_record", "query": "A-101", "searched": ["record entities"], "say": "Nothing matching"}
    note = record.handoff_note(c["op"], c["arg"], miss, c, None)
    assert "NOT IN THE INDEXED RECORD" in note and "could not read it from the indexed text" in note
    assert "NEEDS THE DRAWING'S GRAPHICS" in note and "sheet A-101" in note and "Never" in note
    # a detail's layers: what the record prints is recited, the build-up itself is stated as not indexed
    # (2026-10-28: a detail's layers are first read from the assembly the record holds: its printed callouts)
    c = record.classify("What are the layers in detail 5/A-501?")
    assert c["op"] == "assembly_facts" and c["args"]["ref"] == "detail 5 on A-501" and c["args"]["graphics"]
    found = {"status": "ok", "query": "A-501", "results": [{"id": "sheet:a501", "label": "A-501 WALL SECTIONS"}],
             "graphics_question": True}
    assert not record.answered_in_code("search_record", found)
    note = record.handoff_note(c["op"], c["arg"], found, c, None)
    assert "NEEDS THE DRAWING'S GRAPHICS" in note and "detail 5 on A-501" in note
    assert "NOT IN THE INDEXED RECORD" not in note
    # the record holds no such detail: the hand-off states it, with the detail to read, never a guessed build-up
    none = {"status": "not_in_record", "query": "detail 5/A-501", "searched": ["sections and details"],
            "graphics_question": True}
    note = record.handoff_note(c["op"], c["arg"], none, c, None)
    assert "NOT IN THE INDEXED RECORD" in note and "NEEDS THE DRAWING'S GRAPHICS" in note and "detail 5 on A-501" in note
    # an ordinary answer with content carries neither line
    room = {"status": "partial", "rooms": [{"room": "101", "finishes": {"floor": "LVT-1"}}], "missing": ["no base"]}
    note = record.handoff_note("room_facts", "101", room, record.classify("What are the finishes in room 101?"), None)
    assert "NOT IN THE INDEXED RECORD" not in note and "GRAPHICS" not in note
    # a code not in the record states it, naming the page the record points at
    empty = {"status": "not_in_record", "query": "Z9", "relevant_pages": [{"sheet": "A-301", "why": "the legend on A-301"}]}
    note = record.handoff_note("lookup_mark", "Z9", empty, record.classify("What is Z9?"), None)
    assert "NOT IN THE INDEXED RECORD" in note and "sheet A-301" in note
    assert record.found_nothing({"status": "partial", "missing": ["x"], "rooms": []})
    assert not record.found_nothing({"status": "partial", "rooms": [{"room": "101"}]})
