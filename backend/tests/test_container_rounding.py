"""Purchase containers of one product round ONCE across the job.

Per-scope rounding bought a partial pail per scope item: a job carried one adhesive under
four LVP scope items (69,496 + 20,960 + 2,752 + 166 SF net, 10% waste, 1,000 SF per 4-gal
pail) and ordered 77 + 24 + 4 + 1 = 106 pails. The job needs 102.71, and the vendor RFQ
ordered 103. The rule: sum the lines' fractional needs, buy the
ceiling once, apportion it back over the lines as whole containers.

The other half of the contract is what does NOT move: a job whose products each sit on one
line, or whose per-line rounding already equals the job's, prices exactly as before —
byte for byte — and every line that does move is listed in model.container_rounding.
"""
import math

import pytest

from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import FlooringType, Measure, ScopeItem, WorksheetModel

ECO = "Acme Adhesive 1000 (4-gal pail)"


def _si(sid, tag, sf=None, lf=None, ft=FlooringType.lvt, buildup=None, **kw):
    return ScopeItem(id=sid, finish_tag=tag, flooring_type=ft,
                     measure=Measure(area_sf=sf, perimeter_lf=lf, **kw), buildup=buildup)


def _lvp(sid, tag, sf, adhesive=ECO, cov=1000.0, waste=0.10, extra=()):
    return _si(sid, tag, sf=sf, buildup=[
        {"item": tag, "role": "finish", "unit": "sf", "basis": "area_sf", "waste_pct": waste},
        {"item": adhesive, "role": "adhesive", "unit": "pail", "basis": "area_sf",
         "coverage": cov, "waste_pct": waste},
        {"item": "LVT labor", "role": "labor", "unit": "sf", "basis": "area_sf"},
        *extra,
    ])


def _four_scope_lvp():
    """Four LVP scope items on one job's quantities."""
    m = WorksheetModel(project_id="lvp-job")
    m.scope_items = [_lvp("s1", "LVP-01", 69496.31), _lvp("s2", "LVP-02", 20959.52),
                     _lvp("s3", "LVP-03", 2752.15), _lvp("s4", "LVP-03 Chevron — 1st Floor", 165.76)]
    return m


def _run(m, job_wide=True, monkeypatch=None):
    if not job_wide:
        monkeypatch.setattr(takeoff_engine, "_round_containers_job_wide", lambda *a, **k: [])
    takeoff_engine.run_takeoff(m)
    return m


def _eco(m):
    return [l for l in m.estimate_lines if l.item == ECO]


def test_one_adhesive_rounds_once_to_the_jobs_103(monkeypatch):
    old = _run(_four_scope_lvp(), job_wide=False, monkeypatch=monkeypatch)
    assert [l.qty for l in _eco(old)] == [77.0, 24.0, 4.0, 1.0]           # per scope: 106
    monkeypatch.undo()
    new = _run(_four_scope_lvp())
    eco = _eco(new)
    assert sum(l.qty for l in eco) == 103.0                                # the job's number
    assert all(float(l.qty).is_integer() for l in eco)                     # whole pails per line
    assert [l.scope_item_ref for l in eco] == ["s1", "s2", "s3", "s4"]     # attribution kept
    (cr,) = new.container_rounding
    assert (cr.item, cr.container, cr.per_line, cr.job, cr.delta) == (ECO, "pail", 106.0, 103.0, -3.0)
    assert cr.lines == [l.id for l in eco]
    assert cr.need == pytest.approx(93373.74 * 1.1 / 1000, abs=1e-3)
    # every moved line says so, in the units it is bought in
    assert all("job-wide round" in l.qty_note and "103 bought once" in l.qty_note for l in eco)
    assert all("rounded ONCE across the job" in " ".join(l.notes) for l in eco)


def test_largest_remainder_apportionment():
    # needs 76.45 / 23.06 / 3.03 / 0.18 → floors 76/23/3/0 = 102, one more to the largest fraction
    eco = _eco(_run(_four_scope_lvp()))
    assert [l.qty for l in eco] == [77.0, 23.0, 3.0, 0.0]


