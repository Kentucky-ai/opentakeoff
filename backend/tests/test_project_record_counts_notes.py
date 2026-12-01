"""Deterministic answers before the model (2026-10-28, r1 classes): counts scoped to the sheet named, read from the
printed tags of that sheet only (schedule / legend / note text on it not counted), checked against the schedule's
quantity column, and said plainly when the symbols carry no tag; bid alternates with their full printed text and
itemised scope lines (a list, a run-on paragraph, a table) and the classifier routing alternate questions to them;
notes quoted word for word. Fictional fixtures only; no customer data."""
import pytest

from project_record import answers, facts as F, notes
from project_record.schema import new_entity


# ── fixtures ────────────────────────────────────────────────────────────────

def _page(lines, grid=None):
    """A plan_index page: `lines` are (text, box) or (text, box, below_index); every line is one item."""
    items, out = [], []
    for i, ln in enumerate(lines):
        text, box = ln[0], ln[1]
        below = ln[2] if len(ln) > 2 else -1
        items.append([text, *box])
        out.append([text, [[i, 0, len(text)]], below])
    page = {"page": 1, "w": 1000, "h": 1000, "rotation": 0, "has_text": True, "sheet_no": "X-1", "items": items,
            "lines": out, "spans": [[t, b[0], b[1], b[2] - b[0], b[3] - b[1], 0] for t, *b in items],
            "reading": {"engines": [{"engine": "visible", "mode": "on", "status": "read", "removed_items": 0}]}}
    if grid:
        page["grid_reply"] = grid
    return page


def _sheet(key, number, discipline, sheet_type="plans"):
    return new_entity("sheet", key, number, facts={"number": number, "discipline": discipline, "sheet_type": sheet_type,
                                                    "title": f"{discipline} sheet"})


def _record(printed_marks, extra=()):
    """A small set: P-101 plumbing plan, A-101 architectural plan, P-601 the plumbing fixture schedule (QTY column)."""
    ents = [_sheet("s#1", "P-101", "plumbing"), _sheet("s#2", "A-101", "architectural"),
            _sheet("s#3", "P-601", "plumbing", "schedules_and_diagrams")]
    sched = new_entity("schedule", "t1", "PLUMBING FIXTURE SCHEDULE", sheet_ids=["s#3"],
                       facts={"title": "PLUMBING FIXTURE SCHEDULE", "kind": "plumbing_fixture", "sheet_number": "P-601",
                              "row_ids": ["row:t1:WC1", "row:t1:L1", "row:t1:FD1"]},
                       sources=[{"sheet_id": "s#3", "bbox_norm": [0.5, 0.1, 0.9, 0.3], "text": "PLUMBING FIXTURE SCHEDULE"}])
    rows = [new_entity("row", f"t1:{k}", k, sheet_ids=["s#3"],
                       facts={"key": mark, "schedule": "schedule:t1", "cells": {"MARK": mark, "DESCRIPTION": desc, "QTY": qty}},
                       sources=[{"sheet_id": "s#3", "bbox_norm": box, "text": mark}])
            for k, mark, desc, qty, box in (("WC1", "WC-1", "WATER CLOSET, FLOOR MOUNTED", "4", [0.5, 0.12, 0.9, 0.15]),
                                            ("L1", "L-1", "LAVATORY, WALL HUNG", "2", [0.5, 0.15, 0.9, 0.18]),
                                            ("FD1", "FD-1", "FLOOR DRAIN", "", [0.5, 0.18, 0.9, 0.21]))]
    # a legend on P-101 that prints WC-1 beside its symbol: not a plan instance
    legend = new_entity("legend", "s#1:WC1", "WC-1 legend (P-101)", sheet_ids=["s#1"],
                        facts={"kind": "symbol", "code": "WC-1", "description": "WATER CLOSET"},
                        sources=[{"sheet_id": "s#1", "bbox_norm": [0.80, 0.70, 0.95, 0.75], "text": "WC-1 WATER CLOSET"}])
    ents += [sched, *rows, legend, *extra]
    return {"entities": {e["id"]: e for e in ents}, "links": {}, "conflicts": [], "unresolved": [], "state": "ready",
            "parts": {"plans": {"facts": {"facts": [], "conflicts": [], "coverage": {}, "printed_marks": printed_marks}}}}


def _marks_for(lines):
    return F.printed_marks(F.page_lines(_page(lines), "s"))


