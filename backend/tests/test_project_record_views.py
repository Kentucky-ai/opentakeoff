"""Drawn tags attributed to the titled view that holds them (2026-10-28, c13.9). A sheet that prints several views (a
first and a second floor ceiling plan, an enlarged plan beside one) shares one keynote legend between them: a keynote,
code or mark applies to a view only where its tag is drawn inside that view. The record says, for every drawn tag, the
view it is in (or that it is in no titled view); the legend, keynote and mark answers list the views per entry, and a
question naming a view, floor or level keeps the entries drawn in it and says which are not. Fictional fixtures only;
no customer data."""
import pytest

from agent_v2 import record as front
from project_record import answers, details, notes, printed
from project_record.plans import Part
from project_record.schema import add_source, source as make_source

H = 0.006
SHEET = "rcp#1"


def _line(text, x, y, w=None):
    return (text, x, y, x + (w or 0.006 * len(text)), y + H)


def _page():
    """A-121: SECOND FLOOR REFLECTED CEILING PLAN on top (title at y 0.45); FIRST FLOOR REFLECTED CEILING PLAN and an
    ENLARGED TOILET ROOM PLAN side by side below (titles at y 0.92); one keynote legend top right."""
    items = [
        _line("SUSPENDED ACOUSTICAL CEILING GRID", 0.30, 0.30),        # a callout of the second floor view
        _line("2", 0.03, 0.45, 0.006), _line("SECOND FLOOR REFLECTED CEILING PLAN", 0.05, 0.45),
        _line("SCALE: 1/8\" = 1'-0\"", 0.05, 0.465),
        _line("1", 0.03, 0.92, 0.006), _line("FIRST FLOOR REFLECTED CEILING PLAN", 0.05, 0.92),
        _line("SCALE: 1/8\" = 1'-0\"", 0.05, 0.935),
        _line("3", 0.53, 0.92, 0.006), _line("ENLARGED TOILET ROOM PLAN", 0.55, 0.92),
        _line("SCALE: 1/4\" = 1'-0\"", 0.55, 0.935),
        _line("KEYNOTE LEGEND", 0.70, 0.03),
    ]
    return {"page": 1, "w": 1000, "h": 1000, "has_text": True, "sheet_no": "A-121",
            "items": [[t, x0, y0, x1, y1] for t, x0, y0, x1, y1 in items]}


def _tag(e, box, text):
    add_source(e, make_source(SHEET, box, text, "drawn_tag"))


