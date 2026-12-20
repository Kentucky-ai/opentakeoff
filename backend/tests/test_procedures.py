"""Trade procedures (backend/procedures): the same 8 steps for every trade spec and the generic one, on small
fictional records with the measure step stubbed; needs_scale; scope-key exclusion; hatch booking above / below the
bar; room-tag booking; counts per room; roofing math; reconcile lists; the rendered receipt; single-flight; Stop
between steps; still running. No customer data."""
from __future__ import annotations

import re

import math
import time
import threading

import pytest

import procedures
from procedures import engine, quantities
from procedures.spec import TradeSpec
from project_record.schema import canonical, new_entity, new_link, source

# ── fixtures ─────────────────────────────────────────────────────────────────

NUMBER = {"architectural": "A", "electrical": "E", "telecommunications": "T", "plumbing": "P", "mechanical": "M",
          "fire_protection": "FP", "structural": "S", "civil": "C", "landscape": "L", "interiors": "I"}
DIGIT = {"plans": "1", "elevations": "2", "sections": "3", "large_scale_views": "4", "details": "5"}


class Rec:
    """A record under construction, in the record's own shapes (project_record.schema)."""

    def __init__(self):
        self.entities, self.links = {}, {}

    def add(self, kind, key, label="", **kw):
        e = new_entity(kind, key, label, **kw)
        self.entities[e["id"]] = e
        return e

    def link(self, frm, to, rel, method="exact_key", conf=1.0):
        lk = new_link(frm, to, rel, method, conf)
        self.links[lk["id"]] = lk
        self.entities[frm]["links"].append(lk["id"])
        self.entities[to]["links"].append(lk["id"])
        return lk

    def sheet(self, key, number, title, discipline="architectural", sheet_type="plans", levels=("L1",)):
        return self.add("sheet", key, f"{number} — {title}", sheet_ids=[key], facts={
            "number": number, "title": title, "view_titles": [], "discipline": discipline, "sheet_type": sheet_type,
            "levels": list(levels), "level": levels[0] if len(levels) == 1 else ""})

    def code(self, label, family, *, kind="material", title="SCHEDULE", cells=None, sheet="set.pdf#9", legend=None):
        key = canonical(label)
        c = self.add("code", key, label, facts={"family": family, "aliases": [], "plan_sheets": []})
        sched = self.entities.get(f"schedule:{kind}") or self.add("schedule", kind, title, facts={"title": title, "kind": kind})
        row = self.add("row", f"{kind}:{key}", f"{label} — {title}", sheet_ids=[sheet], facts={
            "key": label, "schedule": sched["id"], "table_title": title, "cells": {"MARK": label, **(cells or {})}})
        self.link(c["id"], row["id"], "defined_by")
        if legend:
            lg = self.add("legend", f"{legend['sheet']}:{key}", f"{label} legend", sheet_ids=[legend["sheet"]], facts={
                "kind": legend["kind"], "code": label, "description": legend.get("description", ""),
                "legend_title": legend.get("title", ""), "swatch": {"bbox_norm": [.9, .1, .92, .12],
                                                                    "signature": {"type": legend["kind"]}}})
            self.link(c["id"], lg["id"], "defined_by", "exact_key", 0.9)
        return c

    def room(self, number, sheet, bbox, codes=(), area=None):
        r = self.add("room", number, number, facts={"number": number, "names": {}, "aliases": [],
                                                   **({"area_printed": {"value": area, "unit": "sf"}} if area else {})},
                     sources=[source(sheet, bbox, number, "room_tag")], sheet_ids=[sheet])
        for c in codes:
            self.link(c["id"], r["id"], "located_in", "printed_reference", 0.95)
        return r

    def record(self):
        return {"state": "ready", "entities": self.entities, "links": self.links, "conflicts": [], "unresolved": []}


class FakePlatform:
    def __init__(self, ann=None, *, scale="set", offer=None, hatch=None, callouts=None, tool_results=None):
        self.project_id = "p1"
        self.project_dir = None
        self.ann = ann or {"conditions": [], "shapes": []}
        self.scale_state, self.offer = scale, offer
        self.hatch = hatch or {}
        self._callouts = callouts or {}
        self.tool_results = tool_results or {}
        self.calls = []
        self.refreshed = 0
        self.n = 0

    def record(self):
        return None

    def canvas(self):
        return self.ann

    def scale(self, sheet):
        return {"state": self.scale_state}

    def scale_offer(self, sheet):
        return self.offer

    def package_id(self, trade):
        return f"pkg-{trade}" if trade else ""

    def add_condition(self, body):
        self.calls.append(("add_condition", body))
        cid = f"cnd-{canonical(body['tag'])}"
        if not any(c["id"] == cid for c in self.ann["conditions"]):
            self.ann["conditions"].append({"id": cid, "finish_tag": body["tag"], "trade": body.get("trade", "")})
        return {"condition_id": cid}

    def tool(self, name, args):
        self.calls.append((name, args))
        if name in self.tool_results:
            r = self.tool_results[name]
            return r(args) if callable(r) else r
        if name == "propose_takeoff":
            ids = []
            for s in args["shapes"]:
                self.n += 1
                ids.append(f"shp-{self.n}")
                self.ann["shapes"].append({"id": ids[-1], **s, "origin": {"reviewed": False}})
            return {"proposed": len(ids), "shape_ids": ids}
        if name == "revise_proposal":
            return {"revised": len(args["revisions"])}
        return {}

    def match_hatch(self, sheet, polygon):
        key = round(polygon[0][0], 3)
        return self.hatch.get(key, self.hatch.get("*", []))

    def callouts(self, sheet):
        return self._callouts.get(sheet, [])

    def base_step(self, sheets):
        return {"by_code": {"RB-1": {"condition_id": "cnd-rb", "rooms": 1, "lf": 40.0, "proposed": 1}}, "none": [],
                "failed": []}

    def transitions_step(self, sheets):
        return {"total_lf": 6.0, "proposed": 1}, []

    def refresh(self):
        self.refreshed += 1
        return True

    def company_waste_pct(self):
        return 5.0

    def sleep(self, s):
        pass

    def named(self, name):
        return [a for n, a in self.calls if n == name]


def square(x, y, d=0.1):
    return [[x, y], [x + d, y], [x + d, y + d], [x, y + d]]


def item(kind, sheet, *, verts=None, qty=None, **kw):
    if kind == "count":
        verts, qty = verts or [[0.5, 0.5]], qty or {"ea": 1.0}
    elif kind == "linear":
        verts, qty = verts or [[0.1, 0.1], [0.5, 0.1]], qty or {"lf": 50.0}
    else:
        verts, qty = verts or square(0.2, 0.2), qty or {"sf": 100.0}
    return {"id": kw.pop("id", f"it-{kind}-{verts[0][0]}"), "sheet_id": sheet, "kind": kind, "verts": verts, "qty": qty,
            "new": True, "via": "stub", **kw}


def run(spec, rec, platform, measure=None, sheets=None, **options):
    return procedures.run("p1", spec, sheets, options={"platform": platform, "record": rec.record(),
                                                       "measure": measure, **options})


# ── every trade spec, steps 1-8 ──────────────────────────────────────────────

SAMPLE = {   # spec -> (title, discipline, sheet type, code label, family, schedule kind, description, legend kind)
    "floors": ("FIRST FLOOR FINISH PLAN", "architectural", "plans", "CPT-1", "floor", "material", "CARPET TILE", None),
    "walls": ("FIRST FLOOR FINISH PLAN", "architectural", "plans", "WC-1", "wall", "material", "VINYL WALLCOVERING", None),
    "framing": ("FIRST FLOOR PARTITION PLAN", "architectural", "plans", "1A", "wall", "wall_type", "3-5/8 STUD BOTH SIDES", None),
    "ceilings": ("FIRST FLOOR REFLECTED CEILING PLAN", "architectural", "plans", "ACT-1", "ceiling", "ceiling", "2X2 ACT", None),
    "paint": ("FIRST FLOOR FINISH PLAN", "architectural", "plans", "PT-1", "paint", "material", "EGGSHELL PAINT", None),
    "doors_windows": ("FIRST FLOOR PLAN", "architectural", "plans", "D1", "door_hw", "door", "HM DOOR", None),
    "glazing": ("FIRST FLOOR PLAN", "architectural", "plans", "SF-1", "door_hw", "window", "STOREFRONT 6'-0\" X 7'-0\"", None),
    "electrical": ("FIRST FLOOR POWER PLAN", "electrical", "plans", "A", "electrical", "lighting_fixture", "2X4 LED TROFFER", None),
    "low_voltage": ("FIRST FLOOR TECHNOLOGY PLAN", "telecommunications", "plans", "DO", "other", "equipment", "DATA OUTLET", "symbol"),
    "plumbing_fixtures": ("FIRST FLOOR PLUMBING PLAN", "plumbing", "plans", "P-1", "plumbing", "plumbing_fixture", "WATER CLOSET", None),
    "plumbing_piping": ("FIRST FLOOR PLUMBING PLAN", "plumbing", "plans", "CW", "other", "equipment", "DOMESTIC COLD WATER", "linetype"),
    "mechanical": ("FIRST FLOOR HVAC PLAN", "mechanical", "plans", "SD-1", "mechanical", "air_distribution", "SUPPLY DIFFUSER", None),
    "hvac_ductwork": ("FIRST FLOOR HVAC PLAN", "mechanical", "plans", "SA", "other", "equipment", "SUPPLY AIR DUCT", "linetype"),
    "fire_alarm": ("FIRST FLOOR FIRE ALARM PLAN", "fire_protection", "plans", "SD", "other", "equipment", "SMOKE DETECTOR", "symbol"),
    "fire_sprinkler": ("FIRST FLOOR SPRINKLER PLAN", "fire_protection", "plans", "SH-1", "fire", "fire", "PENDENT SPRINKLER HEAD", "symbol"),
    "roofing": ("ROOF PLAN", "architectural", "plans", "RF-1", "other", "material", "TPO ROOF MEMBRANE 6:12", None),
    "linear_runs": ("FIRST FLOOR PLUMBING PLAN", "plumbing", "plans", "HW", "other", "equipment", "DOMESTIC HOT WATER", "linetype"),
    "counts": ("FIRST FLOOR PLAN", "architectural", "plans", "FD", "other", "equipment", "FLOOR DRAIN", "symbol"),
    "concrete": ("FOUNDATION PLAN", "structural", "plans", "F-1", "other", "equipment", "CONTINUOUS FOOTING 12\" THICK", None),
    "masonry": ("FIRST FLOOR PLAN", "architectural", "plans", "CMU-1", "other", "material", "8\" CMU WALL", None),
    "steel": ("SECOND FLOOR FRAMING PLAN", "structural", "plans", "B-1", "other", "equipment", "W12X26 BEAM", None),
    "insulation": ("WALL SECTIONS", "architectural", "sections", "IN-1", "other", "material", "R-19 BATT INSULATION", None),
    "cladding": ("EXTERIOR ELEVATIONS", "architectural", "elevations", "MP-1", "other", "material", "METAL PANEL SIDING", None),
    "waterproofing": ("FIRST FLOOR PLAN", "architectural", "plans", "JS-1", "other", "material", "JOINT SEALANT", None),
    "casework": ("FIRST FLOOR PLAN", "architectural", "plans", "CB-1", "other", "equipment", "BASE CABINET", None),
    "specialties": ("ENLARGED TOILET PLAN", "architectural", "large_scale_views", "TA-1", "other", "toilet_accessory", "GRAB BAR", None),
    "signage": ("FIRST FLOOR SIGNAGE PLAN", "architectural", "plans", "S-1", "other", "equipment", "ROOM SIGN", None),
    "site": ("SITE PAVING PLAN", "civil", "plans", "AP-1", "site", "material", "ASPHALT PAVING", None),
    "landscaping": ("PLANTING PLAN", "landscape", "plans", "QV", "other", "equipment", "LIVE OAK TREE", "symbol"),
    "demolition": ("FIRST FLOOR DEMOLITION PLAN", "architectural", "plans", "D-1", "other", "material", "REMOVE FLOORING", None),
}