def test_same_product_across_finishes_pools_and_unit_must_agree():
    m = _four_scope_lvp()
    m.scope_items.append(_si("c1", "CPT-02", sf=3557.0, ft=FlooringType.carpet_tile, buildup=[
        {"item": ECO, "role": "adhesive", "unit": "pail", "basis": "area_sf", "coverage": 1000.0}]))
    # the same product bought by the GALLON is a different container — never pooled with pails
    m.scope_items.append(_si("c2", "CPT-03", sf=427.37, ft=FlooringType.carpet_tile, buildup=[
        {"item": ECO, "role": "adhesive", "unit": "gal", "basis": "area_sf", "coverage": 250.0}]))
    _run(m)
    pails = [l for l in _eco(m) if l.unit == "pail"]
    assert sum(l.qty for l in pails) == math.ceil(102.711 + 3.557)        # 107 = the job's 103 + 4
    gal = [l for l in _eco(m) if l.unit == "gal"]
    assert [l.qty for l in gal] == [2.0]
    assert [c.unit for c in m.container_rounding] == ["pail"]


def test_label_variants_are_not_guessed_into_one_product():
    m = WorksheetModel(project_id="p")
    m.scope_items = [_lvp("s1", "A", 1200.0, adhesive="Primer L (5-gal pail)", cov=3000.0),
                     _lvp("s2", "B", 1200.0, adhesive="Mapei Primer L gypcrete sealer (5-gal pail)", cov=3000.0)]
    _run(m)
    assert m.container_rounding == []
    assert [l.qty for l in m.estimate_lines if l.role == "adhesive"] == [1.0, 1.0]


def test_product_key_is_the_identity_when_present():
    # two spellings of one spec'd product (same Sourcebook key) ARE one product:
    # 1,200 SF × 1.10 ÷ 1,000 = 1.32 pails each → per scope 2 + 2 = 4, once 3
    m = WorksheetModel(project_id="p")
    m.scope_items = [_lvp("s1", "A", 1200.0, adhesive="Acme 1000 pail"), _lvp("s2", "B", 1200.0, adhesive="Acme Adhesive 1000")]
    for si in m.scope_items:
        si.buildup[1].product_key = "acme/adhesive_1000"
    _run(m)
    assert sum(l.qty for l in m.estimate_lines if l.role == "adhesive") == 3.0
    (cr,) = m.container_rounding
    assert (cr.product_key, cr.per_line, cr.job) == ("acme/adhesive_1000", 4.0, 3.0)


def test_sticks_round_once_across_the_job():
    # three doorways of one profile on three scope items: 3.3 + 3.3 + 3.3 lf = 9.9 lf
    # per scope: 3 sticks (24 lf); once across the job: 2 sticks (16 lf)
    m = WorksheetModel(project_id="p")
    m.scope_items = [_si(f"t{i}", f"TR-{i}", lf=3.3, ft=FlooringType.transition, buildup=[
        {"item": "Schluter RENO-U", "role": "transition", "unit": "lf", "basis": "perimeter_lf"}])
        for i in (1, 2, 3)]
    _run(m)
    prof = [l for l in m.estimate_lines if l.role == "transition"]
    assert sum(l.qty for l in prof) == 16.0
    assert all(l.qty % 8.0 == 0 for l in prof)
    (cr,) = m.container_rounding
    assert (cr.container, cr.per_line, cr.job) == ("8 ft stick", 3.0, 2.0)
    assert all("ft stick" in l.qty_note and "job-wide round" in l.qty_note for l in prof)