@pytest.fixture
def use_record(monkeypatch):
    def use(record):
        monkeypatch.setattr(answers, "_record", lambda project_id, project_dir=None: record)
        return record
    return use


# ── printed marks ───────────────────────────────────────────────────────────

def test_printed_marks_split_lines_join_split_tags_and_flag_sentences():
    got = _marks_for([
        ("WC-1", [0.10, 0.10, 0.13, 0.11]),
        ("WC-1 WC-1 WC-1", [0.20, 0.10, 0.30, 0.11]),          # three tags printed on one line: three boxes
        ("L-", [0.40, 0.10, 0.41, 0.11]), ("1", [0.4105, 0.10, 0.414, 0.11]),   # a tag split over two items
        ("PROVIDE WC-1 WITH CARRIER AT ALL LOCATIONS SHOWN", [0.10, 0.50, 0.40, 0.51]),
        ("WOMENFD-1", [0.50, 0.10, 0.56, 0.11]),             # a tag run together with a room name
        ("L-", [0.60, 0.10, 0.61, 0.11]),                     # its number drawn as linework: unread
    ])
    wc = got["WC1"]["at"]
    assert len(wc) == 5 and [b[4] for b in wc].count("s") == 1          # one in a sentence (a note)
    assert len({round(b[0], 3) for b in wc if b[4] == ""}) == 4          # four distinct plan tags
    assert len(got["L1"]["at"]) == 1 and got["L1"]["p"] == "L-1"
    assert "WOMENFD1" in got and len(got["~L"]["at"]) == 1


# ── counts ──────────────────────────────────────────────────────────────────

def _plumbing_marks():
    p101 = _marks_for([
        ("WC-1", [0.10, 0.10, 0.13, 0.11]), ("WC-1", [0.20, 0.10, 0.23, 0.11]), ("WC-1", [0.30, 0.10, 0.33, 0.11]),
        ("WC-1 WATER CLOSET", [0.81, 0.71, 0.90, 0.72]),     # inside the legend's box
        ("NOTE: PROVIDE WC-1 CARRIERS AT EVERY LOCATION SHOWN", [0.10, 0.80, 0.50, 0.81]),
        ("MENFD-1", [0.40, 0.20, 0.45, 0.21]), ("FD-1", [0.50, 0.20, 0.53, 0.21]),
    ])
    a101 = _marks_for([("WC-1", [0.10, 0.10, 0.13, 0.11]), ("WC-1", [0.20, 0.10, 0.23, 0.11])])
    return {"s#1": p101, "s#2": a101}


def test_a_count_on_a_named_sheet_counts_only_that_sheets_plan_tags_and_checks_the_schedule(use_record):
    use_record(_record(_plumbing_marks()))
    got = answers.count_facts("p", "how many water closets are on P-101?")
    assert got["sheets"] == ["P-101"] and got["sheets_why"] == "the sheets you named"
    wc = next(m for m in got["printed_count"] if m["mark"] == "WC-1")
    assert [s["sheet"] for s in wc["on_sheets"]] == ["P-101"]               # never A-101
    p101 = wc["on_sheets"][0]
    assert p101["tags"] == 3 and wc["description"].startswith("WATER CLOSET")
    assert p101["not_counted"] == {"schedule_legend_or_note": 1, "in_a_sentence": 1}
    check = next(c for c in got["schedule_check"] if c["mark"] == "WC-1")
    # the schedule's QTY is the whole project's: checked against every plumbing plan, here P-101 alone
    assert check["scheduled_qty"] == 4 and check["tags_on_all_plans_of_discipline"] == 3 and not check["agrees"]
    assert "disagreement" in check and got["status"] == "not_taken_off"


def test_a_mark_named_with_the_sheet_counts_the_mark_and_never_the_sheet_number(use_record):
    use_record(_record(_plumbing_marks()))
    got = answers.count_facts("p", "how many WC-1 on P-101", marks=["WC-1", "P-101"])
    assert [m["mark"] for m in got["printed_count"]] == ["WC-1"]
    fd = answers.count_facts("p", "how many floor drains on sheet P-101")
    item = fd["printed_count"][0]["on_sheets"][0]
    assert item["tags"] == 2 and item["glued_to_text"][0]["printed"] == "MENFD-1"