def test_every_dedicated_spec_has_a_fixture_and_valid_pieces():
    assert set(SAMPLE) == set(procedures.REGISTRY)
    for spec in procedures.REGISTRY.values():
        assert spec.check() is spec and spec.dedicated


def _fixture(name):
    title, disc, stype, label, family, kind, desc, legend_kind = SAMPLE[name]
    rec = Rec()
    number = f"{NUMBER[disc]}{DIGIT[stype]}01"
    sheet = "set.pdf#2"
    rec.sheet(sheet, number, title, disc, stype)
    rec.sheet("set.pdf#3", "G001", "COVER SHEET", "general", "general")
    legend = {"sheet": sheet, "kind": legend_kind, "description": desc,
              "title": {"symbol": "SYMBOL LEGEND", "linetype": "LINE TYPE LEGEND"}[legend_kind]} if legend_kind else None
    code = rec.code(label, family, kind=kind, cells={"DESCRIPTION": desc}, legend=legend)
    return rec, sheet, code, label, legend_kind


@pytest.mark.parametrize("name", sorted(SAMPLE))
def test_each_trade_runs_the_eight_steps_with_a_stubbed_measure(name):
    spec = procedures.REGISTRY[name]
    rec, sheet, code, label, legend_kind = _fixture(name)
    kind = {"volume": "area"}.get(spec.measure_kind, spec.measure_kind)
    lg = next((e["id"] for e in rec.entities.values() if e["kind"] == "legend"), None)

    def measure(r):
        return [item(kind, sheet, code=label, condition_tag=label, system=label, label=label, legend_id=lg,
                     height_ft=10.0)]
    p = FakePlatform()
    out = run(spec, rec, p, measure)
    assert [s["step"] for s in out["steps"]] == [1, 2, 3, 4, 5, 6, 7, 8], (name, out["steps"][-1])
    assert out["status"] == "done", (name, out["text"])
    assert out["sheets"][0]["sheet_id"] == sheet
    assert out["assigned_by"], (name, out["decisions"])
    assert out["quantities"] and out["quantities"][0]["code"] == label
    assert p.named("propose_takeoff") and p.named("propose_takeoff")[0]["shapes"][0]["condition_id"] == f"cnd-{canonical(label)}"
    body = p.named("add_condition")[0]
    assert body["tag"] == label and (body.get("trade") or "") == spec.condition_trade
    if spec.package_trade:
        assert body["work_package_id"] == f"pkg-{spec.package_trade}"
    assert p.refreshed == 1
    assert out["text"].startswith(f"**{spec.label[0].upper()}{spec.label[1:]}**") and label in out["text"]


@pytest.mark.parametrize("trade,kind", [("generic:toilet_accessory", "count"), ("generic:plumbing", "count"),
                                        ("generic:bollards", "count"), ("generic:floor", "area")])
def test_a_trade_without_a_dedicated_spec_runs_generically_from_the_record(trade, kind):
    spec = procedures.resolve(trade)
    assert spec is not None and not spec.dedicated and spec.measure_kind == kind
    rec = Rec()
    if trade == "generic:plumbing":
        rec.sheet("set.pdf#2", "P101", "FIRST FLOOR PLUMBING PLAN", "plumbing")
        rec.sheet("set.pdf#4", "A101", "FIRST FLOOR PLAN")        # not a plumbing sheet: the family's disciplines
    else:
        rec.sheet("set.pdf#2", "A101", "FIRST FLOOR PLAN")
    label = {"generic:toilet_accessory": "TA-1", "generic:plumbing": "P-1", "generic:bollards": "BL-1",
             "generic:floor": "VCT-1"}[trade]
    family = {"generic:plumbing": "plumbing", "generic:floor": "floor"}.get(trade, "other")
    rec.code(label, family, kind="toilet_accessory" if "toilet" in trade else "equipment",
             cells={"DESCRIPTION": "STEEL BOLLARDS" if "bollards" in trade else "ITEM"})
    p = FakePlatform()
    out = run(spec, rec, p, lambda r: [item(kind, "set.pdf#2", code=label, condition_tag=label)])
    assert out["status"] == "done" and out["quantities"][0]["code"] == label, out["text"]
    assert [x["sheet_id"] for x in out["sheets"]] == ["set.pdf#2"]


def test_the_generic_count_measure_counts_the_records_marks_with_count_takeoff():
    spec = procedures.resolve("generic:toilet_accessory")
    rec = Rec()
    rec.sheet("set.pdf#2", "A101", "FIRST FLOOR PLAN")
    rec.code("TA-1", "other", kind="toilet_accessory", cells={"DESCRIPTION": "GRAB BAR"})
    p = FakePlatform()

    def count(args):
        p.ann["shapes"].append({"id": "m1", "sheet_id": args["sheet_id"], "condition_id": "cnd-TA1",
                                "measure_role": "count", "verts_norm": [[.5, .5]], "computed": {"count": 1}})
        p.ann["conditions"].append({"id": "cnd-TA1", "finish_tag": "TA-1", "trade": "toilet_accessory"})
        return {"status": "done", "proposed_count": 1}
    p.tool_results["count_takeoff"] = count
    out = run(spec, rec, p)
    call = p.named("count_takeoff")[0]
    assert call["marks"] == [{"mark": "TA-1", "description": "TA-1 GRAB BAR"[:160]}] or call["marks"][0]["mark"] == "TA-1"
    assert out["status"] == "done" and out["assigned_by"] == {"mark": 1} and out["proposed_count"] == 1


def test_unknown_trade_is_named_never_guessed():
    out = procedures.run("p1", "underwater basket weaving", options={"platform": FakePlatform(), "record": {}})
    assert out["status"] == "unknown_trade" and "Trades with one:" in out["text"]


# ── sheets, scale ───────────────────────────────────────────────────────────

def _floors():
    rec = Rec()
    rec.sheet("set.pdf#1", "A101", "FIRST FLOOR PLAN")
    rec.sheet("set.pdf#2", "A161", "FIRST FLOOR FINISH PLAN")
    rec.sheet("set.pdf#3", "A201", "REFLECTED CEILING PLAN", levels=("L1",))
    cpt = rec.code("CPT-1", "floor", cells={"DESCRIPTION": "CARPET TILE"},
                   legend={"sheet": "set.pdf#2", "kind": "hatch", "title": "FINISH PLAN LEGEND"})
    vct = rec.code("PTF-2", "floor", cells={"DESCRIPTION": "PORCELAIN TILE"},
                   legend={"sheet": "set.pdf#2", "kind": "hatch", "title": "FINISH PLAN LEGEND"})
    return rec, cpt, vct


def test_floor_plan_and_finish_plan_of_one_level_run_on_the_finish_plan_and_a_bad_pick_says_why():
    rec, *_ = _floors()
    p = FakePlatform()
    out = run("floors", rec, p, lambda r: [], sheets=["set.pdf#1"])
    s1 = out["steps"][0]
    assert out["sheets"] == [{"sheet_id": "set.pdf#2", "label": "A161"}]
    assert "defined on A161" in s1["facts"]["sheets"][0]["why"]
    out = run("floors", rec, FakePlatform(), lambda r: [], sheets=["set.pdf#3"])
    assert out["steps"][0]["facts"]["rejected"][0]["label"] == "A201"
    assert "A201 was not used" in out["text"] and out["sheets"][0]["label"] == "A161"


def test_a_launcher_run_keeps_the_chosen_sheets_no_twin_swap_and_no_fallback_pick():
    rec, *_ = _floors()
    out = run("floors", rec, FakePlatform(), lambda r: [], sheets=["set.pdf#1"], strict_sheets=True)
    assert out["sheets"] == [{"sheet_id": "set.pdf#1", "label": "A101"}]          # the chat's run swaps it for A161
    out = run("floors", rec, FakePlatform(), lambda r: [], sheets=["set.pdf#3"], strict_sheets=True)
    assert out["status"] == "failed" and out["sheets"] == []                       # never the record's own pick
    assert "none of the chosen sheets is a floor finishes sheet" in out["text"] and "A201 was not used" in out["text"]
    assert "the floor finishes sheets in this set: A161." in out["text"]    # where to run it instead


def test_the_result_card_view_carries_quantities_open_items_and_next_steps_in_plain_words():
    rec, cpt, ptf = _floors()
    rec.room("101", "set.pdf#2", [0.24, 0.24, 0.26, 0.26], codes=[cpt])
    p = FakePlatform(tool_results={"raise_decision": {"question": {"id": "q-1"}}})
    out = run("floors", rec, p, lambda r: [item("area", "set.pdf#2"), item("area", "set.pdf#2", verts=square(.7, .7))])
    card = procedures.view(out)
    assert card["conditions"][0]["code"] == "CPT-1" and card["conditions"][0]["unit"] == "SF"
    question = next(i for i in card["open_items"] if i["kind"] == "question")
    assert question["question_id"] == "q-1" and question["sheet_id"] == "set.pdf#2" and len(question["at"]) == 4
    assert card["questions"] == {"raised": 1, "ids": ["q-1"]}
    assert [a["action"] for a in card["next_actions"]] == ["open_decisions", "review_suggestions"]
    assert card["next_actions"][0]["button"] == "Review 1 question"
    words = (str(card) + out["text"]).lower()
    assert not any(w in words for w in ("pencil", "procedure", "receipt", "agent:mcp", "decision(s)"))


def test_needs_scale_stops_with_the_one_click_offer_and_measures_nothing():
    rec, *_ = _floors()
    p = FakePlatform(scale="missing", offer={"sheet_id": "set.pdf#2", "sheet": "A161", "label": '1/8" = 1\'-0"'})
    called = []
    out = run("floors", rec, p, lambda r: called.append(1) or [])
    assert out["status"] == "needs_scale" and [s["step"] for s in out["steps"]] == [1, 2] and not called
    assert out["scale_offers"] and out["next_actions"][0]["action"] == "confirm_scale"
    assert "no confirmed scale" in out["text"] and not p.named("propose_takeoff")


# ── assign: scope keys, hatch, room tags, callouts ───────────────────────────

def test_a_scope_key_hatch_above_the_bar_excludes_the_area_and_reports_it():
    rec, cpt, _ = _floors()
    rec.add("scope_key", "set.pdf#2:1", "cross hatch", sheet_ids=["set.pdf#2"], facts={
        "description": "CROSS HATCH INDICATES AREAS NOT PART OF SCOPE", "swatch": {"signature": {"type": "hatch"}}})
    p = FakePlatform(hatch={0.2: [("scope:not_in_scope", 0.95), ("CPT1", 0.4)]})
    out = run("floors", rec, p, lambda r: [item("area", "set.pdf#2", verts=square(0.2, 0.2))])
    assert out["excluded"] and "NOT PART OF SCOPE" in out["excluded"][0]["why"]
    assert "Left out as outside the scope: 1 area, 100 SF" in out["text"]
    assert not p.named("propose_takeoff") and out["status"] == "none_proposed"


@pytest.mark.parametrize("ranked,booked", [([("CPT-1", 0.92), ("PTF-2", 0.50)], True),
                                           ([("CPT-1", 0.70), ("PTF-2", 0.62)], False),
                                           ([("CPT-1", 0.90), ("PTF-2", 0.85)], False)])
