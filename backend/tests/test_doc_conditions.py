"""Conditions from the documents, not template assemblies.

Pins the three carried decisions:
  Q1 a need no document answers -> a cited placeholder + a Decision, the estimator's
     playbook offered (as pencil), never a silent fill and never silently blank;
  Q2 basis of design carried, acceptable alternates LISTED (cited, unpriced);
  Q3 assemblies/*.yaml give the LABOR line only — no material row, ever.
Plus: two documents that disagree -> a Decision citing both; an existing condition is
rebuilt only as pencil; rows the estimator owns are never proposed for change.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import library
import main
import store
from modules.estimator_guide import doc_conditions as D
from modules.estimator_guide import pipeline
from modules.estimator_guide import questions as Q
from modules.estimator_guide.doc_locate import _schedule_region, _text_region
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import (BuildupComponent, FinishScheduleRow, ProductRef, SpecLine,
                                           WorksheetModel)


def _model(**kw) -> WorksheetModel:
    m = WorksheetModel(project_id="p1")
    for k, v in kw.items():
        setattr(m, k, v)
    return m


def _fs(tag, type_, mfr="", product="", color="", size="", remarks="", sheet="A601"):
    return FinishScheduleRow(id=f"FS-{tag}", tag=tag, type=type_, manufacturer=mfr, product=product, color=color,
                             size=size, remarks=remarks, source_sheet=sheet, source_page=3, source_file="plans.pdf")


def _rows(b, src=None):
    return [r for r in b["rows"] if src is None or r.get("src") == src]


# ── the primary row and the Q3 invariant ─────────────────────────────────────

def test_schedule_row_is_the_primary_row_and_is_cited():
    m = _model(finish_schedule=[_fs("CPT-1", "carpet", "Mohawk", "Wild Dyer GT353", "979 Days", '24" x 24"',
                                    "INSTALL - MULTI DIRECTION")])
    b = D.build(m, "CPT-1", "carpet_tile")
    prim = next(r for r in b["rows"] if r["role"] == "finish")
    assert prim["item"] == "Mohawk - Wild Dyer GT353"
    assert "979 Days" in prim["spec"] and "MULTI DIRECTION" in prim["spec"]
    assert prim["src"] == "document" and prim["source"]["kind"] == "schedule"
    assert prim["source"]["ref"] == "A601 · CPT-1" and prim["source"]["file"] == "plans.pdf"


@pytest.mark.parametrize("ft", sorted(k for k in takeoff_engine.load_recipes() if not k.startswith("_")))
def test_no_assembly_material_row_ever_reaches_a_condition(ft):
    """Q3: for EVERY flooring type, with and without its variants, nothing a recipe
    lists as material appears on a documents-built condition. Labor does."""
    recipe = takeoff_engine.load_recipes()[ft]
    variants = [""] + list((recipe.get("variants") or {}).keys())
    for lc in variants:
        r = {**recipe, **((recipe.get("variants") or {}).get(lc) or {})}
        material = {c["item"] for c in r.get("components", []) if c.get("role") != "labor"}
        labor = [dict(item=c["item"], unit=c.get("unit", ""), basis=c.get("basis", "area_sf"))
                 for c in r.get("components", []) if c.get("role") == "labor"]
        b = D.build(_model(), "X-1", ft, labor_class=lc, labor_rows=labor, substrate="gypcrete")
        got = {x["item"] for x in b["rows"] if x.get("src") != "labor"}
        assert not (got & material), (ft, lc, got & material)
        # labor is the rate-table reference — all of it, except a waterproofing labor line
        # with no membrane under it (the recipe pairs them; no document named a membrane)
        want = [l["item"] for l in labor if "waterproof" not in l["item"].lower()]
        assert [x["item"] for x in _rows(b, "labor")] == want


# ── Q1: needs no document answers ────────────────────────────────────────────

def test_missing_adhesive_is_a_placeholder_and_a_cited_decision():
    m = _model(finish_schedule=[_fs("LVT-1", "resilient", "Patcraft", "Rematerial", "Willow")])
    b = D.build(m, "LVT-1", "lvt")
    ph = [r for r in b["rows"] if r.get("needs_product")]
    assert len(ph) == 1 and ph[0]["need"] == "adhesive" and ph[0]["src"] == "decision"
    assert ph[0]["basis"] == "manual" and "manual_qty" not in ph[0]      # priced TBD, flagged needs qty
    assert ph[0]["item"].startswith("Adhesive — not named")
    (d,) = b["decisions"]
    fields, _ = Q.validate_raise({k: v for k, v in d.items() if k not in ("kind", "need")})
    assert fields["carried"] == "A" and len(fields["options"]) >= 3
    assert fields["citations"][0]["ref"] == "A601 · LVT-1"               # the schedule row it serves
    assert "Not needed" in " ".join(o["label"] for o in fields["options"])


def test_unread_documents_say_so_instead_of_claiming_a_search():
    unread = D.build(_model(), "LVT-1", "lvt")["decisions"][0]
    assert unread["citations"] == [{"ref": "LVT-1 — no product named in what this condition carries; check the spec section"}]
    read = D.build(_model(finish_schedule=[_fs("CPT-9", "carpet")]), "LVT-1", "lvt")["decisions"][0]
    assert "condition evidence incomplete; source review required" in read["citations"][0]["ref"]
    assert "searched finish schedule" not in read["citations"][0]["ref"]


def test_click_lvt_needs_no_adhesive():
    m = _model(finish_schedule=[_fs("LVT-2", "resilient", "Shaw", "Click Plank", remarks="floating click install")])
    assert not D.build(m, "LVT-2", "lvt")["missing"]


def test_tile_needs_mortar_and_grout_and_the_substrate_adds_nothing_by_itself():
    # A primer over gypcrete is a company's standing rule, not a need every tenant has:
    # it arrives as a triggered play (rule_needs), never from the substrate alone.
    b = D.build(_model(finish_schedule=[_fs("PT-1", "tile", "Atlas", "Element", size='12" x 24"')]),
                "PT-1", "porcelain", substrate="gypcrete")
    assert b["missing"] == ["mortar", "grout"]
    assert {d["need"] for d in b["decisions"]} == {"mortar", "grout"}


def test_the_estimators_play_rides_the_placeholder_as_pencil():
    plays = [{"id": "play-1", "name": "Sam's LVT", "flooring_type": "lvt", "created_at": "2026-09-01",
              "buildup": [{"item": "Mapei Ultrabond ECO 399", "role": "adhesive", "unit": "pail", "coverage": 1000,
                           "waste_pct": 0.05}]}]
    b = D.build(_model(finish_schedule=[_fs("LVT-1", "resilient", "Patcraft", "Rematerial")]), "LVT-1", "lvt",
                plays=plays)
    ph = next(r for r in b["rows"] if r.get("need") == "adhesive")
    assert ph["item"].startswith("Adhesive — not named")                  # ink: the placeholder
    o = ph["origin"]
    assert o["reviewed"] is False and o["op"] == "patch" and o["method"] == "documents_v1"
    assert o["patch"]["item"] == "Mapei Ultrabond ECO 399" and o["patch"]["coverage"] == 1000
    assert o["patch"]["source"]["kind"] == "playbook" and o["patch"]["needs_product"] is False
    assert b["decisions"][0]["options"][0]["label"].startswith('Use your play "Sam\'s LVT"')


def test_a_spec_that_requires_but_does_not_name_is_still_a_need():
    m = _model(finish_schedule=[_fs("CPT-1", "carpet", "Mohawk", "BP66A")],
               products=[ProductRef(id="P1", role="adhesive", name="Carpet Direct-Glue Adhesive (waterproof)",
                                    manufacturer="recommended by carpet manufacturer", source_sheet="09680")])
    b = D.build(m, "CPT-1", "carpet")
    assert b["missing"] == ["adhesive"]                    # the spec answered the INSTALL method: glue-down
    d = b["decisions"][0]
    assert "09680 requires it" in d["context"]
    assert any(c["ref"].startswith("09680") for c in d["options"][0]["citations"])


# ── documents that name the product ──────────────────────────────────────────

def test_a_named_spec_product_becomes_a_cited_row_and_answers_the_need():
    m = _model(finish_schedule=[_fs("TF-1", "tile", "Daltile", "Keystones", size='2" x 2"',
                                    remarks="Grout: Mapei Frost #77")],
               spec_lines=[SpecLine(id="SL1", section="09 30 00", page=12, source_path="spec.pdf",
                                    requirement_type="material",
                                    text="Setting materials: Basis of Design: Laticrete 254 Platinum. "
                                         "Acceptable manufacturers: Mapei, Custom Building Products.")])
    b = D.build(m, "TF-1", "ceramic")
    mortar = next(r for r in b["rows"] if r.get("src") == "document" and r["role"] == "sundry")
    assert mortar["item"] == "Laticrete 254 Platinum"
    assert mortar["source"]["kind"] == "spec" and mortar["source"]["section"] == "09 30 00"
    assert b["missing"] == ["grout"]
    grout = next(r for r in b["rows"] if r.get("need") == "grout")
    assert grout["spec"] == "grout color: Mapei Frost #77 (schedule)"
    alt = next(a for a in b["alternates"] if a["fn"] == "mortar")
    assert alt["alternates"] == ["Mapei", "Custom Building Products"]   # Q2: listed, not rows
    assert not any("Custom Building" in r["item"] for r in b["rows"])


def test_legend_vs_spec_disagreement_is_a_decision_citing_both():
    m = _model(finish_schedule=[_fs("CT-1", "tile", "TileBar", "Era")],
               products=[ProductRef(id="P1", role="adhesive", finish_tag="CT-1", name="Grout: Bostik Dimension",
                                    manufacturer="Bostik", source_sheet="A001 Tile legend")],
               spec_lines=[SpecLine(id="SL1", section="09 30 00 §2.4", requirement_type="material",
                                    text="Grout: Mapei Ultracolor Plus FA.")])
    b = D.build(m, "CT-1", "ceramic")
    grout = next(r for r in b["rows"] if r.get("src") == "document" and "grout" in r["item"].lower())
    assert "Bostik" in grout["item"]                          # the tag-specific legend is carried
    conflict = [d for d in b["decisions"] if d["kind"] == "conflict"]
    assert len(conflict) == 1 and len(conflict[0]["citations"]) == 2
    assert {c["ref"] for c in conflict[0]["citations"]} == {"A001 Tile legend", "09 30 00 §2.4"}


def test_schedule_vs_spec_basis_of_design_conflict_unless_the_spec_accepts_it():
    spec = ProductRef(id="P9", role="", name="Carpet tile",
                      manufacturer="Shaw Contract Group (Basis-of-Design) / Bolyu / Mohawk Group", source_sheet="Section 09680")
    ok = D.build(_model(finish_schedule=[_fs("CPT-1", "carpet", "Mohawk", "BP66A")], products=[spec]), "CPT-1", "carpet_tile")
    assert not [d for d in ok["decisions"] if d["kind"] == "conflict"]
    assert ok["alternates"][0]["basis"] == "Shaw Contract Group"
    bad = D.build(_model(finish_schedule=[_fs("CPT-2", "carpet", "Patcraft", "Metallic")], products=[spec]),
                  "CPT-2", "carpet_tile")
    (c,) = [d for d in bad["decisions"] if d["kind"] == "conflict"]
    assert c["options"][0]["label"].startswith("Carry Patcraft")       # the schedule is carried until he decides


# ── pieces ───────────────────────────────────────────────────────────────────

def test_parse_alternates_forms():
    assert D.parse_alternates("Tile mortar (Basis of Design: Laticrete Tri-Lite).")["basis"] == "Laticrete Tri-Lite"
    a = D.parse_alternates("Acceptable manufacturers: Shaw, Azrock, Armstrong, Tarkett or GAF.")
    assert a["alternates"] == ["Shaw", "Azrock", "Armstrong", "Tarkett", "GAF"]
    oe = D.parse_alternates("Roppe #50 Joiner or equal")
    assert oe["or_equal"] is True and oe["basis"] == "Roppe #50 Joiner"
    assert D.parse_alternates("Carpet Primer", "Shaw 9050 or equivalent")["basis"] == "Shaw 9050"
    assert D.parse_alternates("Install per manufacturer.") is None


def test_tile_spec_reads_size_pattern_joint_and_refuses_bad_fractions():
    ts = D.tile_spec(_fs("T", "tile", size='12" X 24" X 9mm', remarks="Pattern: OFFSET 30%; 1/16\" grout joint"))
    assert ts["nominal"]["value"] == {"w_in": 12.0, "h_in": 24.0}
    assert ts["pattern"]["value"] == "brick_33" and ts["joint_in"]["value"] == 0.0625
    bad = D.tile_spec(_fs("T", "tile", size='7 9/8" x 24"'))
    assert bad["nominal"]["value"] is None and bad["nominal"]["status"] == "review"
    assumed = D.tile_spec(_fs("T", "tile", size="3x12"))
    assert assumed["joint_in"]["status"] == "assumed"


def test_tile_spec_asks_about_a_bare_600x600_and_skips_a_leading_thickness():
    """600x600 with no unit was a 600 in tile (50 ft); 3/8 x 12 x 24 read a 0.375 in x 12 in tile. A unit-less side over
    8 ft is refused (review: inches or mm?), a stated unit is honoured, a leading thickness is dropped."""
    for size in ("600x600", "300 x 600", "24x120"):
        ts = D.tile_spec(_fs("T", "tile", size=size))
        assert ts["nominal"]["value"] is None and ts["nominal"]["status"] == "review", size
        assert "no unit" in ts["nominal"]["note"]
    mm = D.tile_spec(_fs("T", "tile", size="600x600mm"))["nominal"]["value"]
    assert mm == {"w_in": 23.622, "h_in": 23.622}
    assert D.tile_spec(_fs("T", "tile", size="24x48"))["nominal"]["value"] == {"w_in": 24.0, "h_in": 48.0}
    assert D.tile_spec(_fs("T", "tile", size="3/8 x 12 x 24"))["nominal"]["value"] == {"w_in": 12.0, "h_in": 24.0}
    assert D.tile_spec(_fs("T", "tile", size="12x24x3/8"))["nominal"]["value"] == {"w_in": 12.0, "h_in": 24.0}


def test_placeholder_fields_survive_the_commit_boundary():
    b = D.build(_model(finish_schedule=[_fs("LVT-1", "resilient", "Patcraft", "Rematerial")]), "LVT-1", "lvt")
    comps = [BuildupComponent(**{k: v for k, v in r.items() if k != "origin"}) for r in b["rows"]]
    ph = next(c for c in comps if c.needs_product)
    assert ph.need == "adhesive" and ph.source["kind"] == "decision"
    assert next(c for c in comps if c.role == "finish").source["kind"] == "schedule"


def test_schedule_region_frames_the_row_and_paints_its_cells():
    lines = [{"text": "CPT1", "bbox": [0.44, 0.08, 0.45, 0.085]},
             {"text": "WILD DYER: CURIOUS", "bbox": [0.52, 0.08, 0.55, 0.085]},
             {"text": "GT353", "bbox": [0.57, 0.08, 0.58, 0.085]},
             {"text": "979 DAYS AND DAYS", "bbox": [0.59, 0.08, 0.62, 0.085]},
             {"text": "CPT2", "bbox": [0.44, 0.10, 0.45, 0.105]},
             {"text": "GT365", "bbox": [0.57, 0.10, 0.58, 0.105]}]
    r = _schedule_region(lines, ["CPT1", "WILD DYER: CURIOUS CLUSTER GT353", "979 DAYS AND DAYS", "MOHAWK"])
    assert r["bbox_norm"][1] < 0.08 < 0.085 < r["bbox_norm"][3] < 0.10      # this row, not the next
    assert len(r["highlights"]) == 3                                        # tag + product + color
    assert _text_region(lines, ["nothing like it"]) is None


# ── rebuild an existing condition: pencil only ───────────────────────────────

def _recipe_cond():
    return {"id": "c1", "finish_tag": "CPT-1", "flooring_type": "carpet_tile", "buildup": [
        {"key": "k-lab", "item": "Carpet Tile Labor", "role": "labor", "src": "recipe"},
        {"key": "k-fin", "item": "Carpet tile field material", "role": "finish", "src": "recipe"},
        {"key": "k-glue", "item": "Ultrabond ECO 399 (4-gal pail)", "role": "adhesive", "src": "recipe", "coverage": 1000},
        {"key": "k-prim", "item": "Primer L (5-gal pail)", "role": "primer", "src": "recipe"},
        {"key": "k-prep", "item": "Substrate prep / skim", "role": "prep", "src": "recipe"},
        {"key": "k-prot", "item": "Traxx ProTexx MD", "role": "sundry", "src": "recipe", "waste_pct": 0.05},
        {"key": "k-mine", "item": "Seam sealer he typed", "role": "sundry", "src": "manual"},
    ]}


def test_rebuild_plan_patches_templates_removes_the_lazy_rows_and_never_touches_his():
    m = _model(finish_schedule=[_fs("CPT-1", "carpet", "Mohawk", "Wild Dyer GT353", "979 Days")])
    built = D.build(m, "CPT-1", "carpet_tile")
    plan = D.rebuild_plan(_recipe_cond(), built)
    patched = {p["key"]: p["fields"] for p in plan["patch"]}
    assert patched["k-fin"]["item"] == "Mohawk - Wild Dyer GT353" and patched["k-fin"]["src"] == "document"
    # the template adhesive becomes the cited placeholder (a PATCH, so no double adhesive while it waits)
    assert patched["k-glue"]["needs_product"] is True and patched["k-glue"]["coverage"] is None
    assert set(plan["remove"]) == {"k-prim", "k-prep"}         # no gypcrete, prep is never base bid
    for untouchable in ("k-lab", "k-mine", "k-prot"):          # labor, his row, a row he set a waste on
        assert untouchable not in patched and untouchable not in plan["remove"]
    assert not plan["add"]


def test_apply_plan_writes_pencil_and_nothing_else():
    m = _model(finish_schedule=[_fs("CPT-1", "carpet", "Mohawk", "Wild Dyer GT353")])
    cond = _recipe_cond()
    out = D.apply_plan_as_pencil(cond, D.rebuild_plan(cond, D.build(m, "CPT-1", "carpet_tile")), now="t")
    before = {r["key"]: r for r in cond["buildup"]}
    for r in out["buildup"]:
        o = r.get("origin")
        if o:
            assert o["reviewed"] is False and o["method"] == "documents_v1"
        base = before.get(r["key"])
        if base:   # the LIVE fields are exactly what they were — the proposal sits in origin.patch
            assert {k: v for k, v in r.items() if k != "origin"} == base


# ── the API ──────────────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(library, "PLAYS_FILE", tmp_path / "plays.json")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    pipeline.save_model("p1", _model(finish_schedule=[_fs("LVT-1", "resilient", "Patcraft", "Rematerial", "Willow")]))
    return TestClient(main.app)


def test_add_condition_mints_from_documents_and_raises_decisions_once(client):
    r = client.post("/api/projects/p1/canvas/add-condition", json={"tag": "LVT-1", "flooring_type": "lvt"}).json()
    assert r["source"] == "documents" and r["decisions"][0]["new"] is True
    cond = client.get("/api/projects/p1/canvas/annotations").json()["conditions"][0]
    assert {x["src"] for x in cond["buildup"]} == {"labor", "document", "decision"}
    qs = client.get("/api/projects/p1/questions").json()["questions"]
    assert len(qs) == 1 and qs[0]["source"] == "engine:documents"
    assert qs[0]["relates_to"]["conditions"] == [cond["id"]]
    # a re-build does not re-raise (the answer, the note and the Q number stand)
    again = client.post("/api/projects/p1/conditions/doc-buildup", json={"tag": "LVT-1", "flooring_type": "lvt"}).json()
    assert again["decisions"][0]["new"] is False
    assert len(client.get("/api/projects/p1/questions").json()["questions"]) == 1


def test_rebuild_endpoint_writes_pencil_on_the_stored_condition(client):
    from conftest import put_ann
    cond = {**_recipe_cond(), "finish_tag": "LVT-1", "flooring_type": "lvt"}
    put_ann(client, {"sheets": [], "shapes": [], "conditions": [cond]})
    r = client.post("/api/projects/p1/canvas/rebuild-from-documents", json={"condition_id": "c1"}).json()
    assert r["ok"] and r["proposed"]["patched"] >= 2 and r["proposed"]["removed"] >= 2
    stored = client.get("/api/projects/p1/canvas/annotations").json()["conditions"][0]
    pend = [x for x in stored["buildup"] if (x.get("origin") or {}).get("reviewed") is False]
    assert pend and all(x["origin"]["method"] == "documents_v1" for x in pend)
    fin = next(x for x in stored["buildup"] if x["key"] == "k-fin")
    assert fin["item"] == "Carpet tile field material"                     # still ink as it was
    assert fin["origin"]["patch"]["item"] == "Patcraft - Rematerial"


def test_recipe_defaults_is_labor_only(client):
    r = client.get("/api/recipe-defaults/porcelain").json()
    assert r["source"] == "labor_reference" and {c["role"] for c in r["components"]} == {"labor"}


def test_a_twin_reads_its_base_finish_and_shares_its_decision():
    m = _model(finish_schedule=[_fs("CPT-01", "carpet", "Mohawk", "BP66A")])
    a = D.build(m, "CPT-01", "carpet_tile")
    b = D.build(m, "CPT-01 — 2nd Floor", "carpet_tile")
    assert next(r for r in b["rows"] if r["role"] == "finish")["item"] == "Mohawk - BP66A"
    assert [d["title"] for d in a["decisions"]] == [d["title"] for d in b["decisions"]]


def test_a_transition_tag_the_schedule_never_lists_asks_which_detail_profile():
    m = _model(products=[ProductRef(id="P1", role="transition", name="Schluter RENO-U (carpet tile to sealed concrete)",
                                    manufacturer="Schluter", source_sheet="A801 Transition Detail 1"),
                         ProductRef(id="P2", role="transition", name="Schluter VINPRO (carpet tile to LVT)",
                                    manufacturer="Schluter", source_sheet="A801 Transition Detail 2")])
    b = D.build(m, "TRN-1", "transition")
    prim = next(r for r in b["rows"] if r["role"] == "transition")
    assert prim["needs_product"] and prim["src"] == "decision"            # never a guessed profile
    (d,) = b["decisions"]
    assert "details name 2" in d["title"]
    assert [o["label"] for o in d["options"][1:]] == ["Schluter RENO-U (carpet tile to sealed concrete)",
                                                      "Schluter VINPRO (carpet tile to LVT)"]
    assert d["options"][1]["citations"][0]["ref"] == "A801 Transition Detail 1"


def test_one_decision_per_need_and_family_collects_every_tag(client):
    pipeline.save_model("p1", _model(finish_schedule=[_fs("CT-1", "tile", "TileBar", "Era"),
                                                      _fs("CT-2", "tile", "Daltile", "Stencil")]))
    for tag in ("CT-1", "CT-2"):
        client.post("/api/projects/p1/canvas/add-condition", json={"tag": tag, "flooring_type": "ceramic"})
    qs = client.get("/api/projects/p1/questions").json()["questions"]
    assert sorted(q["title"] for q in qs) == ["Grout for the tile — product selection unresolved",
                                              "Setting material (mortar) for the tile — product selection unresolved"]
    grout = next(q for q in qs if q["title"].startswith("Grout"))
    assert grout["relates_to"]["finish_tags"] == ["CT-1", "CT-2"] and len(grout["relates_to"]["conditions"]) == 2
    assert "Applies to: CT-1, CT-2." in grout["context"]
    assert {c["ref"] for c in grout["citations"]} == {"A601 · CT-1", "A601 · CT-2"}


def test_rebuild_never_doubles_a_primary_or_a_function_already_under_review():
    m = _model(finish_schedule=[_fs("CPT-1", "carpet", "Mohawk", "Wild Dyer GT353")])
    cond = _recipe_cond()
    for r in cond["buildup"]:
        if r["key"] in ("k-fin", "k-glue"):
            r["origin"] = {"reviewed": False, "op": "patch", "method": "mcp_agent_v1", "patch": {"item": "x"}}
    plan = D.rebuild_plan(cond, D.build(m, "CPT-1", "carpet_tile"))
    assert not plan["add"]                                   # no second finish row, no second adhesive
    assert not {"k-fin", "k-glue"} & ({p["key"] for p in plan["patch"]} | set(plan["remove"]))


def test_a_placeholder_never_replaces_a_named_transition():
    m = _model(products=[ProductRef(id="P1", role="transition", name="Schluter RENO-U", source_sheet="A801 Detail 1")])
    cond = {"id": "t", "finish_tag": "TRN-1", "flooring_type": "transition", "buildup": [
        {"key": "t-lab", "item": "Transition install labor", "role": "labor", "src": "recipe"},
        {"key": "t-1", "item": "Schluter RENO-U 1/4\" — carpet tile to sealed concrete", "role": "transition", "src": "recipe"}]}
    plan = D.rebuild_plan(cond, D.build(m, "TRN-1", "transition"))
    assert plan == {"add": [], "patch": [], "remove": []}


@pytest.mark.parametrize('field,ft,lc,expected', [
    ('FLOORING FLOORING MATERIAL','epoxy','',True),
    ('BASE','epoxy','',False), ('BASE','base','',True),
    ('WALL 2','tile','wall',True), ('FLOOR','unknown','',False),
])
def test_indexed_assignment_cites_only_matching_surface(monkeypatch, field, ft, lc, expected):
    from doc_conditions_api import indexed_assignment_source
    graph={'tables':[{'kind':'room-finish','sheet':'drawings.pdf#18','title':{'text':'FINISH SCHEDULE'},
                     'rows':[{'key':'123','cells':{field:{'text':'EP-1','bbox':[.5,.4,.6,.5]}}}]}]}
    monkeypatch.setattr('reading.tools.project_context',lambda pid:{'graph':graph})
    source=indexed_assignment_source('p1','EP-1',ft,lc)
    assert bool(source) == expected
    if source:
        assert source['sheet_id']=='drawings.pdf#18' and source['text']=='EP-1'
        assert source['bbox_norm']==[.5,.4,.6,.5]
        assert 'product and price remain unspecified' in source['evidence_scope']


@pytest.mark.parametrize('text,box,kind', [
    ('EP-10',[.5,.4,.6,.5],'room-finish'),
    ('EP-1',[.6,.4,.5,.5],'room-finish'),
    ('EP-1',[.5,.4,float('nan'),.5],'room-finish'),
    ('EP-1',[.5,.4,.6,.5],'duct'),
])
def test_indexed_assignment_rejects_near_tags_invalid_boxes_and_other_schedules(monkeypatch,text,box,kind):
    from doc_conditions_api import indexed_assignment_source
    graph={'tables':[{'kind':kind,'sheet':'drawings.pdf#18',
                     'rows':[{'key':'123','cells':{'FLOOR':{'text':text,'bbox':box}}}]}]}
    monkeypatch.setattr('reading.tools.project_context',lambda pid:{'graph':graph})
    assert indexed_assignment_source('p1','EP-1','epoxy') is None


def test_build_for_uses_indexed_assignment_without_inventing_finish_identity(monkeypatch):
    import doc_conditions_api as api
    monkeypatch.setattr(pipeline,'load_model',lambda pid:WorksheetModel(project_id=pid))
    monkeypatch.setattr('modules.estimator_guide.doc_locate.locator_for',lambda *args:None)
    monkeypatch.setattr(library,'list_plays',lambda *args:[])
    source={'kind':'schedule','ref':'FINISH SCHEDULE · 123 · FLOOR · EP-1','sheet_id':'drawings.pdf#18',
            'bbox_norm':[.5,.4,.6,.5],'text':'EP-1'}
    monkeypatch.setattr(api,'indexed_assignment_source',lambda *args:source)
    built=api.build_for('p1',tag='EP-1',flooring_type='epoxy')
    primary=next(row for row in built['rows'] if row.get('role')=='finish')
    assert primary['source']==source and primary['item']=='EP-1'
    assert not primary.get('spec') and 'unit_price' not in primary


def test_flagged_schedule_text_cannot_be_promoted_into_material_specification():
    row = _fs('EP-1', 'other', 'Sherwin Williams', 'Deco Flake',
              'Misread color', '6"', 'Cross-row remarks')
    row.needs_review = True
    row.review_reasons = ['unverified:color']
    model = _model(finish_schedule=[row])
    result = D.build(model, 'EP-1', 'epoxy')
    primary = next(r for r in result['rows'] if r['role'] == 'finish')
    assert primary['item'] == 'Sherwin Williams - Deco Flake'
    assert not primary.get('spec')
    assert 'Misread' not in primary['source']['text']
    assert '6"' not in primary['source']['text']
    assert any(d.get('need') == 'finish_verification' for d in result['decisions'])
    assert row.color == 'Misread color' and row.size == '6"'


def test_flagged_product_name_is_not_carried_as_an_established_product():
    row = _fs('PT-1', 'paint', 'Sherwin Williams', 'Invented model')
    row.review_reasons = ['unverified:product']
    result = D.build(_model(finish_schedule=[row]), 'PT-1', 'other')
    primary = next(r for r in result['rows'] if r['role'] == 'finish')
    assert 'Invented' not in primary['item']
    assert 'Invented' not in primary['source']['text']
    assert any(d.get('need') == 'finish_verification' for d in result['decisions'])


def test_rebuild_proposes_removing_only_the_exact_flagged_document_spec():
    row = _fs('EP-1', 'other', 'Sherwin Williams', 'Deco Flake', 'Misread color', '6"')
    row.review_reasons = ['unverified:color']
    built = D.build(_model(finish_schedule=[row]), 'EP-1', 'epoxy')
    current = {'key': 'finish', 'role': 'finish', 'item': 'EP1', 'src': 'document',
               'spec': 'Misread color · 6"'}
    plan = D.rebuild_plan({'flooring_type': 'epoxy', 'buildup': [current]}, built)
    assert plan['patch'][0]['fields']['spec'] == ''
    assert current['spec'] == 'Misread color · 6"'  # Still pencil, no silent rewrite.
    current['src'] = 'manual'
    manual = D.rebuild_plan({'flooring_type': 'epoxy', 'buildup': [current]}, built)
    assert all('spec' not in p['fields'] for p in manual['patch'])


def test_unidentified_product_does_not_claim_complete_specification_search():
    b=D.build(_model(),"LVT-TRIAL","lvt")
    text=json.dumps(b["decisions"])
    assert "no schedule row, legend or spec section names one" not in text
    assert "searched finish schedule, legends and spec sections" not in text
    assert "evidence available to this condition" in text