def test_a_mark_with_no_printed_tag_on_the_sheet_is_said_plainly_never_guessed(use_record):
    use_record(_record(_plumbing_marks()))
    got = answers.count_facts("p", "how many lavatories are on P-101?")
    assert got["untagged"] == ["L-1"] and "symbol counter" in got["untagged_say"]
    assert any("symbol counter" in m for m in got["missing"])
    none = answers.count_facts("p", "how many receptacles are on P-101?")
    assert "no text tag" in none["untagged_say"]


def test_the_count_reply_names_the_sheet_the_disagreement_and_the_untagged_marks(use_record):
    from agent_v2 import record
    use_record(_record(_plumbing_marks()))
    text = record.render("count_facts", answers.count_facts("p", "how many plumbing fixtures are on P-101?"))
    assert "**Printed tags on P-101**" in text and "WC-1 (WATER CLOSET, FLOOR MOUNTED): 3 on P-101" in text
    assert "they disagree" in text and "A-101" not in text
    assert "No printed tag for L-1" in text


def test_several_schedules_with_different_quantities_are_listed_never_compared(use_record):
    sector = new_entity("schedule", "t2", "SECTOR B PLUMBING FIXTURE SCHEDULE", sheet_ids=["s#3"],
                        facts={"title": "SECTOR B PLUMBING FIXTURE SCHEDULE", "kind": "plumbing_fixture",
                               "sheet_number": "P-601", "row_ids": ["row:t2:WC1"]})
    row = new_entity("row", "t2:WC1", "WC-1", sheet_ids=["s#3"],
                     facts={"key": "WC-1", "schedule": "schedule:t2", "cells": {"MARK": "WC-1", "QTY": "1"}})
    use_record(_record(_plumbing_marks(), extra=[sector, row]))
    got = answers.count_facts("p", "how many WC-1 on P-101", marks=["WC-1"])
    checks = [c for c in got["schedule_check"] if c["mark"] == "WC-1"]
    assert sorted(c["scheduled_qty"] for c in checks) == [1, 4]
    assert all(c.get("not_compared") and "disagreement" not in c for c in checks)


def test_an_ask_with_no_mark_on_a_project_with_a_takeoff_lists_the_conditions_never_nothing_taken_off(use_record):
    # flooring trade check 2026-11-21: "which conditions does this project have, and what did each measure?" read
    # "the canvas has no takeoff conditions" (count_facts, not_taken_off) over eight measured ones
    from project_record.schema import new_link
    cond = new_entity("condition", "c1", "CPT1", facts={"finish_tag": "CPT1"})
    qty = new_entity("quantity", "c1:s#2", "c1 on s#2", sheet_ids=["s#2"],
                     facts={"value": 4044.1, "unit": "sf", "status": "accepted", "condition": "condition:c1"})
    lk = new_link("condition:c1", qty["id"], "measured_as", "takeoff", 1.0)
    rec = _record({}, extra=(cond, qty))
    rec["links"] = {lk["id"]: lk}
    use_record(rec)
    got = answers.count_facts("p", "which takeoff conditions does this project have, and what did each measure?")
    assert got["status"] == "ok" and "Nothing is taken off" not in got.get("say", "")
    assert got["canvas_conditions"] == [{"condition": "CPT1", "measured": [{"value": 4044.1, "unit": "sf", "status": "accepted", "sheet": "A-101"}]}]
    # a project with no takeoff still says so
    use_record(_record({}))
    assert answers.count_facts("p", "which takeoff conditions does this project have?")["status"] == "not_taken_off"


def test_count_questions_route_to_counts_with_the_sheet_out_of_the_marks():
    from agent_v2 import record
    c = record._classify("how many type A1 light fixtures are on E101?")
    assert c["op"] == "count_facts" and c["args"]["marks"] == ["A1"]
    c = record._classify("how many WC-1 on sheet P-101")
    assert c["op"] == "count_facts" and c["args"]["marks"] == ["WC-1"]
    assert record._classify("how many fixture types are on the lighting schedule?")["op"] == "schedule_facts"


# ── alternates ──────────────────────────────────────────────────────────────

def _alts(page):
    ctx = F._Ctx("s", "G-001", "general", F.page_lines(page, "s"), page)
    F._alternate_facts(ctx, F._grid_tables(page))
    return {(f["alternate"], f["role"]): f for f in ctx.facts}