def test_hatch_books_only_above_score_and_margin_else_a_decision(ranked, booked):
    rec, cpt, _ = _floors()
    p = FakePlatform(hatch={"*": ranked})
    out = run("floors", rec, p, lambda r: [item("area", "set.pdf#2")])
    if booked:
        assert out["assigned_by"] == {"hatch": 1} and not out["decisions"]
        assert p.named("propose_takeoff")[0]["shapes"][0]["condition_id"] == "cnd-CPT1"
    else:
        assert not out["assigned_by"] and out["decisions"][0]["kind"] == "hatch_uncertain"
        raised = p.named("raise_decision")[0]
        assert raised["options"][0]["label"] == "CPT-1" and raised["carried"] == "A"
        assert raised["options"][0]["citations"][0]["sheet_id"] == "set.pdf#2"
        assert not p.named("propose_takeoff")
        # relates_to holds only lists of strings (it survives questions.validate_raise) and says what each answer books
        rel = raised["relates_to"]
        assert rel["sheets"] == ["set.pdf#2"] and rel["procedures"] == ["floors"]
        assert rel["option_codes"][0] == "CPT-1" and len(rel["option_codes"]) == len(raised["options"])
        assert all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in rel.values())


def test_a_room_tag_books_its_schedule_finish_and_two_finishes_become_a_decision():
    rec, cpt, ptf = _floors()
    rec.room("101", "set.pdf#2", [0.24, 0.24, 0.26, 0.26], codes=[cpt], area=100)
    rec.room("102", "set.pdf#2", [0.54, 0.54, 0.56, 0.56], codes=[cpt, ptf])
    ann = {"conditions": [{"id": "cnd-u", "finish_tag": "UNASSIGNED FLOOR"}],
           "shapes": [{"id": "s1", "sheet_id": "set.pdf#2", "condition_id": "cnd-u", "measure_role": "floor_area",
                       "verts_norm": square(0.2, 0.2), "computed": {"area_sf": 100.0}, "origin": {"reviewed": False}}]}
    p = FakePlatform(ann)

    def measure(r):
        return [{**item("area", "set.pdf#2", id="s1"), "shape_id": "s1", "condition_id": "cnd-u",
                 "condition_tag": "UNASSIGNED FLOOR", "reviewed": False, "new": False},
                item("area", "set.pdf#2", verts=square(0.5, 0.5))]
    out = run("floors", rec, p, measure)
    assert out["assigned_by"] == {"room_tag": 1}
    assert p.named("revise_proposal")[0]["revisions"] == [{"shape_id": "s1", "condition_id": "cnd-CPT1"}]
    assert out["decisions"][0]["kind"] == "two_finishes" and out["already_on_canvas"] == 1
    assert out["revised"] == 1 and out["status"] == "done"


def test_a_callout_inside_the_area_books_it(monkeypatch):
    rec, cpt, ptf = _floors()
    p = FakePlatform(callouts={"set.pdf#2": [{"text": "PTF-2", "norm": "PTF2", "x": 0.25, "y": 0.25}]})
    out = run("floors", rec, p, lambda r: [item("area", "set.pdf#2")])
    assert out["assigned_by"] == {"callout": 1} and out["quantities"][0]["code"] == "PTF-2"


def test_a_code_the_record_places_inside_the_area_books_it_when_the_plan_has_no_callout_reader():
    rec, cpt, ptf = _floors()
    rec.entities[cpt["id"]]["sources"].append(source("set.pdf#2", [0.24, 0.24, 0.26, 0.25], "CPT-1", "plan_tag"))
    p = FakePlatform(hatch={"*": [("PTF-2", 0.95), ("CPT-1", 0.4)]})        # the printed code wins over the hatch
    out = run("floors", rec, p, lambda r: [item("area", "set.pdf#2")])
    assert out["assigned_by"] == {"callout": 1} and out["quantities"][0]["code"] == "CPT-1"


def test_an_item_nothing_links_is_a_decision_never_a_guess():
    rec, *_ = _floors()
    p = FakePlatform()
    out = run("floors", rec, p, lambda r: [item("area", "set.pdf#2")])
    assert out["decisions"][0]["kind"] == "unassigned" and not p.named("propose_takeoff")
    assert out["status"] == "none_proposed" and "question for you" in out["text"]


# ── quantities ──────────────────────────────────────────────────────────────

def test_roofing_slope_hip_valley_laps_and_squares_in_code():
    assert quantities.slope_factor(4) == pytest.approx(math.sqrt(1 + (4 / 12) ** 2))
    assert quantities.slope_factor(12) == pytest.approx(math.sqrt(2))
    assert quantities.hip_valley_factor(12) == pytest.approx(math.sqrt(1.5))
    assert quantities.edge_length(30, 40) == 50
    assert quantities.lap_factor(36, 3) == pytest.approx(36 / 33)
    assert quantities.cubic_yards(270, 12) == pytest.approx(10.0)
    spec = procedures.REGISTRY["roofing"].with_(params={"lap_in": 4, "roll_width_in": 40})
    rec, sheet, code, label, _ = _fixture("roofing")
    p = FakePlatform()
    out = run(spec, rec, p, lambda r: [item("area", sheet, condition_tag=label, qty={"sf": 1000.0}),
                                       item("linear", sheet, condition_tag=label, label="VALLEY", qty={"lf": 20.0})])
    sf = next(q for q in out["quantities"] if q["unit"] == "SF")
    assert sf["qty"] == pytest.approx(1000 * math.sqrt(1 + 0.25) * 40 / 36, rel=1e-4)
    assert sf["order_qty"] == pytest.approx(sf["qty"] * 1.05, rel=1e-3) and sf["squares"] == pytest.approx(sf["order_qty"] / 100, rel=1e-3)
    lf = next(q for q in out["quantities"] if q["unit"] == "LF")
    assert lf["qty"] == pytest.approx(20 * math.sqrt(1 + 0.25 / 2), abs=0.01)
    assert "6:12 slope" in "; ".join(sf["basis"])


def test_roofing_without_a_pitch_keeps_plan_sf_and_says_so():
    rec, sheet, code, label, _ = _fixture("roofing")
    rec.entities[next(k for k in rec.entities if k.startswith("row:"))]["facts"]["cells"]["DESCRIPTION"] = "TPO MEMBRANE"
    out = run("roofing", rec, FakePlatform(), lambda r: [item("area", sheet, condition_tag=label, qty={"sf": 1000.0})])
    assert out["quantities"][0]["qty"] == 1000.0
    assert any(u["kind"] == "roof_pitch_missing" for u in out["unresolved"]) and "no roof pitch" in out["text"]


def test_drywall_board_counts_both_faces_and_layers_from_the_wall_type():
    rec, sheet, code, label, _ = _fixture("framing")
    out = run("framing", rec, FakePlatform(), lambda r: [item("linear", sheet, code=label, qty={"lf": 30.0}, height_ft=9.0)])
    board = next(q for q in out["quantities"] if q["unit"] == "SF board")
    assert board["qty"] == 30 * 9 * 2


def test_concrete_volume_from_the_printed_thickness_and_rebar_left_unresolved():
    rec, sheet, code, label, _ = _fixture("concrete")
    out = run("concrete", rec, FakePlatform(), lambda r: [item("area", sheet, code=label, condition_tag=label, qty={"sf": 270.0})])
    cy = out["quantities"][0]
    assert cy["unit"] == "CY" and cy["qty"] == pytest.approx(10.0)


def test_glazing_area_from_its_schedule_row_dimensions():
    rec, sheet, code, label, _ = _fixture("glazing")
    rec.entities[next(k for k in rec.entities if k.startswith("row:"))]["facts"]["cells"].update(WIDTH="6'-0\"", HEIGHT="7'-0\"")
    out = run("glazing", rec, FakePlatform(), lambda r: [item("count", sheet, code=label), item("count", sheet, code=label,
                                                                                               verts=[[.6, .6]])])
    sf = next(q for q in out["quantities"] if q["unit"] == "SF")
    assert sf["qty"] == 84.0 and next(q for q in out["quantities"] if q["unit"] == "EA")["qty"] == 2


def test_counts_per_room_by_point_in_polygon():
    rooms = [{"sheet_id": "s", "room": "101", "verts": square(0, 0, .5)}, {"sheet_id": "s", "room": "102", "verts": square(.5, 0, .5)}]
    pts = [{"sheet_id": "s", "verts": [[.1, .1]], "code": "A"}, {"sheet_id": "s", "verts": [[.2, .2]], "code": "A"},
           {"sheet_id": "s", "verts": [[.7, .1]], "code": "B"}, {"sheet_id": "s", "verts": [[.9, .9]], "code": "B"},
           {"sheet_id": "other", "verts": [[.1, .1]], "code": "A"}]
    assert quantities.counts_per_room(pts, rooms) == {"101": {"A": 2}, "102": {"B": 1}, "(no room)": {"B": 1, "A": 1}}
    rec, sheet, code, label, _ = _fixture("electrical")
    rec.room("101", sheet, [0.04, 0.04, 0.06, 0.06])
    ann = {"conditions": [], "shapes": [{"id": "f1", "sheet_id": sheet, "measure_role": "floor_area",
                                         "verts_norm": square(0, 0, .3), "computed": {"area_sf": 9}}]}
    out = run("electrical", rec, FakePlatform(ann), lambda r: [item("count", sheet, code=label, verts=[[.1, .1]]),
                                                               item("count", sheet, code=label, verts=[[.8, .8]])])
    assert out["per_room"] == {"101": {"A": 1}, "(no room)": {"A": 1}}
    assert "Per room: 101: 1 A" in out["text"]


def test_floors_add_base_and_transitions_in_the_same_run():
    rec, cpt, ptf = _floors()
    rec.code("RB-1", "base")
    rec.room("101", "set.pdf#2", [0.24, 0.24, 0.26, 0.26], codes=[cpt])
    out = run("floors", rec, FakePlatform(), lambda r: [item("area", "set.pdf#2")])
    assert {ln["what"] for ln in out["lines"]} == {"base"}          # one finish: no joint to derive
    rec.room("102", "set.pdf#2", [0.54, 0.54, 0.56, 0.56], codes=[ptf])
    out = run("floors", rec, FakePlatform(), lambda r: [item("area", "set.pdf#2"), item("area", "set.pdf#2", verts=square(.5, .5))])
    what = {ln["what"]: ln for ln in out["lines"]}
    assert what["base"]["qty"] == 40.0 and what["transitions"]["qty"] == 6.0
    assert out["proposed_count"] == 4 and "RB-1 (base)" in out["text"]


# ── reconcile, receipt ──────────────────────────────────────────────────────

def test_reconcile_lists_rows_quantities_rooms_and_printed_areas():
    rec, cpt, ptf = _floors()
    rec.entities[ptf["id"]]["sheet_ids"] = ["set.pdf#2"]            # printed on the plan, nothing measured
    rec.room("101", "set.pdf#2", [0.24, 0.24, 0.26, 0.26], codes=[cpt], area=150)
    rec.room("103", "set.pdf#2", [0.84, 0.84, 0.86, 0.86])           # no finish code
    ann = {"conditions": [{"id": "cnd-x", "finish_tag": "MYSTERY"}], "shapes": []}
    out = run("floors", rec, FakePlatform(ann), lambda r: [item("area", "set.pdf#2"),
                                                           {**item("area", "set.pdf#2", verts=square(.6, .1)),
                                                            "condition_id": "cnd-x", "condition_tag": "MYSTERY"}])
    rc = out["reconcile"]
    assert [r["code"] for r in rc["rows_without_quantity"]] == ["PTF-2"]
    assert rc["rooms_without_finish"][0]["room"] == "103"
    assert rc["printed_vs_measured"][0] == {"room": "101", "printed_sf": 150, "measured_sf": 100.0,
                                            "why": "printed 150 SF, measured 100 SF"}
    assert rc["quantity_without_row"][0]["condition"] == "MYSTERY"
    assert "Checked against the documents:" in out["text"] and "PTF-2" in out["text"]


def test_schedule_qty_differs_from_the_count():
    rec, sheet, code, label, _ = _fixture("plumbing_fixtures")
    rec.entities[next(k for k in rec.entities if k.startswith("row:"))]["facts"]["cells"]["QTY"] = "3"
    out = run("plumbing_fixtures", rec, FakePlatform(), lambda r: [item("count", sheet, code=label)])
    assert out["reconcile"]["schedule_qty"][0]["why"] == "the schedule says 3, 1 counted on the plans"