def test_labor_attic_roll_plan_and_single_lines_do_not_move():
    from modules.estimator_guide.model import AtticStockReq
    m = _four_scope_lvp()
    m.attic_stock = [AtticStockReq(pct=5.0, roles=["adhesive"], label="attic")]
    # a roll-goods finish priced off its cut plan is a LAYOUT — never re-rounded
    m.scope_items.append(_si("r1", "CPT-01", sf=4000.0, ft=FlooringType.carpet, buildup=[
        {"item": "CPT-01", "role": "finish", "unit": "sy", "basis": "area_sf", "coverage": 30.0}],
        roll_order_lf=400.0, roll_order_sf=4800.0, roll_plan="figured"))
    m.scope_items.append(_si("r2", "CPT-01 — 2nd Floor", sf=4000.0, ft=FlooringType.carpet, buildup=[
        {"item": "CPT-01", "role": "finish", "unit": "sy", "basis": "area_sf", "coverage": 30.0}],
        roll_order_lf=400.0, roll_order_sf=4800.0, roll_plan="figured"))
    _run(m)
    moved = {i for c in m.container_rounding for i in c.lines}
    for l in m.estimate_lines:
        if l.role == "labor" or l.attic_stock or l.flooring_type == "carpet":
            assert l.id not in moved, l.item
    assert [c.item for c in m.container_rounding] == [ECO]


def test_a_job_with_no_overrides_prices_byte_identically_except_the_itemized_rounding(monkeypatch):
    """The acceptance test for the whole PR. Same model, two engines: per-scope rounding (the
    old behaviour, job-wide round switched off) and job-wide. No waste override anywhere, no
    estimator default involved — the waste ladder never touches a stored row. Every estimate
    line is identical, field for field, EXCEPT the lines of a product listed in
    container_rounding; for those, the old lines sum to `per_line` and the new to `job`."""
    def build():
        m = _four_scope_lvp()
        m.scope_items += [
            _si("b1", "RB-1", lf=812.0, ft=FlooringType.base, buildup=[
                {"item": "Roppe 4in cove base", "role": "base", "unit": "lf", "basis": "perimeter_lf"},
                {"item": "Cove base adhesive (30-oz cartridge)", "role": "adhesive", "unit": "tube",
                 "basis": "perimeter_lf", "coverage": 60.0}]),
            _si("b2", "RB-1 — 2nd Floor", lf=640.0, ft=FlooringType.base, buildup=[
                {"item": "Roppe 4in cove base", "role": "base", "unit": "lf", "basis": "perimeter_lf"},
                {"item": "Cove base adhesive (30-oz cartridge)", "role": "adhesive", "unit": "tube",
                 "basis": "perimeter_lf", "coverage": 60.0}]),
            # one line of its product → per-scope and job-wide agree
            _si("t1", "CT-1", sf=240.0, ft=FlooringType.porcelain, buildup=[
                {"item": "CT-1", "role": "finish", "unit": "sf", "basis": "area_sf", "waste_pct": 0.1},
                {"item": "Keraflex SG (50 lb bag)", "role": "mortar", "unit": "bag", "basis": "area_sf", "coverage": 70.0}]),
        ]
        return m
    old = build()
    monkeypatch.setattr(takeoff_engine, "_round_containers_job_wide", lambda *a, **k: [])
    takeoff_engine.run_takeoff(old)
    monkeypatch.undo()
    new = build()
    takeoff_engine.run_takeoff(new)
    moved = {i for c in new.container_rounding for i in c.lines}
    old_by, new_by = {l.id: l for l in old.estimate_lines}, {l.id: l for l in new.estimate_lines}
    assert old_by.keys() == new_by.keys()
    for i in old_by:
        if i not in moved:
            assert old_by[i].model_dump() == new_by[i].model_dump(), i
    assert moved, "the fixture must exercise at least one moved product"
    for c in new.container_rounding:
        size = 8.0 if "stick" in c.container else 1.0
        assert sum(old_by[i].qty for i in c.lines) / size == c.per_line
        assert sum(new_by[i].qty for i in c.lines) / size == c.job
        assert c.delta == c.job - c.per_line < 0
        for i in c.lines:          # only qty and its explanation changed on a moved line
            o, n = old_by[i].model_dump(), new_by[i].model_dump()
            assert {k for k in o if o[k] != n[k]} <= {"qty", "qty_note", "notes", "rationale"}
    # cove base glue: 812/60 + 640/60 = 13.53 + 10.67 = 24.2 → 25, per scope 14 + 11 = 25 → unchanged
    assert {c.item for c in new.container_rounding} == {ECO}