def test_alternate_questions_route_to_the_alternates_never_to_issue_status():
    from agent_v2 import record
    for q in ("What's included in Add Alternate No. 2 per the bid documents?", "what's in alt #3",
              "how many SF of shingles are in alternate 3?", "what are the deduct alternates?",
              "Is there an alternate for the roofing?"):
        c = record._classify(q)
        assert (c["op"], c["args"].get("topic")) == ("project_facts", "alternate"), q
        assert F.match_topics(q) == ["alternate"], q
    assert record._classify("what is the issue status of the set")["args"]["topic"] == "issue"


def test_the_alternate_reply_quotes_the_text_and_lists_quantified_scope_lines():
    from agent_v2 import record
    res = {"status": "ok", "facts": [
        {"topic": "alternate", "qualifier": "ADD ALTERNATE 3", "sheet_no": "G-001", "role": "definition",
         "text": "ADD ALTERNATE 3: REMOVE EXISTING ROOFING, PROVIDE 7,800 SF SHINGLES", "quote_verbatim": True,
         "scope_items": [{"text": "REMOVE EXISTING ROOFING"}, {"text": "PROVIDE 7,800 SF SHINGLES", "qty": "7,800", "unit": "SF"}]},
        {"topic": "alternate", "qualifier": "ALTERNATE 3", "sheet_no": "A-201", "role": "plan_reference",
         "text": "(ALT 3) SHINGLES", "occurrences": 2}]}
    text = record.render("project_facts", res)
    assert "> ADD ALTERNATE 3: REMOVE EXISTING ROOFING, PROVIDE 7,800 SF SHINGLES" in text
    assert "- PROVIDE 7,800 SF SHINGLES [7,800 SF]" in text and "A-201: \"(ALT 3) SHINGLES\" (×2)" in text
    assert record.verbatim_texts(res)[0][1].startswith("ADD ALTERNATE 3")


# ── notes ───────────────────────────────────────────────────────────────────

def _note(sheet, key, heading, text, kind="general"):
    return new_entity("note", f"{sheet}:{key}", f"Note {key}", sheet_ids=[sheet],
                      facts={"text": text, "kind": kind, "key": key, "heading": heading},
                      sources=[{"sheet_id": sheet, "bbox_norm": [0.7, 0.1, 0.9, 0.2], "text": text[:40]}])


def test_a_note_is_found_by_number_sheet_and_heading_and_quoted_whole(use_record):
    from agent_v2 import record
    long = ("3.\nALL SUPPLY AND WASTE LINES SHALL BE CONCEALED IN ADJACENT WALL, FLOOR, AND CEILING,\n"
            "UNLESS NOTED OTHERWISE, AT NO ADDITIONAL COST TO THE OWNER.")
    use_record(_record({}, extra=[
        _note("s#1", "3", "PLUMBING GENERAL NOTES", long),
        _note("s#2", "3", "PARTITION NOTES", "3. NON-RATED PARTITIONS SHALL EXTEND TO THE STRUCTURE ABOVE."),
        _note("s#2", "4", "KEYED NOTES", "4. EXISTING DOOR TO REMAIN.", kind="keynote")]))
    got = notes.note_facts("p", "what does note 3 on P-101 say?")
    assert got["status"] == "ok" and len(got["notes"]) == 1 and got["quote_verbatim"]
    n = got["notes"][0]
    assert n["sheet"] == "P-101" and n["number"] == "3" and n["text"].endswith("AT NO ADDITIONAL COST TO THE OWNER.")
    text = record.render("note_facts", got)
    assert "UNLESS NOTED OTHERWISE, AT NO ADDITIONAL COST TO THE OWNER." in text and "P-101" in text
    both = notes.note_facts("p", "what does note 3 say")
    assert len(both["notes"]) == 2 and "say which one" in both["ambiguous"]
    by_heading = notes.note_facts("p", "what do the partition notes say?")
    assert [x["sheet"] for x in by_heading["notes"]] == ["A-101"]
    assert notes.note_facts("p", "what does keynote 4 say")["notes"][0]["kind"] == "keynote"
    miss = notes.note_facts("p", "what does note 9 on P-101 say")
    assert miss["status"] == "not_in_record"