def test_the_receipt_renders_the_same_text_from_the_same_receipt():
    rec, cpt, _ = _floors()
    rec.room("101", "set.pdf#2", [0.24, 0.24, 0.26, 0.26], codes=[cpt])
    out = run("floors", rec, FakePlatform(), lambda r: [item("area", "set.pdf#2")])
    assert procedures.render(out) == out["text"]
    assert "| CPT-1 | 100 SF | 105 SF (5% waste) | 1 |" in out["text"]
    assert "Matched to a condition by room tag + finish schedule 1." in out["text"]
    for key in ("status", "proposed_count", "refused", "errors", "already_on_canvas"):
        assert key in out
    assert all(set(s) == {"step", "name", "status", "facts", "sources", "unresolved"} for s in out["steps"])


def test_refused_writes_are_reported_apart_from_drawing_gaps():
    rec, cpt, _ = _floors()
    rec.room("101", "set.pdf#2", [0.24, 0.24, 0.26, 0.26], codes=[cpt])
    p = FakePlatform(tool_results={"propose_takeoff": {"proposed": 0, "shape_ids": [],
                                                       "refused": [{"step": "propose", "count": 1, "why": "invalid agent token (401)"}]}})
    out = run("floors", rec, p, lambda r: [item("area", "set.pdf#2")])
    assert out["status"] == "none_proposed" and out["refused"][0]["why"].startswith("invalid agent token")
    assert "1 item was not saved" in out["text"] and "invalid agent token (401)" in out["text"]


# ── single flight, stop, still running ──────────────────────────────────────

def test_one_run_per_project_trade_and_sheet_set():
    rec, cpt, _ = _floors()
    gate, entered = threading.Event(), threading.Event()

    def slow(r):
        entered.set()
        gate.wait(5)
        return []
    first = {}
    t = threading.Thread(target=lambda: first.update(run("floors", rec, FakePlatform(), slow)))
    t.start()
    assert entered.wait(5)
    second = run("floors", rec, FakePlatform(), lambda r: [])
    other = run("floors", rec, FakePlatform(), lambda r: [], sheets=["set.pdf#2"])
    gate.set()
    t.join(5)
    assert second["status"] == "still_running" and second["joined"] and "already running" in second["text"]
    assert other.get("joined") is None
    assert first["status"] == "none_proposed"
    assert run("floors", rec, FakePlatform(), lambda r: []).get("joined") is None   # released after the first ended


def test_stop_is_honoured_between_steps():
    rec, cpt, _ = _floors()
    seen = []
    p = FakePlatform()
    out = run("floors", rec, p, lambda r: [item("area", "set.pdf#2")],
              should_stop=lambda: len(seen) >= 3, on_progress=lambda e: seen.append(e["stage"]) if e.get("state") == "done" else None)
    assert out["status"] == "stopped" and [s["step"] for s in out["steps"]] == [1, 2, 3]
    assert not p.named("propose_takeoff") and out["text"].startswith("Stopped.")


def test_a_measure_still_running_past_the_cap_is_still_running_not_a_failure():
    rec, *_ = _floors()
    p = FakePlatform(tool_results={"floor_takeoff": {"status": "running", "elapsed_s": 300}})
    out = run("floors", rec, p, None, wait_s=0.0, poll_s=0.0)
    assert out["status"] == "still_running" and "still reading" in out["text"]
    assert out["next_actions"][0]["action"] == "run_again" and not p.named("propose_takeoff")


def test_a_running_tool_is_collected_inside_the_cap():
    rec, cpt, _ = _floors()
    rec.room("101", "set.pdf#2", [0.24, 0.24, 0.26, 0.26], codes=[cpt])
    answers = [{"status": "running"}, {"status": "done", "proposed_count": 1}]
    p = FakePlatform()

    def floor(args):
        res = answers.pop(0)
        if res["status"] == "done":
            p.ann["shapes"].append({"id": "f1", "sheet_id": "set.pdf#2", "measure_role": "floor_area", "condition_id": "cnd-CPT1",
                                    "verts_norm": square(.2, .2), "computed": {"area_sf": 100}, "origin": {"reviewed": False}})
            p.ann["conditions"].append({"id": "cnd-CPT1", "finish_tag": "CPT-1"})
        return res
    p.tool_results["floor_takeoff"] = floor
    out = run("floors", rec, p, None, wait_s=60, poll_s=1)
    assert len(p.named("floor_takeoff")) == 2 and out["status"] == "done"
    assert out["assigned_by"] == {"room_tag": 1} and out["proposed_count"] >= 1 and not p.named("revise_proposal")


def test_no_record_says_so():
    out = procedures.run("p1", "floors", options={"platform": FakePlatform(), "record": {}})
    assert out["status"] == "failed" and "not read yet" in out["text"]


# ── the agent tool ──────────────────────────────────────────────────────────

def test_run_takeoff_is_an_agent_tool_that_returns_the_receipt(monkeypatch):
    import agent_tools
    monkeypatch.setattr(agent_tools, "_floors_need_tracing", lambda trade: None)   # the floor model is up in this test
    spec = agent_tools.BY_NAME["run_takeoff"]
    assert "trade" in spec["input_schema"]["properties"]
    seen = {}

    def fake(project_id, trade, sheets=None, user=None, options=None):
        seen.update(project_id=project_id, trade=trade, sheets=sheets)
        return {"status": "done", "text": "**Floor finishes** on A161: 3 item(s) proposed as pencil.", "steps": []}
    monkeypatch.setattr(engine, "run", fake)
    res = agent_tools._HANDLERS["run_takeoff"]("p1", {"trade": "floors", "sheets": ["a.pdf#2"]}, "http://x", "tok", [])
    assert seen == {"project_id": "p1", "trade": "floors", "sheets": ["a.pdf#2"]}
    assert res["json"]["status"] == "done" and res["json"]["text"].startswith("**Floor finishes**")


def test_a_scope_hatch_against_a_scheduled_room_is_a_decision_never_an_exclusion():
    rec, cpt, _ = _floors()
    rec.room("101", "set.pdf#2", [0.24, 0.24, 0.26, 0.26], codes=[cpt])
    rec.add("scope_key", "set.pdf#2:1", "cross hatch", sheet_ids=["set.pdf#2"], facts={
        "description": "CROSS HATCH = NOT IN CONTRACT", "swatch": {"signature": {"type": "hatch"}}})
    p = FakePlatform(hatch={"*": [("scope:not_in_contract", 0.93), ("CPT1", 0.3)]})
    out = run("floors", rec, p, lambda r: [item("area", "set.pdf#2")])
    assert not out["excluded"] and not out["assigned_by"]
    assert out["decisions"][0]["kind"] == "scope_key_vs_schedule" and "CPT-1" in out["decisions"][0]["title"]


def test_a_tool_condition_of_another_trades_code_is_a_decision():
    rec, cpt, _ = _floors()
    rec.code("PWT-1", "wall", cells={"DESCRIPTION": "PORCELAIN WALL TILE"})
    ann = {"conditions": [{"id": "cnd-pwt", "finish_tag": "PWT-1"}], "shapes": []}
    out = run("floors", rec, FakePlatform(ann), lambda r: [{**item("area", "set.pdf#2"), "condition_id": "cnd-pwt",
                                                             "condition_tag": "PWT-1", "shape_id": "s9", "reviewed": False}])
    assert out["decisions"][0]["kind"] == "tool_family_mismatch" and "a wall code" in out["decisions"][0]["title"]


def test_sheets_of_another_discipline_or_type_are_never_picked():
    rec = Rec()
    rec.sheet("set.pdf#1", "G001", "LIFE SAFETY PLAN", "general", "general")
    rec.sheet("set.pdf#2", "E001", "ELECTRICAL LEGEND AND PLAN NOTES", "electrical", "general")
    rec.sheet("set.pdf#3", "E101", "FIRST FLOOR POWER PLAN", "electrical", "plans")
    out = run("electrical", rec, FakePlatform(), lambda r: [], sheets=["set.pdf#1"])
    assert [s["label"] for s in out["sheets"]] == ["E101"]
    assert "general" in out["steps"][0]["facts"]["rejected"][0]["why"]


# ── the measure adapters themselves (tools faked, nothing stubbed in the engine) ─

def test_systems_map_networks_to_legend_linetypes_and_unknown_networks_are_not_questions():
    rec, sheet, code, label, _ = _fixture("plumbing_piping")
    p = FakePlatform(tool_results={
        "list_systems": {"networks": [{"id": 1, "system": "CW", "length_ft": 120.0},
                                      {"id": 2, "system_hint": "", "length_ft": 80.0, "bbox_norm": [.1, .1, .3, .3]},
                                      {"id": 3, "length_ft": 4.0}]},
        "measure_systems": {"runs": [{"network": 1, "length_ft": 120.0, "size": '1"', "system": "CW",
                                      "points_norm": [[.1, .5], [.6, .5]], "candidate_id": "cand-1"}]},
        "propose_candidates": {"proposed": 1}})
    out = run("plumbing_piping", rec, p)
    assert p.named("measure_systems")[0]["picks"] == [{"id": 1, "system": "CW"}]
    assert p.named("propose_candidates")[0] == {"candidate_ids": ["cand-1"], "condition_id": "cnd-CW"}
    assert out["assigned_by"] == {"linetype": 1} and out["quantities"][0]["qty"] == 120.0
    # an unnamed network on a plumbing sheet (walls, casework) is never a "which system?" question (owner 2026-12-04)
    assert [d["kind"] for d in out["decisions"]] == []
    assert out["status"] == "done"


def test_legend_symbols_are_counted_from_their_own_legend_drawing_and_proposed():
    rec, sheet, code, label, _ = _fixture("fire_alarm")
    p = FakePlatform(tool_results={"symbol_sweep": {"sheets": [{"sheet_id": sheet, "matches": [
        {"at_norm": [.3, .3], "score": .97}, {"at_norm": [.6, .6], "score": .95}],
        "withheld": [{"at_norm": [.7, .7], "reason": "richer variant"}]}]}})
    out = run("fire_alarm", rec, p)
    sweep = p.named("symbol_sweep")[0]
    assert sweep["seed"] == {"rect": [.9, .1, .92, .12]} and sweep["sheet_ids"] == [sheet]
    shapes = p.named("propose_takeoff")[0]["shapes"]
    assert [s["measure_role"] for s in shapes] == ["count", "count"] and out["quantities"][0]["qty"] == 2
    assert out["assigned_by"] == {"symbol": 2}
    assert any(s["kind"] == "withheld" for s in out["steps"][3]["unresolved"])


def test_wall_finishes_run_the_floors_first_on_a_plan_with_no_rooms():
    rec, sheet, code, label, _ = _fixture("walls")
    p = FakePlatform(tool_results={"floor_takeoff": {"status": "done"}, "wall_finish_takeoff": {"status": "done"}})
    out = run("walls", rec, p)
    assert [n for n, _ in p.calls if n.endswith("_takeoff")] == ["floor_takeoff", "wall_finish_takeoff"]
    assert "had no rooms yet: the floors came first" in str(out["steps"][3]["facts"]["notes"])


def test_a_trade_takeoff_with_no_schedule_falls_back_to_counting_the_records_marks():
    rec, sheet, code, label, _ = _fixture("plumbing_fixtures")
    p = FakePlatform(tool_results={"trade_takeoff": {"status": "no_schedule"}, "count_takeoff": {"status": "done"}})
    run("plumbing_fixtures", rec, p)
    assert p.named("count_takeoff")[0]["marks"][0]["mark"] == "P-1" and p.named("count_takeoff")[0]["sheet_id"] == sheet


# ── on a record the real builder made ─────────────────────────────────────────

from tests.test_project_record import PLAN, project  # noqa: E402,F401  (the record fixture: one fictional PDF)