def test_by_floor_rounds_per_floor_and_job_rounds_once():
    """CLAUDE.md: `Floors ∑` ≠ `Job` is not a bug. The By Floor tab re-runs the engine per
    floor, so each floor rounds ITS containers once; the Job column is the job-wide round —
    which now pools the twin scope items too."""
    import bidsheet_export
    from modules.estimator_guide.model import MeasureBucket
    m = WorksheetModel(project_id="p")
    s1 = _lvp("s1", "LVP-01", 2100.0)
    s1.measure_by = [MeasureBucket(floor="1st Floor", room="A", area_sf=1050.0),
                     MeasureBucket(floor="2nd Floor", room="B", area_sf=1050.0)]
    s2 = _lvp("s2", "LVP-01 — 3rd Floor", 1050.0)
    s2.measure_by = [MeasureBucket(floor="3rd Floor", room="C", area_sf=1050.0)]
    m.scope_items = [s1, s2]
    floors, rows = bidsheet_export.by_floor_rows(m)
    assert floors == ["1st Floor", "2nd Floor", "3rd Floor"]
    eco = next(r for r in rows if r[0] == ECO)
    assert eco[2:5] == [2.0, 2.0, 2.0]      # 1,155 SF a floor → 2 pails on each floor
    assert eco[5] == 6.0                     # Floors ∑
    assert eco[6] == 4.0                     # Job: ceil(3.465) once — per scope it was 3 + 2 = 5


# ── every existing project keeps per-line rounding; new projects round once ─────────
# Job-wide rounding must never move an existing number: a bid already sent was priced per scope
# item, and every rule change is forward-only — snapshot existing estimates and leave them as
# they are. A project created under this code is
# stamped "job" at creation; a record without the key — open or submitted — reads "per_line"
# (a read never writes) and the backend start stamps it so after banking its estimate.

import json as _json

import store
from modules.estimator_guide import pipeline


def _project(tmp_path, monkeypatch, pid, **rec):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / pid).mkdir()
    (tmp_path / pid / "project.json").write_text(_json.dumps({"id": pid, "name": pid, **rec}))
    pipeline.save_model(pid, _four_scope_lvp())
    return pid


def test_a_submitted_project_prices_byte_identically_to_main(tmp_path, monkeypatch):
    """Byte-identical to origin/main, two ways: (1) the per-scope quantities origin/main gives
    this model (77 / 24 / 4 / 1 pails, measured on main — the first test in this file), and
    (2) every estimate line, field for field, equals the engine with the job-wide round
    removed entirely. Plus the priced totals."""
    import pricing
    pid = _project(tmp_path, monkeypatch, "sent-job", status="submitted", submitted_at="2026-09-23")
    m = pipeline.load_model(pid)
    assert m.container_rounding_mode == "per_line"
    takeoff_engine.run_takeoff(m)
    assert [l.qty for l in _eco(m)] == [77.0, 24.0, 4.0, 1.0]            # origin/main's numbers

    ref = pipeline.load_model(pid)
    monkeypatch.setattr(takeoff_engine, "_round_containers_job_wide", lambda *a, **k: [])
    takeoff_engine.run_takeoff(ref)
    monkeypatch.undo()
    assert [l.model_dump() for l in m.estimate_lines] == [l.model_dump() for l in ref.estimate_lines]
    rates = {"items": {}, "by_role": {"adhesive": {"price": 80.0, "unit": "pail"}, "finish": {"price": 3.0, "unit": "sf"},
                                      "labor": {"price": 1.0, "unit": "sf"}}}
    assert pricing.price_model(m, rates)["totals"] == pricing.price_model(ref, rates)["totals"]
    # the job-wide numbers are still figured — as a PREVIEW for the Estimate card, nothing applied
    (cr,) = m.container_rounding
    assert (cr.per_line, cr.job) == (106.0, 103.0)
    assert not any("job-wide round" in l.qty_note for l in m.estimate_lines)