def _part():
    part = Part()
    part.entity("sheet", SHEET, "A-121 — REFLECTED CEILING PLANS", sheet_ids=[SHEET], facts={"number": "A-121"})
    rows = []
    texts = {"K1": "REMOVE EXISTING ACOUSTICAL TILE AND GRID", "K2": "PATCH GYPSUM BOARD CEILING TO MATCH",
             "K3": "NEW MOISTURE RESISTANT GYPSUM BOARD CEILING"}
    sched = part.entity("schedule", "tk1", "KEYNOTE LEGEND (A-121)", sheet_ids=[SHEET],
                        facts={"title": "KEYNOTE LEGEND", "kind": "keynotes", "schedule_type": "keynotes", "sheet": SHEET,
                               "sheet_number": "A-121", "headers": ["KEYNOTE", "DESCRIPTION"], "rows": 3, "row_ids": []},
                        sources=[make_source(SHEET, [0.70, 0.03, 0.86, 0.04], "KEYNOTE LEGEND", "schedule_title")])
    for i, (k, t) in enumerate(texts.items()):
        y = 0.05 + 0.02 * i
        row = part.entity("row", f"tk1:{k}", f"{k} — KEYNOTE LEGEND", sheet_ids=[SHEET],
                          facts={"key": k, "schedule": sched["id"], "sheet": SHEET, "table_title": "KEYNOTE LEGEND",
                                 "cells": {"KEYNOTE": k, "DESCRIPTION": t}},
                          sources=[make_source(SHEET, [0.70, y, 0.86, y + 0.012], k, "schedule_row")])
        rows.append(row["id"])
        n = part.entity("note", f"{SHEET}:{k}", f"Keynote {k} (A-121)", sheet_ids=[SHEET],
                        facts={"text": t, "kind": "keynote", "key": k, "heading": "KEYNOTE LEGEND", "schedule": sched["id"]},
                        sources=[make_source(SHEET, [0.70, y, 0.86, y + 0.012], t, "keynote_row")])
        _tag(n, [0.701, y + 0.001, 0.709, y + 0.007], k)     # the legend's own printed key: no placement
    sched["facts"]["row_ids"] = rows
    E = part.entities
    _tag(E[f"note:{SHEET}:K1"], [0.20, 0.20, 0.206, 0.206], "K1")     # second floor
    _tag(E[f"note:{SHEET}:K1"], [0.40, 0.35, 0.406, 0.356], "K1")     # second floor
    _tag(E[f"note:{SHEET}:K2"], [0.20, 0.60, 0.206, 0.606], "K2")     # first floor
    _tag(E[f"note:{SHEET}:K3"], [0.65, 0.70, 0.656, 0.706], "K3")     # enlarged toilet room (right column)
    act = part.entity("code", "ACT1", "ACT-1", facts={"family": "ceiling", "key": "ACT-1"}, sheet_ids=[SHEET])
    _tag(act, [0.10, 0.10, 0.11, 0.106], "ACT-1")                       # second floor
    _tag(act, [0.10, 0.70, 0.11, 0.706], "ACT-1")                       # first floor
    _tag(act, [0.30, 0.97, 0.31, 0.976], "ACT-1")                       # below every title: in no titled view
    info = {"pages": {SHEET: _page()}, "number": {SHEET: "A-121"}, "by_number": {"A121": [SHEET]}}
    details.build_part(part, info, {}, {"regions": {}})
    details.tags_to_views(part, info, {"regions": {}})
    return part


def _record_of(part):
    return {"entities": part.entities, "links": part.links, "conflicts": [], "unresolved": [], "state": "ready", "parts": {}}


@pytest.fixture
def rec(monkeypatch):
    r = _record_of(_part())
    monkeypatch.setattr(answers, "_record", lambda project_id, project_dir=None: r)
    return r


SECOND = "2/A-121 SECOND FLOOR REFLECTED CEILING PLAN"
FIRST = "1/A-121 FIRST FLOOR REFLECTED CEILING PLAN"
TOILET = "3/A-121 ENLARGED TOILET ROOM PLAN"


def _views(e):
    return [x["view"] for x in e["facts"].get("drawn_in_views") or []]


# ── the record ──────────────────────────────────────────────────────────────

def test_every_drawn_tag_is_attributed_to_the_view_that_holds_it():
    part = _part()
    E = part.entities
    assert [v["view"] for v in E[f"sheet:{SHEET}"]["facts"]["views_read"]] == [SECOND, FIRST, TOILET]
    assert _views(E[f"note:{SHEET}:K1"]) == [SECOND]
    assert E[f"note:{SHEET}:K1"]["facts"]["drawn_in_views"][0]["tags"] == 2      # the legend's own key is not counted
    assert _views(E[f"note:{SHEET}:K2"]) == [FIRST]
    assert _views(E[f"note:{SHEET}:K3"]) == [TOILET]                         # the right column of the lower row
    assert "drawn_outside_views" not in E[f"note:{SHEET}:K1"]["facts"]
    act = E["code:ACT1"]["facts"]
    assert sorted(_views(E["code:ACT1"])) == sorted([SECOND, FIRST])
    assert act["drawn_outside_views"] == [{"sheet_id": SHEET, "sheet": "A-121", "tags": 1}]
    # the view's detail entity lists the marks drawn in it
    d = E[f"detail:{SHEET}:2"]
    assert {t["mark"] for t in d["facts"]["drawn_tags"]} == {"K1", "ACT-1"}