def test_many_refusals_read_as_one_plain_line_each():
    """Live 2026-10-29: 24 identical server refusals were listed raw in the chat reply; the contractor sees one line."""
    rec, cpt, _ = _floors()
    rec.room("101", "set.pdf#2", [0.24, 0.24, 0.26, 0.26], codes=[cpt])
    why = ("Condition belongs to a different work package: CPT-2 is in Flooring and General is active. "
           "propose_candidates books only to the active package")
    p = FakePlatform(tool_results={"propose_takeoff": {"proposed": 0, "shape_ids": [],
                                                       "refused": [{"step": "propose", "count": 1, "why": why}] * 24}})
    out = run("floors", rec, p, lambda r: [item("area", "set.pdf#2")])
    assert "24 items were not saved" in out["text"]
    assert out["text"].count("different work package") == 1 and "(24×)" in out["text"]
    assert "propose_candidates" not in out["text"] and "propose:" not in out["text"]


def test_a_condition_the_trade_tool_creates_during_the_run_assigns_its_markers():
    # live 2026-10-29, sandbox demo set: "do a takeoff on the doors" -> 26 pencil markers and 26 decisions "Which doors,
    # windows and hardware condition does this item belong to?". doors_windows_takeoff created its DR- condition during
    # the run; run.condition() read the canvas cached before the measure, found nothing, and every marker it had
    # assigned fell through as unassigned. The platform hands a copy of the canvas, as the server does.
    import copy
    spec = procedures.REGISTRY["doors_windows"]
    rec, sheet, code, label, _ = _fixture("doors_windows")

    class CopyingPlatform(FakePlatform):
        def canvas(self):
            return copy.deepcopy(self.ann)
    p = CopyingPlatform()

    def doors(args):
        p.ann["conditions"].append({"id": "cnd-dr-hm", "finish_tag": "DR-HM", "trade": "doors_windows"})
        for i in range(3):
            p.ann["shapes"].append({"id": f"door-{i}", "sheet_id": sheet, "condition_id": "cnd-dr-hm",
                                    "measure_role": "count", "verts_norm": [[.2 + .1 * i, .5]], "computed": {"count": 1},
                                    "origin": {"reviewed": False}})
        return {"status": "done", "proposed_count": 3}
    p.tool_results["doors_windows_takeoff"] = doors
    out = run(spec, rec, p)
    which = [d for d in out["decisions"] if "condition does this item belong to" in str(d)]
    assert not which, which
    assert len(out["assigned_by"]) and sum(1 for d in out["decisions"]) < 3, out["decisions"]
    # the doors takeoff opens the Doors suite (the door schedule in the split, the swings on the plan), name and all
    from procedures import receipt as R
    assert out["suite"] == "doors"
    assert any(a["action"] == "open_suite" and a["kind"] == "doors" for a in R.view(out)["next_actions"])


def test_a_picked_sheet_with_no_readable_title_is_the_persons_call():
    """Kamai AEC-Geometric-Bench (2026-10-31): the title blocks are redacted, the floor run refused the sheet the person
    picked ("its titles (no title read) do not name a floor finishes sheet") and the turn came back empty. A picked sheet
    with no title read runs; a picked sheet whose title names something else is still refused; an unpicked untitled
    sheet is still not chosen by the record."""
    spec = TradeSpec(name="floors", label="floor finishes", title_any=r"FLOOR|FINISH", title_not=r"REFLECTED|CEILING")
    untitled = {"key": "s.pdf", "facts": {"title": "", "view_titles": [], "discipline": "", "sheet_type": ""}}
    ceiling = {"key": "c.pdf", "facts": {"title": "REFLECTED CEILING PLAN", "view_titles": [], "discipline": "", "sheet_type": ""}}
    assert engine.sheet_ok(spec, untitled, asked=True) == (True, "")
    assert engine.sheet_ok(spec, untitled)[0] is False
    assert engine.sheet_ok(spec, ceiling, asked=True)[0] is False


def test_a_picked_untitled_sheet_is_not_refused_for_a_discipline_read_off_its_number():
    """Kamai bench sheet_09 (2026-11-01): no title read, sheet number "H-1" -> discipline hazardous materials, and the floor
    plan the person picked was refused. With no title, the number is the only evidence: the pick decides. A titled sheet
    of another discipline, picked or not, is still refused."""
    spec = TradeSpec(name="floors", label="floor finishes", title_any=r"FLOOR|FINISH", disciplines=("architectural",))
    numbered = {"key": "h.pdf", "facts": {"title": "", "view_titles": [], "discipline": "hazardous_materials", "sheet_type": ""}}
    hazmat = {"key": "hm.pdf", "facts": {"title": "HAZARDOUS MATERIALS FLOOR PLAN", "view_titles": [],
                                        "discipline": "hazardous_materials", "sheet_type": ""}}
    assert engine.sheet_ok(spec, numbered, asked=True) == (True, "")
    assert engine.sheet_ok(spec, numbered)[0] is False
    assert engine.sheet_ok(spec, hazmat, asked=True)[0] is False


def test_a_picked_sheet_whose_title_says_nothing_about_it_runs():
    """Kamai bench sheet_14 (2026-11-01): the title read was "Unit-B", a label inside the plan, so the floor run refused
    the floor plan the person picked. Picked, a title that names nothing excluded runs; a title naming what the sheet is not
    (a reflected ceiling plan) is still refused, picked or not; unpicked, the record still does not choose it."""
    spec = TradeSpec(name="floors", label="floor finishes", title_any=r"FLOOR|FINISH", title_not=r"REFLECTED|CEILING")
    junk = {"key": "u.pdf", "facts": {"title": "Unit-B", "view_titles": [], "discipline": "", "sheet_type": ""}}
    rcp = {"key": "r.pdf", "facts": {"title": "REFLECTED CEILING PLAN", "view_titles": [], "discipline": "", "sheet_type": ""}}
    assert engine.sheet_ok(spec, junk, asked=True) == (True, "")
    assert engine.sheet_ok(spec, junk)[0] is False
    assert engine.sheet_ok(spec, rcp, asked=True)[0] is False


def test_run_takeoff_floors_sends_the_turn_to_tracing_while_the_floor_model_is_down(monkeypatch):
    # live 2026-11-08, Fire Station (team workspace): the assistant called run_takeoff floors itself twice with the
    # floor model down; the procedure proposed 0 and the turn ended asking for a scale.
    import agent_tools
    monkeypatch.setattr(agent_tools, "_service_ready", lambda spec: spec.get("service") != "floor_model")
    called = []
    monkeypatch.setattr(procedures.engine, "run", lambda *a, **k: called.append(a) or {"status": "done"})
    out = agent_tools._h_run_takeoff("p1", {"trade": "floors"}, "http://x", "t", [])["json"]
    assert out["status"] == "not_run" and out["reason"] == "floor_model_unavailable" and not called
    assert "takeoff_method(floor)" in out["text"] and "propose_floor_from_walls" in out["text"]
    assert agent_tools.summarize("run_takeoff", {"trade": "floors"}, {"json": out}).endswith("from the walls instead")
    assert agent_tools.ui_link("run_takeoff", {"trade": "floors"}, {"json": out}, "p1") is None
    assert agent_tools._floors_need_tracing("walls") is None
    monkeypatch.setattr(agent_tools, "_service_ready", lambda spec: True)
    assert agent_tools._floors_need_tracing("floors") is None


def test_a_run_that_measured_nothing_says_why_on_its_card():
    """Real-set check 2026-11-21: concrete has no detector (it totals the shapes a person drew). On a project with nothing
    drawn its card read "Nothing new suggested", as if the sheet had no concrete; the measure step's reason was dropped."""
    from procedures import receipt
    why = ("no concrete shapes on the selected sheets yet: there is no detector for this trade; draw the areas or runs "
           "on the canvas under its conditions, then run it again")
    r = {"procedure": "concrete", "label": "concrete", "status": "none_proposed", "sheets": [{"sheet_id": "plans.pdf#22"}],
         "steps": [{"step": 4, "name": "measure", "status": "nothing_measured", "facts": {"items": 0, "notes": [why]}}]}
    card = receipt.view(r)
    assert card["summary"].startswith("Nothing measured: no concrete shapes on the selected sheets yet")
    assert any(o["kind"] == "measure" and "no detector" in o["text"] for o in card["open_items"])
    # a run that did find things keeps its own summary
    r2 = {**r, "proposed_count": 3, "steps": [{"step": 4, "name": "measure", "status": "done", "facts": {"notes": []}}]}
    assert receipt.view(r2)["summary"].startswith("3 suggestions added")
def test_the_ceilings_takeoff_sees_the_acoustical_ceiling_conditions_the_app_makes():
    # drywall trade test 2026-11-21 (set 009): ACT-1 drawn on AE111 under the app's own ACT- trade ("acoustical ceiling",
    # otprofile.PREFIX_TRADES) was invisible to the ceilings run: already_on_canvas 0 and "rooms with no code" for
    # measured rooms
    import otprofile
    from procedures.trades import resolve
    act_trade = dict(otprofile.PREFIX_TRADES)["ACT-"]
    run = engine.Run("p1", resolve("ceilings"), FakePlatform(), {}, [])
    assert run.condition_is_trade({"trade": act_trade})
    assert run.condition_is_trade({"trade": "ceiling"})
    assert not run.condition_is_trade({"trade": "flooring"})


def test_a_conditions_stated_waste_is_a_fraction_and_the_run_carries_it_as_a_percent():
    # drywall trade test 2026-11-21 (set 009): ACT-1's buildup states 5% waste (waste_pct 0.05, a fraction, as every
    # buildup row stores it); the ceilings run printed waste 0.05 and ordered 1458.72 SF on 1457.99 SF (0.05%)
    from procedures.trades import resolve
    cond = {"id": "c1", "finish_tag": "ACT-1", "trade": "acoustical ceiling",
            "buildup": [{"item": "Fictional tile", "role": "finish", "waste_pct": 0.05, "waste_src": "condition"}]}
    run = engine.Run("p1", resolve("ceilings"), FakePlatform({"conditions": [cond], "shapes": []}), {}, [])
    pct, src = run.waste_pct("c1")
    assert (pct, src) == (5.0, "condition")
    assert run.waste_pct(None) == (5.0, "company default"), "the company rung is a percent already (FakePlatform: 5.0)"


def test_a_run_that_measured_nothing_says_it_looked_and_found_nothing():
    # drywall trade test 2026-11-21 (set 009): Symbol counts swept 15 legend symbols over 9 minutes, matched none, and the
    # card read only "Nothing new suggested", which reads the same as "all of it is already on the canvas"
    from procedures import receipt
    rec, *_ = _floors()
    out = run("floors", rec, FakePlatform(), lambda r: [])
    assert out["status"] == "none_proposed"
    summary = receipt.view(out)["summary"]
    assert "found nothing" in summary and "Nothing was guessed" in summary


def test_a_volume_condition_with_its_own_depth_gives_cy_and_a_deduct_is_taken_off_not_added(monkeypatch):
    """Pass 2 sitework, in the browser (ATCT S100): the run card read a 191 SF footing strip as 3,628 SF (the inner ring's hole was
    added to the outer ring) and "no thickness or depth printed: SF carried, no volume" for a volume condition that has a depth."""
    rec, sheet, code, label, _ = _fixture("concrete")

    def items(deduct_sf):
        a = item("area", sheet, code=label, condition_tag=label, qty={"sf": 1909.4}, label="strip")
        a["condition_depth_ft"] = 2.0
        rows = [a]
        if deduct_sf:
            h = item("area", sheet, code=label, condition_tag=label, qty={"sf": deduct_sf}, label="strip hole")
            h["condition_depth_ft"], h["deduct"] = 2.0, True
            rows.append(h)
        return rows
    gross = run("concrete", rec, FakePlatform(), lambda r: items(0))["quantities"][0]["qty"]
    net = run("concrete", rec, FakePlatform(), lambda r: items(1718.26))["quantities"][0]["qty"]
    assert net == pytest.approx(gross * (1909.4 - 1718.26) / 1909.4, abs=0.02), (gross, net)
    # no printed thickness anywhere: the condition's own depth is the volume (2 ft)
    monkeypatch.setattr(quantities, "THICK_RE", re.compile(r"(?!x)x"))
    out = run("concrete", rec, FakePlatform(), lambda r: items(0))
    row = out["quantities"][0]
    assert row["unit"] == "CY" and row["qty"] == pytest.approx(1909.4 * 2 / 27, abs=0.01), row
    assert not out.get("unresolved") or not any(u["kind"] == "thickness_missing" for u in out["unresolved"])