def test_note_questions_route_to_the_note_and_the_handoff_lists_the_text_to_quote():
    from agent_v2 import record
    for q in ("what does keynote 3 on A-101 say?", "read me general note 2 on A-004",
              "what does note 3 of the plumbing fixture schedule say?", "what do the partition notes say?"):
        assert record._classify(q)["op"] == "note_facts", q
    assert record._classify("what is the design wind speed?")["op"] == "project_facts"
    res = {"status": "ok", "notes": [{"note": "Note 3", "sheet": "P-101", "number": "3", "quote_verbatim": True,
                                      "text": "3. LINES SHALL BE CONCEALED, UNLESS NOTED OTHERWISE."}]}
    assert record.verbatim_texts(res) == [("Note 3 (P-101)", "3. LINES SHALL BE CONCEALED, UNLESS NOTED OTHERWISE.")]


def test_a_tag_bubble_stacking_its_prefix_over_its_number_is_one_printed_tag():
    from project_record import facts

    def line(i, text, box):
        return facts.Line(i, text, box, 0, -1, "s")
    lines = [line(0, "EUH", [0.50, 0.40, 0.52, 0.405]), line(1, "7", [0.505, 0.408, 0.512, 0.413]),
             line(2, "EUH", [0.10, 0.20, 0.12, 0.205]), line(3, "6", [0.105, 0.208, 0.112, 0.213]),
             line(4, "12", [0.80, 0.90, 0.81, 0.905])]        # a number far from any prefix stays its own text
    marks = facts.printed_marks(lines)
    assert sorted(k for k in marks if k.startswith("EUH")) == ["EUH6", "EUH7"]
    assert "~EUH" not in marks


def test_a_marks_drawn_total_counts_plan_tags_never_the_schedule_row_or_legend_naming_it():
    # Office Building E302A: three LT1 tags drawn in the boardroom, and the E500A schedule row naming LT1. The drawn total
    # the count and mark answers give is three; the schedule row is a source but no placement.
    from project_record.schema import add_source, source as make_source
    e = new_entity("code", "LT1@electrical", "LT1", facts={"family": "electrical"})
    add_source(e, make_source("s#43", [0.1, 0.6, 0.5, 0.61], "LT1", "schedule_row"))
    for y in (0.19, 0.20, 0.23):
        add_source(e, make_source("s#42", [0.17, y, 0.18, y + 0.004], "LT1", "drawn_tag"))
    assert e["facts"]["drawn_tags_total"] == 3
    assert e["facts"]["occurrences_total"] == 4


def test_a_count_whose_trade_has_no_plan_sheets_says_so_and_a_room_number_is_where_to_count(use_record):
    """Round 6, 2026-10-28: "how many data drops in training A126?" on a set with no technology plans counted the room
    number A126 as the mark on a cover and a general-information sheet, and offered a takeoff there. The room is where
    to count; with no plan sheet of the trade the answer says the plans are not uploaded."""
    room = new_entity("room", "A126", "A126 TRAINING", facts={"number": "A126", "name": "TRAINING"})
    cover = new_entity("sheet", "s#9", "T-001", facts={"number": "T-001", "discipline": "telecommunications",
                                                       "sheet_type": "plans", "title": "GENERAL INFORMATION"})
    use_record(_record({}, extra=(room, cover)))
    got = answers.count_facts("p", "how many data drops in training A126?", marks=["A126"])
    assert got["status"] == "not_in_record" and "no telecommunications plan sheets" in got["say"]
    assert got["rooms"] == ["A126 TRAINING"] and got["marks"] == []


def test_counts_drawn_on_the_sheet_are_read_from_the_canvas_as_it_is_now(use_record):
    """2026-12-01 (M012A): 15 AHU markers on the sheet, a condition the record holds with no sheet; "On this sheet, what
    counts did I make" read "nothing taken off". The canvas as it is now answers."""
    use_record(_record({}))
    ann = {"conditions": [{"id": "c1", "finish_tag": "AHU", "measure_kind": "count"}],
           "shapes": [{"id": f"s{i}", "sheet_id": "s#1", "condition_id": "c1", "verts_norm": [[0.1 + i / 100, 0.2]]}
                      for i in range(15)] + [{"id": "x", "sheet_id": "s#2", "condition_id": "c1", "verts_norm": [[0.5, 0.5]]}]}
    rows = answers.live_canvas_counts("p", ann, "On P-101, what counts did I make?")
    assert rows == [{"condition": "AHU", "sheet": "P-101", "sheet_id": "s#1", "shapes": 15, "measure": "count", "pending": 0}]
    both = answers.live_canvas_counts("p", ann, "what counts did I make?")
    assert {(r["sheet"], r["shapes"]) for r in both} == {("P-101", 15), ("A-101", 1)}