def test_view_regions_split_a_row_of_titles_at_their_left_edges():
    cols = details.view_columns([{"title": "A", "ref": "1", "bbox": [0.05, 0.9, 0.3, 0.91]},
                                 {"title": "B", "ref": "2", "bbox": [0.55, 0.9, 0.8, 0.91]},
                                 {"title": "C", "ref": "3", "bbox": [0.05, 0.4, 0.3, 0.41]}])
    assert details.view_of([0.5, 0.6, 0.51, 0.61], cols)["title"] == "A"     # left of B's title: A's column
    assert details.view_of([0.6, 0.6, 0.61, 0.61], cols)["title"] == "B"
    assert details.view_of([0.6, 0.2, 0.61, 0.21], cols)["title"] == "C"     # above the upper title row
    assert details.view_of([0.2, 0.95, 0.21, 0.96], cols) is None             # below every title
    assert details.view_of([0.95, 0.2, 0.96, 0.21], cols) is None             # the title-block strip


def test_levels_and_views_named_by_a_question():
    assert answers.levels_named("2nd floor ceiling") == {"SECOND"}
    assert answers.levels_named("level 2 keynotes") == {"SECOND"}
    assert answers.levels_named("L2 keynotes", short=True) == {"SECOND"}
    assert answers.levels_named("L18 AOB - SECOND FLOOR PLAN") == {"SECOND"}     # a title's L18 is no level
    assert answers.levels_named("roof plan") == {"ROOF"}


def test_a_question_names_a_view_by_level_number_or_unique_title_words(rec):
    v = answers._View(rec)
    assert [x["view"] for x in answers.views_named(v, "keynotes on the second floor ceiling plan")] == [SECOND]
    assert [x["view"] for x in answers.views_named(v, "keynotes on the enlarged toilet room plan")] == [TOILET]
    assert [x["view"] for x in answers.views_named(v, "keynotes in detail 3 on A-121")] == []    # "3" alone is no view number
    assert answers.views_named(v, "keynotes on the reflected ceiling plan") == []              # two views carry those words


# ── the answers ─────────────────────────────────────────────────────────────

def test_keynotes_of_a_named_view_keep_only_those_drawn_in_it(rec):
    res = notes.note_facts("p", "what keynotes are on the second floor reflected ceiling plan")
    assert [n["number"] for n in res["notes"]] == ["K1"]
    assert res["notes"][0]["drawn_in_views"] == [SECOND]
    assert res["view_asked"] == [SECOND]
    assert {g["number"]: g["drawn_in"] for g in res["notes_not_drawn_in_view"]} == {"K2": [FIRST], "K3": [TOILET]}
    text = front.render("note_facts", res)
    assert "K1" in text and f"Not drawn in {SECOND}: keynote K2" in text
    note = front.handoff_note("note_facts", "q", res)
    assert "- VIEWS:" in note and "not drawn in it: K2, K3" in note


def test_a_view_with_no_keynote_drawn_says_so_and_recites_none(rec):
    res = notes.note_facts("p", "what does keynote K3 on A-121 say about the first floor")
    assert res["status"] == "partial" and res["notes"] == []
    assert res["notes_not_drawn_in_view"][0]["drawn_in"] == [TOILET]
    assert "No keynote K3 on A-121 is drawn in " + FIRST in res["say"]


def test_every_keynote_lists_its_views_without_a_view_asked(rec):
    res = notes.note_facts("p", "what does keynote K1 on A-121 say")
    assert [n["number"] for n in res["notes"]] == ["K1"] and res["notes"][0]["drawn_in_views"] == [SECOND]
    assert "view_asked" not in res


def test_the_keynote_legend_rows_by_view(rec):
    res = answers.schedule_facts("p", "keynote legend on A-121 for the first floor")
    x = res["schedules"][0]
    assert [r["row"] for r in x["rows"]] == ["K2"]
    assert {g["row"]: g["drawn_in"] for g in x["rows_not_drawn_in_view"]} == {"K1": [SECOND], "K3": [TOILET]}
    assert x["rows_not_drawn_in_view"][0]["text"] == "REMOVE EXISTING ACOUSTICAL TILE AND GRID"
    assert "1 of the 3 rows" in x["say_view"]
    text = front.render("schedule_facts", {**res, "want": "rows"})
    assert "Drawn in: " + FIRST in text and "Not drawn in " + FIRST + ": K1" in text
    every = answers.schedule_facts("p", "keynote legend on A-121")["schedules"][0]
    assert [r["row"] for r in every["rows"]] == ["K1", "K2", "K3"]
    assert {r["row"]: r["drawn_in_views"] for r in every["rows"]} == {"K1": [SECOND], "K2": [FIRST], "K3": [TOILET]}
    assert every["views_on_sheet"] == [SECOND, FIRST, TOILET]