# ── the company's own models read the plans (owner 2026-12-01: "any model that's added is what should be used") ──────

def _wall_model(monkeypatch, label, calls):
    from procedures import measure as M
    monkeypatch.setattr(M, "company_model", lambda run: ("walls", {"available": True, "model": "wall-detector",
                                                                   "title": "Wall detector", "price_usd": "1.0000"}))

    def read(run, kind):
        calls.append(kind)
        run.read_by_model = kind
        return [item("linear", run.sheets[0], code=label, qty={"lf": 42.0}, via="Wall detector")]
    monkeypatch.setattr(M, "m_plan_model", read)
    own = []
    monkeypatch.setitem(M.ADAPTERS, "tool_sheet", lambda run, args: own.append(1) or [])
    return own


def test_a_framing_takeoff_asks_before_the_companys_wall_model_reads_the_plans(monkeypatch):
    rec, sheet, code, label, _ = _fixture("framing")
    calls = []
    own = _wall_model(monkeypatch, label, calls)
    out = run("framing", rec, FakePlatform(), None)
    assert out["status"] == "needs_model_ok" and calls == [] and own == [] and out["proposed_count"] == 0
    assert "Wall detector" in out["text"] and "$1.00" in out["text"] and "Nothing has run or been charged" in out["text"]


def test_approved_the_wall_model_measures_by_wall_type_and_opens_the_walls_panel(monkeypatch):
    rec, sheet, code, label, _ = _fixture("framing")
    calls = []
    own = _wall_model(monkeypatch, label, calls)
    out = run("framing", rec, FakePlatform(), None, models_ok=True)
    assert calls == ["walls"] and own == [], out["text"]              # the model read the plans, no linework tracing
    assert out["assigned_by"].get("mark") == 1 and out["proposed_count"] == 1
    assert out["suite"] == "walls" and any(a["action"] == "open_suite" and a["kind"] == "walls" for a in out["next_actions"])
    # what the chat's card gets (receipt.view): the suite's name too, or the panel opens nothing (live 2026-12-01)
    from procedures import receipt as R
    assert any(a["action"] == "open_suite" and a["kind"] == "walls" for a in R.view(out)["next_actions"])
    # under the owner's auto-approve amount it runs without asking; an unknown price never does
    calls.clear()
    assert run("framing", rec, FakePlatform(), None, auto_usd=1.0)["status"] != "needs_model_ok" and calls == ["walls"]


def test_without_the_model_the_takeoff_reads_lines_as_before(monkeypatch):
    from procedures import measure as M
    rec, sheet, code, label, _ = _fixture("framing")
    monkeypatch.setattr(M, "company_model", lambda run: None)
    own = []
    monkeypatch.setitem(M.ADAPTERS, "tool_sheet", lambda run, args: own.append(args["tool"]) or [])
    out = run("framing", rec, FakePlatform(), None)
    assert own == ["framing_takeoff"] and out.get("suite") is None and out["status"] != "needs_model_ok"


def test_a_doors_and_windows_quote_names_every_paid_model_it_runs(monkeypatch):
    """Live 2026-12-01: a windows quote of $1 ran the door detector too ($2). The quote now adds the door detector."""
    from procedures import measure as M
    rec, sheet, code, label, _ = _fixture("doors_windows")
    monkeypatch.setattr(M, "company_model", lambda run: ("windows", {"available": True, "model": "window-detector",
                                                                     "title": "Window detector", "price_usd": "1.0000"}))
    monkeypatch.setattr(M, "_door_model", lambda run: {"title": "Door detector v2", "price_usd": 1.0, "model": "kai-door-detector"})
    out = run("doors_windows", rec, FakePlatform(), None)
    assert out["status"] == "needs_model_ok" and out["proposed_count"] == 0
    assert "Window detector and Door detector v2" in out["text"] and "$2.00" in out["text"], out["text"]
    # $1 of auto-approve does not cover the $2 the two models cost
    assert run("doors_windows", rec, FakePlatform(), None, auto_usd=1.0)["status"] == "needs_model_ok"
    # only the door detector in My models: the doors takeoff still asks before running it
    monkeypatch.setattr(M, "company_model", lambda run: None)
    out = run("doors_windows", rec, FakePlatform(), None)
    assert out["status"] == "needs_model_ok" and "Door detector v2" in out["text"] and "$1.00" in out["text"]


def test_walls_the_model_finds_but_the_documents_do_not_type_are_drawn_with_their_question(monkeypatch):
    """Live 2026-12-01, an EOC plan A101: the wall model found 10 exterior walls (the 104.6 LF north wall, tagged C8B,
    among them) that the takeoff turned into questions and never drew. They are drawn now, under their printed tag or a
    'no type' condition, and each question points at its shape."""
    from procedures import measure as M
    rec, sheet, code, label, _ = _fixture("framing")
    monkeypatch.setattr(M, "company_model", lambda run: ("walls", {"available": True, "model": "wall-detector",
                                                                   "title": "Wall detector", "price_usd": "1.0000"}))

    def read(run, kind):
        run.read_by_model = kind
        return [item("linear", run.sheets[0], id="w1", code=label, qty={"lf": 42.0}, via="Wall detector", model_kind="interior"),
                item("linear", run.sheets[0], id="w2", code=None, qty={"lf": 30.0}, via="Wall detector", model_kind="exterior"),
                item("linear", run.sheets[0], id="w3", code="C8B", qty={"lf": 104.6}, via="Wall detector", model_kind="exterior")]
    monkeypatch.setattr(M, "m_plan_model", read)
    monkeypatch.setitem(M.ADAPTERS, "tool_sheet", lambda run, args: [])
    p = FakePlatform()
    out = run("framing", rec, p, None, models_ok=True)
    tags = {c["finish_tag"] for c in p.ann["conditions"]}
    assert {"EXTERIOR WALL - NO TYPE", "C8B"} <= tags, tags
    assert len(p.ann["shapes"]) == 3, p.ann["shapes"]
    assert out["proposed_count"] == 3
    held = [d for d in out["decisions"] if d["item"] in ("w2", "w3")]
    assert len(held) == 2 and all(d.get("shape_id") for d in held), held


def test_a_piping_system_the_sheet_names_without_a_legend_code_is_taken_by_system_and_size():
    """Owner 2026-12-04, Pizza Hut P2.0: vents, water and gas runs named on the plan (2"V, 1/2"HW, GAS) were not taken."""
    rec, sheet, code, label, _ = _fixture("plumbing_piping")
    p = FakePlatform(tool_results={
        "list_systems": {"networks": [{"id": 4, "system_hint": "V", "length_ft": 40.0},
                                      {"id": 5, "system_hint": "HW", "length_ft": 30.0}]},
        "measure_systems": {"runs": [{"network": 4, "length_ft": 40.0, "size": "pipe:2", "system": "V",
                                      "points_norm": [[.1, .5], [.6, .5]]},
                                     {"network": 5, "length_ft": 30.0, "size": "pipe:12", "system": "HW",
                                      "points_norm": [[.1, .6], [.6, .6]]}]}})
    out = run("plumbing_piping", rec, p)
    assert {(q["code"], q["qty"]) for q in out["quantities"]} == {('2" VENT', 40.0), ('1/2" DOMESTIC HOT WATER', 30.0)}
    assert out["decisions"] == []


def test_named_piping_runs_are_drawn_under_their_own_conditions():
    rec, sheet, code, label, _ = _fixture("plumbing_piping")
    p = FakePlatform(tool_results={
        "list_systems": {"networks": [{"id": 4, "system_hint": "V", "length_ft": 40.0}]},
        "measure_systems": {"runs": [{"network": 4, "length_ft": 40.0, "size": "pipe:2", "system": "V",
                                      "points_norm": [[.1, .5], [.6, .5]], "candidate_id": "cand-9"}],
                            "candidates": [{"network": 4, "candidate_id": "cand-9"}]}})
    out = run("plumbing_piping", rec, p)
    assert any(c.get("tag") == '2" VENT' for c in p.named("add_condition")), p.named("add_condition")


def test_named_piping_runs_land_by_candidate_id_when_measure_returns_no_points():
    """Live 2026-12-04, Pizza Hut P2.0: measure_systems hands back candidate IDs and no points, so none of the 90 pipe
    runs was proposed and their conditions were dropped empty."""
    rec, sheet, code, label, _ = _fixture("plumbing_piping")
    p = FakePlatform(tool_results={
        "list_systems": {"networks": [{"id": 4, "system_hint": "V", "length_ft": 40.0}]},
        "measure_systems": {"runs": [{"network": 4, "length_ft": 40.0, "size": "pipe:2", "system": "V",
                                      "candidate_id": "cand-9"}]},
        "propose_candidates": {"proposed": 1}})
    run("plumbing_piping", rec, p)
    calls = p.named("propose_candidates")
    assert calls and calls[0]["candidate_ids"] == ["cand-9"], calls


def test_a_fixture_marks_letters_are_not_a_piping_system_unless_the_legend_draws_it():
    """Live 2026-12-04, Pizza Hut P2.0: 597 LF booked to water closet HWC-1 because a run near its tag read 'HWC'."""
    from procedures import measure as measure_mod

    class R:
        sheets = ["s1"]
        errors = []
        unassigned_networks = []

        class spec:
            params = {"pipe_systems": True}

        def stopped(self):
            return False

        def scope_codes(self):
            return [{"id": "c1", "label": "HWC-1", "key": "HWC1"}]
    got = {}

    def fake_call(run_, name, args):
        if name == "list_systems":
            return {"networks": [{"id": 1, "system_hint": "HWC", "system_source": "nearby tag", "length_ft": 250.0},
                                 {"id": 2, "system_hint": "HWC", "system_source": "sheet legend", "length_ft": 30.0}]}
        got["picks"] = args["picks"]
        return {"runs": []}
    real, measure_mod._call = measure_mod._call, fake_call
    try:
        measure_mod.m_systems(R(), {})
    finally:
        measure_mod._call = real
    # the pick names the network only: its runs are named by the reader run by run (a network joining two
    # systems' pipes at a crossing carries both), the network's own system the fallback
    assert got["picks"] == [{"id": 2}], got


def test_m_systems_measures_unassigned_networks_when_no_legend_matches():
    """Never drop a sheet's pipe networks to 0 just because no legend entry matched their linetype."""
    from procedures import measure as measure_mod

    class R:
        sheets = ["fp1"]
        errors = []
        unassigned_networks = []

        class spec:
            name = "fire_sprinkler"
            label = "fire sprinkler heads and pipe"
            params = {}

        def stopped(self):
            return False

        def scope_codes(self):
            return []

    got = {}

    def fake_call(run_, name, args):
        if name == "list_systems":
            return {"networks": [{"id": 3, "length_ft": 268.9}, {"id": 25, "length_ft": 304.6}]}
        got["picks"] = args["picks"]
        return {"runs": [{"network": 3, "length_ft": 268.9, "candidate_id": "c3"},
                         {"network": 25, "length_ft": 304.6, "candidate_id": "c25"}]}

    real, measure_mod._call = measure_mod._call, fake_call
    try:
        r = R()
        items = measure_mod.m_systems(r, {})
    finally:
        measure_mod._call = real
    assert len(items) == 2 and round(sum(it["qty"]["lf"] for it in items), 1) == 573.5, items
    assert len(r.unassigned_networks) == 2, r.unassigned_networks
    assert [p["id"] for p in got["picks"]] == [3, 25], got