@pytest.mark.parametrize("rec,mode", [
    ({"status": "submitted"}, "per_line"), ({"status": "won"}, "per_line"), ({"status": "lost"}, "per_line"),
    ({"status": "in_review", "submitted_at": "2026-09-23"}, "per_line"),
    ({"status": "in_review"}, "per_line"), ({"status": "intake"}, "per_line"), ({}, "per_line"),
    ({"status": "in_review", "container_rounding": "job"}, "job"),
    ({"status": "submitted", "container_rounding": "job"}, "job"),
    ({"status": "in_review", "container_rounding": "per_line"}, "per_line"),
])
def test_an_unstamped_record_reads_per_line_whatever_its_status(tmp_path, monkeypatch, rec, mode):
    """Forward only: an existing record (no `container_rounding`) reads per_line, open or not —
    and the read writes nothing. A stamped record reads its stamp."""
    pid = _project(tmp_path, monkeypatch, "p", **rec)
    before = (tmp_path / pid / "project.json").read_bytes()
    assert pipeline.load_model(pid).container_rounding_mode == mode
    assert (tmp_path / pid / "project.json").read_bytes() == before, "a read never writes the record"


def test_a_new_project_is_created_job_wide(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    rec = store.create_project("Made today")
    assert rec["container_rounding"] == "job"
    pipeline.save_model(rec["id"], _four_scope_lvp())
    m = pipeline.load_model(rec["id"])
    assert m.container_rounding_mode == "job"
    takeoff_engine.run_takeoff(m)
    assert sum(l.qty for l in _eco(m)) == 103.0


def test_an_open_existing_project_prices_like_main_and_the_startup_stamp_keeps_it(tmp_path, monkeypatch):
    """The motivating case: an OPEN bid that predates job-wide rounding prices per line (106 pails,
    origin/main's numbers), before and after the startup stamp; the stamp banks the estimate and
    moves nothing."""
    pid = _project(tmp_path, monkeypatch, "lvp-job", status="in_review")
    model_before = (tmp_path / pid / "model.json").read_bytes()
    m = pipeline.load_model(pid)
    takeoff_engine.run_takeoff(m)
    assert [l.qty for l in _eco(m)] == [77.0, 24.0, 4.0, 1.0]
    assert pipeline.stamp_existing_projects()["stamped"] == 1
    rec = store.get_project(pid)
    assert rec["container_rounding"] == "per_line" and "existed before" in rec["container_rounding_why"]
    assert rec["container_rounding_snapshot"] == rec["estimating_rules"]["snapshot"], "one snapshot banks both"
    assert (tmp_path / pid / rec["container_rounding_snapshot"]["model_snapshot"]).exists()
    assert (tmp_path / pid / "model.json").read_bytes() == model_before
    m = pipeline.load_model(pid)
    takeoff_engine.run_takeoff(m)
    assert sum(l.qty for l in _eco(m)) == 106.0
    # once: a second start skips it
    assert pipeline.stamp_existing_projects() == {"stamped": 0, "skipped": 1, "failed": 0}


def test_the_startup_stamp_fills_container_rounding_on_a_record_that_already_has_its_rules(tmp_path, monkeypatch):
    """A record stamped with the estimating rules before container rounding joined the stamp gets
    per_line too, reusing the rules' snapshot rather than banking a second one."""
    snap = {"model_snapshot": "snapshots/before-recipe-retirement-2026-09-27.json"}
    pid = _project(tmp_path, monkeypatch, "p", status="in_review",
                   estimating_rules={"recipe_pricing": "recipes", "pattern_waste": "off", "snapshot": snap})
    assert pipeline.stamp_existing_projects() == {"stamped": 1, "skipped": 0, "failed": 0}
    rec = store.get_project(pid)
    assert rec["container_rounding"] == "per_line" and rec["container_rounding_snapshot"] == snap
    assert not (tmp_path / pid / "snapshots").exists()


def test_a_stamped_job_record_is_left_alone(tmp_path, monkeypatch):
    pid = _project(tmp_path, monkeypatch, "p", status="in_review", container_rounding="job",
                   estimating_rules={"recipe_pricing": "retired", "pattern_waste": "decision"})
    before = (tmp_path / pid / "project.json").read_bytes()
    assert pipeline.stamp_existing_projects() == {"stamped": 0, "skipped": 1, "failed": 0}
    assert (tmp_path / pid / "project.json").read_bytes() == before
    # priced job-wide, THEN submitted: the job-wide total is the one that went out — it stays
    store.update_project(pid, status="submitted")
    m = pipeline.load_model(pid)
    takeoff_engine.run_takeoff(m)
    assert sum(l.qty for l in _eco(m)) == 103.0


def test_the_estimator_switch_flips_it_on_purpose(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import config
    import main
    pid = _project(tmp_path, monkeypatch, "sub", status="submitted")
    c = TestClient(main.app)
    assert c.post(f"/api/projects/{pid}/container-rounding", json={"mode": "job"}).status_code == 423
    body = c.post(f"/api/projects/{pid}/container-rounding", json={"mode": "job", "locked_ok": True}).json()
    assert body["container_rounding_mode"] == "job"
    assert sum(l["qty"] for l in body["estimate_lines"] if l["item"] == ECO) == 103.0
    assert store.get_project(pid)["container_rounding"] == "job"
    body = c.post(f"/api/projects/{pid}/container-rounding", json={"mode": "per_line", "locked_ok": True}).json()
    assert sum(l["qty"] for l in body["estimate_lines"] if l["item"] == ECO) == 106.0
    assert c.post(f"/api/projects/{pid}/container-rounding", json={"mode": "sometimes", "locked_ok": True}).status_code == 422


def test_the_switch_banks_a_snapshot_before_it_moves_anything(tmp_path, monkeypatch):
    """The Estimate-tab card on an existing OPEN project: switching to job-wide banks model.json
    verbatim first (the #373 snapshot path), then re-prices; the record says who, when and where
    the snapshot is. Switching to the mode it already has banks nothing."""
    from fastapi.testclient import TestClient
    import config
    import main
    pid = _project(tmp_path, monkeypatch, "lvp-job", status="in_review")
    c = TestClient(main.app)
    c.post(f"/api/projects/{pid}/container-rounding", json={"mode": "per_line"})
    assert not (tmp_path / pid / "snapshots").exists(), "no change, no snapshot"
    assert "container_rounding_changes" not in store.get_project(pid)
    before = _json.loads((tmp_path / pid / "model.json").read_text())
    body = c.post(f"/api/projects/{pid}/container-rounding", json={"mode": "job"}).json()
    assert sum(l["qty"] for l in body["estimate_lines"] if l["item"] == ECO) == 103.0
    (ch,) = store.get_project(pid)["container_rounding_changes"]
    assert (ch["from"], ch["mode"]) == ("per_line", "job")
    banked = _json.loads((tmp_path / pid / ch["snapshot"]["model_snapshot"]).read_text())
    assert banked["name"].startswith("Before container rounding per line → job — ")
    assert banked["model"] == before, "the estimate as it stood before the switch, verbatim"
    # and back: a second, separate snapshot
    c.post(f"/api/projects/{pid}/container-rounding", json={"mode": "per_line"})
    chs = store.get_project(pid)["container_rounding_changes"]
    assert [(x["from"], x["mode"]) for x in chs] == [("per_line", "job"), ("job", "per_line")]
    assert len(list((tmp_path / pid / "snapshots").glob("*.json"))) == 2