def test_a_mark_lists_its_views_and_tags_in_no_titled_view(rec):
    res = answers.lookup_mark("p", "ACT-1")
    m = res["matches"][0]
    assert sorted(x["view"] for x in m["drawn_in_views"]) == sorted([SECOND, FIRST])
    assert m["drawn_not_in_titled_view"] == [{"sheet": "A-121", "tags": 1, "say": "not inside a titled view"}]
    text = front.render("lookup_mark", res)
    assert "Tags drawn in: " in text and "not inside a titled view" in text


def test_printed_mentions_of_a_named_view_set_apart_the_keynotes_not_drawn_there(rec):
    res = printed.product_facts("p", "second floor ceiling gypsum board")
    assert res["view_asked"] == [SECOND]
    assert {g["number"] for g in res["keynotes_not_drawn_in_view"]} == {"K2", "K3"}
    assert not any(m.get("number") in ("K2", "K3") for m in res["mentions"])
    assert [d["number"] for d in res["keynotes_drawn_in_view"]] == ["K1"]      # drawn there, whatever its words


def test_tags_counted_past_the_kept_boxes_leave_the_view_unknown_never_not_drawn():
    e = {"facts": {"drawn_in_views": [{"sheet_id": "s", "view": "2/X B"}], "drawn_tags_unplaced": 30}}
    asked = [{"sheet_id": "s", "view": "1/X A"}]
    assert answers.view_fit(e, "s", asked) == "unknown"
    assert answers.view_fit({"facts": {"drawn_in_views": [{"sheet_id": "s", "view": "2/X B"}]}}, "s", asked) == "not"
    assert answers.view_fit({"facts": {"drawn_in_views": [{"sheet_id": "s", "view": "1/X A"}]}}, "s", asked) == "in"


def test_questions_about_a_views_keynotes_route_to_the_keynotes_and_letter_numbers_are_read():
    for q in ("what keynotes are on the second floor ceiling plan?", "which keynotes apply to level 2?"):
        c = front.classify(q)
        assert c["op"] == "note_facts", q
    assert notes.ask("what does keynote D34 say")["number"] == "D34"
    assert notes.ask("what does keynote 3 say")["number"] == "3"


def test_a_view_over_no_scale_with_its_number_at_the_right_is_a_view():
    """MEP detail sheets print "No Scale" and put the bubble at the title's right end."""
    from project_record import details
    rows = [["WALL MOUNTED FURNITURE FEED", 0.4767, 0.6908, 0.5817, 0.7024], ["4", 0.6542, 0.6938, 0.6589, 0.7054],
            ["No Scale", 0.4767, 0.7037, 0.4936, 0.7096], ["PROVIDE 1-1/4\" CONDUIT", 0.48, 0.60, 0.56, 0.605]]
    got = details.views(rows)
    assert [(v["n"], v["title"]) for v in got] == [("4", "WALL MOUNTED FURNITURE FEED")]


def test_a_table_column_far_left_of_a_details_title_is_not_its_callouts():
    from project_record import details
    view = {"n": "4", "title": "WALL MOUNTED FURNITURE FEED", "bbox": [0.477, 0.69, 0.66, 0.705],
            "title_bbox": [0.477, 0.69, 0.58, 0.70]}
    own = {"text": "BOX TO BE MOUNTED 18\" TO CENTER", "bbox": [0.47, 0.575, 0.50, 0.589]}
    table = [{"text": f"TBB ROW {i}", "bbox": [0.1935, 0.47 + i * 0.02, 0.25, 0.48 + i * 0.02]} for i in range(5)]
    level = {"text": "LEVEL 1 0\"", "bbox": [0.25, 0.60, 0.30, 0.61]}
    got = details._assign([own, *table, level], [view])[id(view)]
    assert own in got and not any(t in got for t in table) and level not in got
    plan = {**view, "title": "ENLARGED PARTIAL PLAN - NORTH"}
    assert level in details._assign([own, level], [plan])[id(plan)]       # a plan spreads left of its title