# ── existing-to-remain walls (owner option A 2026-12-04: the A1.0 restroom walls labelled existing got nothing) ─────────

def _existing_read(monkeypatch, label):
    from procedures import measure as M
    monkeypatch.setattr(M, "company_model", lambda run: ("walls", {"available": True, "model": "wall-detector",
                                                                   "title": "Wall detector", "price_usd": "1.0000"}))

    def read(run, kind):
        run.read_by_model = kind
        items = [item("linear", run.sheets[0], id="w1", code=label, qty={"lf": 42.0}, via="Wall detector", model_kind="interior"),
                 item("linear", run.sheets[0], id="w2:b0", code=None, qty={"lf": 8.0}, via="Wall detector",
                      model_kind="interior", verts=[[.3, .3], [.3, .4]]),
                 item("linear", run.sheets[0], id="w2:b1", code=None, qty={"lf": 7.0}, via="Wall detector",
                      model_kind="interior", verts=[[.3, .4], [.4, .4]]),
                 item("linear", run.sheets[0], id="w3", code=None, qty={"lf": 5.0}, via="Wall detector",
                      model_kind="existing_poche", existing=True, verts=[[.6, .6], [.6, .7]])]
        for i in items[1:3]:
            i["existing"] = True
        run.measure_notes.append(M.existing_note(items))
        return items
    monkeypatch.setattr(M, "m_plan_model", read)
    monkeypatch.setitem(M.ADAPTERS, "tool_sheet", lambda run, args: [])


def test_existing_walls_are_drawn_under_existing_to_remain_not_priced(monkeypatch):
    rec, sheet, code, label, _ = _fixture("framing")
    _existing_read(monkeypatch, label)
    p = FakePlatform()
    out = run("framing", rec, p, None, models_ok=True)
    adds = [b for n, b in p.calls if n == "add_condition" and b["tag"] == "Existing to remain"]
    assert adds and all(b.get("not_priced") is True and b.get("trade") == "framing" and b.get("measure_kind") == "linear"
                        and not b.get("product") for b in adds), adds
    cid = "cnd-" + canonical("Existing to remain")
    mine = [s for s in p.ann["shapes"] if s["condition_id"] == cid]
    assert len(mine) == 3 and all(s["measure_role"] == "linear" and s["label"].startswith("existing to remain") for s in mine)
    # the new wall still books under its type; the existing ones are never a question or a quantity row
    assert any(s["condition_id"] != cid for s in p.ann["shapes"])
    assert not any(d["item"] in ("w2:b0", "w2:b1", "w3") for d in out["decisions"]), out["decisions"]
    assert all("Existing" not in str(q.get("code")) for q in out["quantities"]), out["quantities"]
    assert "2 existing-to-remain walls shown under 'Existing to remain', not priced" in out["text"], out["text"]


def test_other_trades_still_leave_existing_area_finds_out(monkeypatch):
    from procedures import measure as M
    import existing_zone
    monkeypatch.setattr(existing_zone, "flags", lambda pid, sheet, pts: [True, False])

    class R:
        project_id, measure_notes = "p1", []
        record = type("Rec", (), {"sheet_label": staticmethod(lambda s: "A1.0")})()
    its = [{"id": "a", "sheet_id": "s#1", "verts": [[.1, .1], [.2, .1]]}, {"id": "b", "sheet_id": "s#1", "verts": [[.5, .5], [.6, .5]]}]
    kept = M._drop_existing(R(), [dict(i) for i in its], "window detector")
    assert [i["id"] for i in kept] == ["b"] and "left out" in R.measure_notes[-1]
    R.measure_notes = []
    walls = M._drop_existing(R(), [dict(i) for i in its], "wall detector", keep_existing=True)
    assert [(i["id"], bool(i.get("existing"))) for i in walls] == [("a", True), ("b", False)]
    assert R.measure_notes == ["1 existing-to-remain wall shown under 'Existing to remain', not priced"]


def test_a_second_run_reuses_existing_to_remain_and_keeps_its_condition(monkeypatch):
    from procedures import engine
    rec, sheet, code, label, _ = _fixture("framing")
    _existing_read(monkeypatch, label)
    p = FakePlatform()
    run("framing", rec, p, None, models_ok=True)
    first = len(p.ann["shapes"])
    # the server's repeat check answers a second proposal of the same runs as duplicates of the first
    real = p.tool

    def tool(name, args):
        if name == "propose_takeoff":
            p.calls.append((name, args))
            ids = [s["id"] for s in p.ann["shapes"]][:len(args["shapes"])]
            return {"proposed": 0, "input_shape_ids": ids, "duplicates": [{"index": i} for i in range(len(ids))]}
        return real(name, args)
    p.tool = tool
    out = run("framing", rec, p, None, models_ok=True)
    assert len(p.ann["shapes"]) == first and out["proposed_count"] == 0
    tags = [c["finish_tag"] for c in p.ann["conditions"]]
    assert tags.count("Existing to remain") == 1, tags
    # the end-of-run cleanup only drops a created condition with no shape: this one has shapes
    assert any(c["finish_tag"] == "Existing to remain" for c in p.ann["conditions"])
    assert engine.measure_mod.EXISTING_TAG == "Existing to remain"


# ── walls punch list 2026-12-04: approve path, reused reads, one wall under two conditions, repeats, height ───────────

def test_a_rerun_on_a_sheet_the_model_already_read_reuses_it_and_costs_nothing(monkeypatch):
    import plan_models
    from procedures import measure as M
    rec, sheet, code, label, _ = _fixture("framing")
    calls = []
    _wall_model(monkeypatch, label, calls)
    monkeypatch.setattr(plan_models, "reusable_read", lambda pid, k, kind, fpp=None: {"walls": []})
    out = run("framing", rec, FakePlatform(), None)           # no models_ok: the stored read needs no approval
    assert out["status"] != "needs_model_ok" and calls == ["walls"], out["text"]
    # the cap the launcher's confirm carries: a price above what the person OK'd asks again
    monkeypatch.setattr(plan_models, "reusable_read", lambda pid, k, kind, fpp=None: None)
    calls.clear()
    out = run("framing", rec, FakePlatform(), None, models_ok=True, approved_usd=0.5)
    assert out["status"] == "needs_model_ok" and calls == []
    out = run("framing", rec, FakePlatform(), None, models_ok=True, approved_usd=1.0)
    assert out["status"] != "needs_model_ok" and calls == ["walls"]
    assert M.NeedsModelOk                                        # (the quote path itself is covered above)


def test_the_needs_model_ok_receipt_offers_a_priced_approve_button(monkeypatch):
    from procedures import receipt as R
    rec, sheet, code, label, _ = _fixture("framing")
    _wall_model(monkeypatch, label, [])
    out = run("framing", rec, FakePlatform(), None)
    act = next(a for a in out["next_actions"] if a["action"] == "approve_model")
    assert act["estimate_usd"] == 1.0 and act["button"] == "Run it: $1.00"
    assert any(a["action"] == "approve_model" for a in R.view(out)["next_actions"])


def test_m_plan_model_says_it_reused_the_earlier_read(monkeypatch):
    import plan_models
    import store
    from procedures import measure as M
    from project_record import model_suites
    rec, sheet, code, label, _ = _fixture("framing")
    monkeypatch.setattr(plan_models, "run", lambda pid, k, kind, again=False: {"status": "ok", "found": 0, "reused": True})
    monkeypatch.setattr(plan_models, "spec", lambda kind: {"noun": "wall detector", "slug": "wall-detector"})
    monkeypatch.setattr(model_suites, "build", lambda d, kind: {"walls": []})

    class R:
        project_id, measure_notes, errors, tool_results, sheets, asked, options = "p1", [], [], [], [sheet], [], {}
        record = type("Rec", (), {"sheet_label": staticmethod(lambda s: "A1.0")})()
        stopped = staticmethod(lambda: False)
    M.m_plan_model(R(), "walls")
    assert R.measure_notes[0] == "Reused your earlier read of A1.0 by your company's wall detector, nothing charged"
    assert R.tool_results[0].get("reused") is True


def test_read_again_skips_the_stored_read_and_says_what_it_charged(monkeypatch):
    """Owner 2026-12-04: one fresh $1 read of A1.0 approved; the stored read would otherwise answer for free."""
    import plan_models
    from procedures import measure as M
    from project_record import model_suites
    rec, sheet, code, label, _ = _fixture("framing")
    calls = []
    _wall_model(monkeypatch, label, calls)
    monkeypatch.setattr(plan_models, "reusable_read", lambda pid, k, kind, fpp=None: {"walls": []})
    # read_again without models_ok: the stored read no longer answers, so the price is asked
    out = run("framing", rec, FakePlatform(), None, read_again=True)
    assert out["status"] == "needs_model_ok" and calls == []
    out = run("framing", rec, FakePlatform(), None, read_again=True, models_ok=True, approved_usd=1.0)
    assert out["status"] != "needs_model_ok" and calls == ["walls"]
    # m_plan_model passes again=True to the model call and the note names the charge
    seen = []
    monkeypatch.undo()
    monkeypatch.setattr(plan_models, "run", lambda pid, k, kind, again=False: seen.append(again) or {"status": "ok", "found": 0})
    monkeypatch.setattr(plan_models, "spec", lambda kind: {"noun": "wall detector", "slug": "wall-detector"})
    monkeypatch.setattr(model_suites, "build", lambda d, kind: {"walls": []})

    class R:
        project_id, measure_notes, errors, tool_results, sheets, asked = "p1", [], [], [], [sheet], []
        options = {"read_again": True, "models_ok": True, "approved_usd": 1.0}
        record = type("Rec", (), {"sheet_label": staticmethod(lambda s: "A1.0")})()
        stopped = staticmethod(lambda: False)
    M.m_plan_model(R(), "walls")
    assert seen == [True]
    assert "Read fresh as you asked: charged $1.00, the price you approved" in R.measure_notes


def test_reusable_read_only_while_the_pdf_and_scale_are_unchanged(tmp_path, monkeypatch):
    import json as _json
    import os
    import plan_models
    import store
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    src = tmp_path / "p1" / "source" / "set.pdf"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"%PDF-1.4 one")
    read = {"sheet": "set.pdf#7", "at": 0, "fpp": 0.0555, "centreline_v": plan_models.CENTRELINE_VERSION,
            "source_sig": plan_models.source_sig(src), "walls": []}
    cp = plan_models.cache_path(tmp_path / "p1", "walls")
    cp.parent.mkdir(parents=True)
    cp.write_text(_json.dumps({"version": plan_models.cache_version("walls"), "sheets": {"set.pdf#7": read}}))
    assert plan_models.reusable_read("p1", "set.pdf#7", "walls", 0.0555) is not None
    assert plan_models.reusable_read("p1", "set.pdf#7", "walls", 0.1) is None          # another scale: read again
    src.write_bytes(b"%PDF-1.4 two, revised")                                           # a new PDF: read again
    assert plan_models.reusable_read("p1", "set.pdf#7", "walls") is None
    # a read stored before source_sig: reused while the file is older than the read
    read.pop("source_sig")
    read["at"] = os.path.getmtime(src) + 10
    cp.write_text(_json.dumps({"version": plan_models.cache_version("walls"), "sheets": {"set.pdf#7": read}}))
    assert plan_models.reusable_read("p1", "set.pdf#7", "walls") is not None


def test_existing_condition_wins_over_a_priced_copy_of_the_same_wall(monkeypatch):
    rec, sheet, code, label, _ = _fixture("framing")
    _existing_read(monkeypatch, label)
    ann = {"conditions": [{"id": "cnd-ext", "finish_tag": "EXTERIOR WALL - NO TYPE", "params": {"height_ft": 12}}],
           "shapes": [
               # a pencil priced run along the existing west wall (slightly offset, a little shorter): withdrawn
               {"id": "pend", "sheet_id": sheet, "condition_id": "cnd-ext", "measure_role": "linear",
                "verts_norm": [[.3015, .302], [.3015, .395]], "origin": {"reviewed": False}, "wall_band": {"kind": "exterior"}},
               # an accepted priced run along the existing south wall: kept, named as a likely double count
               {"id": "kept", "sheet_id": sheet, "condition_id": "cnd-ext", "measure_role": "linear",
                "verts_norm": [[.3, .401], [.4, .401]], "origin": {"reviewed": True}, "wall_band": {"kind": "exterior"}},
               # a base line along the same wall (another trade's line, no wall band): not the wall twice
               {"id": "base", "sheet_id": sheet, "condition_id": "cnd-base", "measure_role": "linear",
                "verts_norm": [[.3, .401], [.4, .401]], "origin": {"reviewed": True}},
               # a priced run elsewhere: untouched
               {"id": "away", "sheet_id": sheet, "condition_id": "cnd-ext", "measure_role": "linear",
                "verts_norm": [[.8, .1], [.9, .1]], "origin": {"reviewed": False}}]}
    p = FakePlatform(ann)
    out = run("framing", rec, p, None, models_ok=True, ceiling_height=lambda pid: None)
    wd = [a for n, a in p.calls if n == "withdraw_proposal"]
    assert wd and wd[0]["shape_ids"] == ["pend"], wd
    named = [u["shape_id"] for u in out["unresolved"] if u.get("kind") == "likely_double_count"]
    assert named == ["kept"], named
    assert "likely a double count" in out["text"] and "existing condition wins" in out["text"], out["text"]
    # the existing condition takes the height of the walls it sits with
    h = [a for n, a in p.calls if n == "set_condition_height"]
    assert h and h[0]["height_ft"] == 12 and h[0]["condition_id"] == "cnd-" + canonical("Existing to remain"), h


def test_existing_condition_height_falls_back_to_the_printed_ceiling_height(monkeypatch):
    rec, sheet, code, label, _ = _fixture("framing")
    _existing_read(monkeypatch, label)
    p = FakePlatform()
    run("framing", rec, p, None, models_ok=True, ceiling_height=lambda pid: (10.0, "A3.0"))
    h = [a for n, a in p.calls if n == "set_condition_height"]
    assert h and h[0]["height_ft"] == 10.0 and "A3.0" in h[0]["source"], h
    p2 = FakePlatform()
    run("framing", rec, p2, None, models_ok=True, ceiling_height=lambda pid: None)
    assert not [a for n, a in p2.calls if n == "set_condition_height"]      # nothing read: no guessed height


def test_a_rerun_counts_its_no_type_and_existing_repeats_as_already_on_the_canvas(monkeypatch):
    rec, sheet, code, label, _ = _fixture("framing")
    _existing_read(monkeypatch, label)
    p = FakePlatform()
    run("framing", rec, p, None, models_ok=True, ceiling_height=lambda pid: None)
    real = p.tool

    def tool(name, args):
        if name == "propose_takeoff":
            ids = [f"old-{i}" for i in range(len(args["shapes"]))]
            return {"proposed": 0, "input_shape_ids": ids, "duplicates": [{"index": i} for i in range(len(ids))]}
        return real(name, args)
    p.tool = tool
    out = run("framing", rec, p, None, models_ok=True, ceiling_height=lambda pid: None)
    assert out["proposed_count"] == 0 and out["already_on_canvas"] >= 3, out["already_on_canvas"]
    assert f"{out['already_on_canvas']} already on the canvas" in out["text"], out["text"]


def test_the_debug_print_is_gone_from_do_propose():
    import inspect
    from procedures import engine
    assert "DBGPROP" not in inspect.getsource(engine)


# ── walls set aside as "probably not a wall" (wall_checks, owner 2026-12-04: false walls out, no real wall lost) ─────────

def test_a_fur_down_run_is_booked_under_its_own_priced_framing_condition_with_its_bottom_elevation(monkeypatch):
    from procedures import measure as M
    rec, sheet, code, label, _ = _fixture("framing")
    monkeypatch.setattr(M, "company_model", lambda run: ("walls", {"available": True, "model": "wall-detector",
                                                                   "title": "Wall detector", "price_usd": "1.0000"}))
    import wall_checks

    def flag(pid, items):
        for i in items:
            if i["id"] == "soffit":
                wall_checks._book_furdown(i, {"reason": "keynote 5: FRAMED FUR DOWN, FINISHES AT 6'-8\" A.F.F.",
                                              "bottom_ft": 6.6667, "source": "keynote 5 \"FRAMED FUR DOWN\"", "kind": "keynote"})
        return 1

    monkeypatch.setattr(wall_checks, "flag_items", flag)

    def read(run, kind):
        run.read_by_model = kind
        items = [item("linear", run.sheets[0], id="room", code=label, qty={"lf": 42.0}, via="Wall detector", model_kind="interior"),
                 item("linear", run.sheets[0], id="soffit", code=None, qty={"lf": 18.0}, via="Wall detector",
                      model_kind="interior", verts=[[.3, .3], [.3, .4]])]
        M._check_walls(run, items)
        return items
    monkeypatch.setattr(M, "m_plan_model", read)
    monkeypatch.setitem(M.ADAPTERS, "tool_sheet", lambda run, args: [])
    p = FakePlatform()
    out = run("framing", rec, p, None, models_ok=True, ceiling_height=lambda pid: (10.0, "A3.0"))
    adds = [b for n, b in p.calls if n == "add_condition" and b["tag"] == M.FURDOWN_TAG]
    assert adds and all(not b.get("not_priced") and b.get("trade") == "framing" and b.get("measure_kind") == "linear"
                        for b in adds), adds
    assert not [b for n, b in p.calls if n == "add_condition" and b["tag"] == M.CHECK_TAG]
    cid = "cnd-" + canonical(M.FURDOWN_TAG)
    mine = [s for s in p.ann["shapes"] if s["condition_id"] == cid]
    assert len(mine) == 1 and mine[0]["label"].startswith("fur-down: keynote 5"), mine
    assert not any(d["item"] == "soffit" for d in out["decisions"]), out["decisions"]
    h = [a for n, a in p.calls if n == "set_condition_height" and a.get("condition_id") == cid]
    assert any(a.get("param") == "bottom_ft" and abs(a["height_ft"] - 6.6667) < 1e-3 and "keynote 5" in a["source"] for a in h), h
    assert any(a.get("param", "height_ft") == "height_ft" and a["height_ft"] == 10.0 for a in h), h
    notes = next(s for s in out["steps"] if s["step"] == 4)["facts"]["notes"]
    assert any("booked under 'Fur-down / soffit framing'" in n for n in notes), notes
    # the run card's reply text says it too, like the check line (walkthrough 12-04: reached the notes only)
    assert "1 run(s), 18.0 LF, booked under 'Fur-down / soffit framing'" in out["text"], out["text"]
    assert "..'" not in out["text"] and "bottom at 6.67 ft AFF" in out["text"], out["text"]


def test_bottom_ft_is_a_documented_condition_parameter():
    from condition_height import ConditionHeightBody, condition_height_entry
    c = {"id": "c1", "finish_tag": "Fur-down / soffit framing"}
    condition_height_entry(c, ConditionHeightBody(condition_id="c1", height_ft=6.6667, param="bottom_ft",
                                                  source="A1.0 keynote 5"))
    assert c["params"]["bottom_ft"] == 6.6667 and c["parameter_metadata"]["bottom_ft"]["origin"] == "source"
    assert "height_ft" not in c


def test_a_run_set_aside_is_drawn_under_check_not_priced_and_named_in_the_receipt(monkeypatch):
    from procedures import measure as M
    rec, sheet, code, label, _ = _fixture("framing")
    monkeypatch.setattr(M, "company_model", lambda run: ("walls", {"available": True, "model": "wall-detector",
                                                                   "title": "Wall detector", "price_usd": "1.0000"}))
    import wall_checks

    def flag(pid, items):
        for i in items:
            if i["id"] == "panel":
                i["not_a_wall"] = "on the Cooler box, a single line with no wall fill: probably not a wall the GC builds"
        return 1

    monkeypatch.setattr(wall_checks, "flag_items", flag)

    def read(run, kind):
        run.read_by_model = kind
        items = [item("linear", run.sheets[0], id="room", code=label, qty={"lf": 42.0}, via="Wall detector", model_kind="interior"),
                 item("linear", run.sheets[0], id="panel", code=None, qty={"lf": 9.0}, via="Wall detector",
                      model_kind="interior", verts=[[.3, .3], [.3, .4]])]
        M._check_walls(run, items)
        return items
    monkeypatch.setattr(M, "m_plan_model", read)
    monkeypatch.setitem(M.ADAPTERS, "tool_sheet", lambda run, args: [])
    p = FakePlatform()
    out = run("framing", rec, p, None, models_ok=True)
    adds = [b for n, b in p.calls if n == "add_condition" and b["tag"] == M.CHECK_TAG]
    assert adds and all(b.get("not_priced") is True and b.get("measure_kind") == "linear" for b in adds), adds
    cid = "cnd-" + canonical(M.CHECK_TAG)
    mine = [s for s in p.ann["shapes"] if s["condition_id"] == cid]
    assert len(mine) == 1 and mine[0]["label"].startswith("check: on the Cooler box")
    # the real wall beside it still books under its type; the panel is never a question or a quantity row
    assert any(s["condition_id"] != cid for s in p.ann["shapes"])
    assert not any(d["item"] == "panel" for d in out["decisions"]), out["decisions"]
    assert all(M.CHECK_TAG not in str(q.get("code")) for q in out["quantities"]), out["quantities"]
    assert "1 wall run(s), 9.0 LF, set aside under 'Check: probably not a wall'" in out["text"], out["text"]


def test_a_run_the_legend_hatch_types_is_booked_under_that_type_not_a_question(monkeypatch):
    from procedures import measure as M
    rec, sheet, code, label, _ = _fixture("framing")
    monkeypatch.setattr(M, "company_model", lambda run: ("walls", {"available": True, "model": "wall-detector",
                                                                   "title": "Wall detector", "price_usd": "1.0000"}))
    import wall_checks
    monkeypatch.setattr(wall_checks, "flag_items", lambda pid, items: 0)
    text = 'NEW 3-5/8" METAL STUD @ 16" O.C. WALL WITH 5/8" GYP. BD. EA. SIDE'

    def typed(pid, items):
        for i in items:
            if i["id"] == "hood":
                i["legend_type"] = {"label": wall_checks.short_type_label(text), "text": text, "sheet_id": i["sheet_id"],
                                    "reason": f"drawn in the WALL TYPES legend's hatch for \"{text}\""}
        return 1
    monkeypatch.setattr(wall_checks, "legend_hatch_types", typed)

    def read(run, kind):
        run.read_by_model = kind
        items = [item("linear", run.sheets[0], id="hood", code=None, qty={"lf": 15.8}, via="Wall detector",
                      model_kind="interior", verts=[[.3, .3], [.4, .3]])]
        M._type_walls(run, items)
        return items
    monkeypatch.setattr(M, "m_plan_model", read)
    monkeypatch.setitem(M.ADAPTERS, "tool_sheet", lambda run, args: [])
    p = FakePlatform()
    out = run("framing", rec, p, None, models_ok=True)
    adds = [b for n, b in p.calls if n == "add_condition" and b["tag"] == wall_checks.short_type_label(text)]
    assert adds and all(b.get("trade") == "framing" and b.get("measure_kind") == "linear" and not b.get("not_priced") for b in adds), adds
    assert not any(d["item"] == "hood" for d in out["decisions"]), out["decisions"]
    notes = next(s for s in out["steps"] if s["step"] == 4)["facts"]["notes"]
    assert any("typed by the hatch" in n for n in notes), notes
