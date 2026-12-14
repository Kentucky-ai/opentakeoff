"""The sample project follows the company's trades (e2e round 2, 2026-10-31, P0-1).

A roofing + electrical company's "Open the sample project" opened a flooring job (carpet, LVT, sheet vinyl), $0.00, 30
unpriced lines and six canvas changes not in the estimate. The sample is now built from the company's own library
conditions for its trades, priced from its cost library and committed as sent; with nothing to build it from, no sample
is offered and an older one (of other trades) is neither kept nor listed.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import condition_library
import config
import costbook
import main
import settings
import store
from canvas_fingerprint import condition_fingerprint
from modules import demo_tour

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_SHA = "75f867ad6695d27a7ace1211e9d692045bf8c56dfd7a90d1b2f8588c4d8759ac"   # the City of Porterville's download
PRICES = [("R-100", "Fictional TPO membrane", "sf", 1.85, 1.10, "roofing"),
          ("R-120", "Fictional coping cap", "lf", 9.50, 6.25, "roofing"),
          ("R-130", "Fictional roof drain", "ea", 285.0, 120.0, "roofing"),
          ("R-140", "Fictional metal panel", "sf", 6.40, 3.20, "roofing"),
          ("E-100", "Fictional duplex receptacle", "ea", 4.10, 31.50, "electrical"),
          ("E-200", "Fictional EMT conduit", "lf", 1.35, 4.20, "electrical")]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    return TestClient(main.app)


def _library(rows=PRICES):
    picks = []
    for code, name, unit, material, labor, trade in rows:
        mid, lid = f"m{code[0].lower()}{code[2:]}", f"l{code[0].lower()}{code[2:]}"
        costbook.put("items", mid, {"name": name, "code": code, "unit": unit, "unit_cost": material, "category": "material",
                                    "suggested_waste": 5})
        costbook.put("items", lid, {"name": name, "code": code, "unit": unit, "unit_cost": labor, "category": "labor"})
        picks.append({"item_id": mid, "trade": trade})
    out = condition_library.from_items(costbook.load(), picks, by="Pat Manager")
    assert out["created"] == len(rows), out["errors"]


def _js_dirty(ann):
    """lib/dirty.js dirtyConditionIds on the stored annotations, run by Node (None when Node is not on this host)."""
    if not shutil.which("node"):
        return None
    script = ("import { dirtyConditionIds, conditionFingerprint } from '" + str(ROOT / "frontend/src/lib/dirty.js") + "';"
              "import fs from 'node:fs'; const a = JSON.parse(fs.readFileSync(0, 'utf8'));"
              "console.log(JSON.stringify({ dirty: [...dirtyConditionIds(a.conditions, a.shapes)],"
              " fps: Object.fromEntries(a.conditions.map((c) => [c.id, conditionFingerprint(c, a.shapes)])) }));")
    out = subprocess.run(["node", "--input-type=module", "-e", script], input=json.dumps(ann), capture_output=True, text=True,
                         timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_a_roofing_and_electrical_company_gets_its_own_finished_sample(client):
    settings.update_settings(trades_in_scope=["roofing", "electrical"])
    _library()
    plan = client.get("/api/demo/sample").json()
    assert plan["available"] and plan["trades"] == ["Roofing", "Electrical"] and plan["missing"] == []
    made = client.post("/api/demo/reset").json()
    assert made["ok"] and made["project_id"] == "demo-tour"

    record = store.get_project("demo-tour")
    assert record["is_demo"] and record["sample_trades"] == ["electrical", "roofing"]
    assert "Dental" not in record["name"] and record["active_work_package_id"] == "roofing"
    ann = client.get("/api/projects/demo-tour/canvas/annotations").json()
    conds = ann["conditions"]
    assert {c["trade"] for c in conds} == {"roofing", "electrical"}
    assert not any(c.get("flooring_type") not in (None, "unknown") for c in conds), "no flooring condition"
    assert len([c for c in conds if c["trade"] == "roofing"]) == 3, "up to three per trade"
    assert {c["measure_kind"] for c in conds if c["trade"] == "roofing"} == {"area", "linear", "count"}
    assert all(any(s["condition_id"] == c["id"] for s in ann["shapes"]) for c in conds)
    # each trade on its own sheet: a roof plan and a power plan (e2e round 3, P0-2), not the flooring sample's rooms
    sheet_of = {c["trade"]: {s["sheet_id"] for s in ann["shapes"] if s["condition_id"] == c["id"]} for c in conds}
    roof, power = demo_tour.sheet_key(demo_tour.ROOF_PAGE), demo_tour.sheet_key(demo_tour.ELEC_PAGE)
    assert sheet_of == {"roofing": {roof}, "electrical": {power}}
    assert [f["name"] for f in record["source_files"]] == [demo_tour.SAMPLE_PDF], "one real plan set, not drawn sheets"
    assert ann["sheet_tabs"] == [roof, power]
    assert ann["sheet_names"][roof].startswith("A3-121") and ann["sheet_names"][power].startswith("A3-111")

    # finished: every condition is in the estimate (stamped as sent, by the canvas's own rule) …
    assert all(c.get("committed_fp") == condition_fingerprint(c, ann["shapes"]) for c in conds)
    js = _js_dirty(ann)
    if js is not None:
        assert js["dirty"] == []
        assert js["fps"] == {c["id"]: condition_fingerprint(c, ann["shapes"]) for c in conds}, "the port matches lib/dirty.js"
    # … and priced from the company's library
    priced = client.get("/api/projects/demo-tour/priced-estimate").json()
    lines = priced["lines"]
    assert lines and all(isinstance(l["extended"], (int, float)) and l["extended"] > 0 for l in lines)
    assert {l["finish_tag"] for l in lines} == {c["finish_tag"] for c in conds}
    assert priced["totals"]["bid_total"] > 0
    # nothing of another trade anywhere in the sample
    # (the field name "flooring_type": "unknown" is what the canvas stamps on every trade condition, not content)
    text = json.dumps([ann, priced, record]).lower().replace('"flooring_type": "unknown"', "")
    found = {w: text[max(0, text.find(w) - 60):text.find(w) + 40] for w in ("carpet", "lvt", "sheet vinyl", "dental", "flooring") if w in text}
    assert not found, found
    assert [p["id"] for p in client.get("/api/projects").json()] == ["demo-tour"]


def test_a_trade_without_conditions_is_named_not_faked(client):
    settings.update_settings(trades_in_scope=["roofing", "plumbing"])
    _library([r for r in PRICES if r[5] == "roofing"])
    plan = client.get("/api/demo/sample").json()
    assert plan["available"] and plan["missing"] == ["Plumbing"] and "Plumbing has no conditions" in plan["message"]
    assert client.post("/api/demo/reset").json()["ok"]
    assert {c["trade"] for c in client.get("/api/projects/demo-tour/canvas/annotations").json()["conditions"]} == {"roofing"}


def test_no_conditions_for_the_trades_means_no_sample_and_no_stale_flooring_one(client):
    # an old flooring sample from before samples followed the trades
    settings.update_settings(trades_in_scope=["flooring"])
    assert client.post("/api/demo/reset").json()["ok"]
    assert store.get_project("demo-tour")["sample_trades"] == ["flooring"]
    settings.update_settings(trades_in_scope=["roofing", "electrical"])
    assert client.get("/api/projects").json() == [], "a sample of another trade is not listed"
    plan = client.get("/api/demo/sample").json()
    assert not plan["available"] and "Roofing and Electrical" in plan["message"]
    made = client.post("/api/demo/reset").json()
    assert made["ok"] is False and made["project_id"] is None and made["message"] == plan["message"]
    assert store.get_project("demo-tour") is None, "the old sample is removed, not kept"


def test_a_flooring_company_without_flooring_conditions_keeps_the_builtin_flooring_sample(client):
    settings.update_settings(trades_in_scope=["flooring"])
    plan = demo_tour.sample_plan()
    assert plan["available"] and plan["flooring_builtin"] and not plan["entries"]
    assert client.post("/api/demo/reset").json()["ok"]
    assert [p["id"] for p in client.get("/api/projects").json()] == ["demo-tour"]


def test_no_trades_picked_offers_no_sample(client):
    plan = client.get("/api/demo/sample").json()
    assert not plan["available"] and "Pick the trades you bid first" in plan["message"]


# e2e round 3 (P0-2): the roofing + electrical company's "finished" sample opened Not priced, 1 blocking, 12 of 12 lines
# unreviewed and 2 lines without a price (it used the company's $1 placeholder drain), drawn over the flooring sample's
# rooms (a TPO roof hatched over the waiting room, drains inside rooms) with the EMT conduit re-using the coping's LF.
PLACEHOLDER_DRAIN = ("R-125", "Fictional drain placeholder", "ea", 1.0, 1.0, "roofing")
NEEDS_PRICE = ("E-300", "Fictional LED troffer", "ea", None, 62.0, "electrical")
ROOF_EDGE = demo_tour._ROOF_OUTLINE


def _inside(pt, poly):
    x, y = pt
    hit = False
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            hit = not hit
    return hit


def _on_edge(pt, poly, tol=1.0):
    x, y = pt
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        if min(ax, bx) - tol <= x <= max(ax, bx) + tol and min(ay, by) - tol <= y <= max(ay, by) + tol:
            if abs((bx - ax) * (y - ay) - (by - ay) * (x - ax)) <= tol * max(abs(bx - ax), abs(by - ay), 1):
                return True
    return False


def test_the_sample_opens_finished_priced_reviewed_and_drawn_for_its_trades(client):
    settings.update_settings(trades_in_scope=["roofing", "electrical"])
    # the placeholder drain comes first in the library: the sample must pass over it for the priced drain
    _library([PRICES[0], PRICES[1], PLACEHOLDER_DRAIN, *PRICES[2:], NEEDS_PRICE])
    plan = client.get("/api/demo/sample").json()
    assert plan["available"] and plan["missing"] == []
    assert any("R-125" in n for n in plan["unpriced"]) and any("E-300" in n for n in plan["unpriced"])
    assert "Left out until their items have a real price" in plan["message"] and "R-125" in plan["message"]
    made = client.post("/api/demo/reset").json()
    assert made["ok"] and made["unpriced"] == plan["unpriced"]

    ann = client.get("/api/projects/demo-tour/canvas/annotations").json()
    conds = {c["finish_tag"]: c for c in ann["conditions"]}
    assert "R-125" not in conds and "E-300" not in conds, "no placeholder or needs-price item in the sample"
    assert {"R-100", "R-120", "R-130", "E-100", "E-200"} <= set(conds)
    shapes = lambda tag: [s for s in ann["shapes"] if s["condition_id"] == conds[tag]["id"]]
    pt = lambda s: (s["verts_norm"][0][0] * demo_tour.PAGE_W, s["verts_norm"][0][1] * demo_tour.PAGE_H)
    # roles by measure kind: counts are points, runs polylines, areas closed rings
    for c in conds.values():
        roles = {s["measure_role"] for s in shapes(c["finish_tag"])}
        assert roles == {{"area": "floor_area", "linear": "linear", "count": "count"}[c["measure_kind"]]}, c["finish_tag"]
    # the roof of A3-121, at its printed 1/4" = 1'-0" (18 pt to the foot): the membrane covers the whole roof (the main
    # roof and the porch roof, one outline), the coping runs its edge, the vents sit inside it
    ft = lambda pt: pt / 18
    ring = ROOF_EDGE + ROOF_EDGE[:1]
    twice = abs(sum(ax * by - bx * ay for (ax, ay), (bx, by) in zip(ring, ring[1:])))
    roof_sf = twice / 2 / 18 ** 2
    assert roof_sf == pytest.approx(331134 / 324, abs=0.5)
    (roof,) = shapes("R-100")
    assert roof["computed"]["area_sf"] == pytest.approx(roof_sf, abs=0.01)
    edge = shapes("R-120")[0]
    assert all(_on_edge((x * demo_tour.PAGE_W, y * demo_tour.PAGE_H), ROOF_EDGE) for x, y in edge["verts_norm"])
    assert edge["computed"]["perimeter_lf"] == pytest.approx(ft(689 + 502 + 592 + 152 + 97 + 350), abs=0.01)
    drains = [pt(s) for s in shapes("R-130")]
    assert len(drains) == 4 and all(_inside(p, ROOF_EDGE) and not _on_edge(p, ROOF_EDGE, 20) for p in drains)
    # electrical, on A3-111: each receptacle is counted at a receptacle label printed there; the conduit is its own run
    import pdfdoc as fitz
    doc = fitz.open(str(demo_tour.SAMPLE_DIR / demo_tour.SAMPLE_PDF))
    try:
        labels = [w[:4] for w in doc[demo_tour.ELEC_PAGE - 1].get_text("words") if w[4] in ("AFI", "GFI", "240V", "MW")]
    finally:
        doc.close()
    for x, y in (pt(s) for s in shapes("E-100")):
        assert any(x0 - 4 <= x <= x1 + 4 and y0 - 4 <= y <= y1 + 4 for x0, y0, x1, y1 in labels), (x, y)
    conduit = shapes("E-200")[0]["computed"]["perimeter_lf"]
    assert conduit != edge["computed"]["perimeter_lf"]
    # every condition its own geometry and quantity
    geoms = [json.dumps([s["verts_norm"] for s in shapes(t)]) for t in conds]
    assert len(set(geoms)) == len(geoms)
    model = client.get("/api/projects/demo-tour/model").json()
    measured = {si["finish_tag"]: si["measure"] for si in model["scope_items"]}
    assert measured["E-200"]["perimeter_lf"] == pytest.approx(conduit)
    assert measured["R-120"]["perimeter_lf"] == pytest.approx(edge["computed"]["perimeter_lf"])
    assert measured["R-100"]["area_sf"] == pytest.approx(roof_sf, abs=0.02)

    # finished: every line priced from a real price, every line reviewed, nothing blocking, the header filled
    priced = client.get("/api/projects/demo-tour/priced-estimate").json()
    assert priced["lines"] and not priced.get("placeholder_lines")
    assert all(isinstance(l["unit_price"], (int, float)) and l["unit_price"] > 1 for l in priced["lines"])
    assert all(l.get("review", {}).get("current") for l in priced["lines"] if l.get("line_key"))
    assert {l["review"]["by"] for l in priced["lines"] if l.get("review")} == {demo_tour.SAMPLE_REVIEWER}
    gate = client.get("/api/projects/demo-tour/client-readiness").json()
    assert gate["blockers"] == [], gate["blockers"]
    assert "header_fields" not in {w["key"] for w in gate["warnings"]}, gate["warnings"]


def test_a_trade_whose_conditions_have_no_real_price_is_left_out_and_named(client):
    settings.update_settings(trades_in_scope=["roofing", "electrical"])
    _library([r for r in PRICES if r[5] == "roofing"] + [("E-100", "Fictional duplex receptacle", "ea", 1.0, 1.0, "electrical")])
    plan = client.get("/api/demo/sample").json()
    assert plan["available"] and "Electrical has no condition with a real price yet" in plan["message"]
    assert client.post("/api/demo/reset").json()["ok"]
    assert {c["trade"] for c in client.get("/api/projects/demo-tour/canvas/annotations").json()["conditions"]} == {"roofing"}
    # with nothing priced at all, no sample: the sheet says why
    settings.update_settings(trades_in_scope=["electrical"])
    plan = client.get("/api/demo/sample").json()
    assert not plan["available"] and "none of yours has a real price yet" in plan["message"] and "E-100" in plan["message"]
    assert client.post("/api/demo/reset").json()["ok"] is False


def test_another_trade_gets_a_plain_building_sheet_of_its_own(client):
    settings.update_settings(trades_in_scope=["plumbing"])
    _library([("P-100", "Fictional PVC pipe", "lf", 2.10, 3.40, "plumbing"),
              ("P-200", "Fictional floor drain", "ea", 95.0, 60.0, "plumbing")])
    assert client.post("/api/demo/reset").json()["ok"]
    ann = client.get("/api/projects/demo-tour/canvas/annotations").json()
    assert {s["sheet_id"] for s in ann["shapes"]} == {demo_tour.sheet_key(demo_tour.FLOOR_PAGE)}   # A3-101, the floor plan
    assert (store.PROJECTS_DIR / "demo-tour" / "source" / demo_tour.SAMPLE_PDF).is_file()


def test_the_sample_sheets_print_their_scale_file_under_their_discipline_and_draw_only_what_is_counted(client):
    """e2e round 4: the sample's sheets read "No scale printed" (Scale custom), the roof plan filed under "Resource",
    four roof drains were drawn but no condition counted them, the TPO covered only one of the two roofs and the polyiso
    only the other, and the projects list said "2 plan sets · 2 sheets". The sample is now one real 40-sheet set."""
    import hashlib
    import pdfdoc as fitz
    import scale_labels
    from project_record import inventory
    settings.update_settings(trades_in_scope=["roofing", "electrical"])
    # the company of the review: a priced membrane and insulation, a coping, a placeholder-priced drain (left out)
    _library([PRICES[0], ("R-110", "Fictional polyiso insulation", "sf", 1.20, 0.45, "roofing"), PRICES[1],
              PLACEHOLDER_DRAIN, *PRICES[4:]])
    assert client.post("/api/demo/reset").json()["ok"]
    record = store.get_project("demo-tour")
    (src,) = record["source_files"]
    shipped = (demo_tour.SAMPLE_DIR / demo_tour.SAMPLE_PDF).read_bytes()
    assert src["pages"] == 40 and src["sha256"] == hashlib.sha256(shipped).hexdigest() == SAMPLE_SHA, "the city's file, unaltered"
    ann = client.get("/api/projects/demo-tour/canvas/annotations").json()
    conds = {c["finish_tag"]: c for c in ann["conditions"]}
    assert {"R-100", "R-110", "R-120"} <= set(conds) and not any(c["measure_kind"] == "count" for c in conds.values()
                                                                 if c["trade"] == "roofing")
    # membrane and insulation each cover the whole roof, the same outline
    covers = {tag: sorted(json.dumps(s["verts_norm"]) for s in ann["shapes"] if s["condition_id"] == conds[tag]["id"])
              for tag in ("R-100", "R-110")}
    assert len(covers["R-100"]) == 1 and covers["R-100"] == covers["R-110"]
    doc = fitz.open(str(store.PROJECTS_DIR / "demo-tour" / "source" / demo_tour.SAMPLE_PDF))
    try:
        for sheet in ann["sheets"]:
            page = int(sheet["sheet_id"].rsplit("#", 1)[1])
            text = doc[page - 1].get_text()
            # the printed scale is the scale the sheet is set to
            assert scale_labels.scales_in(text) == ['1/4" = 1\'-0"'], text
            assert sheet["units_per_px"] == pytest.approx(scale_labels.label_upp('1/4" = 1\'-0"'))
            number = ann["sheet_names"][sheet["sheet_id"]].split(" ", 1)[0]
            assert number in text, (number, "the sheet's own number, as printed")
            disc = inventory.identity({"number": number, "title": "", "discipline": sheetmeta_disc(number)})["discipline"]
            assert disc == "architectural", (number, disc)   # this set files its roof and MEP plans under A3
    finally:
        doc.close()


def sheetmeta_disc(number):
    from project_record import sheets as sheetmeta
    return sheetmeta.parse_number(number).get("discipline", "")


def test_readiness_names_a_condition_drawn_after_its_send(client):
    """Concrete trade check 2026-11-21: work saved on the canvas but not sent (the canvas left within its 8 s settle) read
    as "every condition committed" on the readiness card, and the client copy went out without it."""
    settings.update_settings(trades_in_scope=["roofing", "electrical"])
    _library()
    assert client.post("/api/demo/reset").json()["ok"]
    check = lambda: next(c for c in client.get("/api/projects/demo-tour/readiness").json()["checks"]   # noqa: E731
                         if c["key"] == "takeoff_committed")
    assert check()["status"] == "ok"   # the sample is stamped as sent: the server's fingerprint port agrees
    ann = client.get("/api/projects/demo-tour/canvas/annotations").json()
    cond = next(c for c in ann["conditions"] if c["measure_kind"] == "count")
    mark = next(s for s in ann["shapes"] if s["condition_id"] == cond["id"])
    extra = {**mark, "id": "shp-fictional-extra", "gid": "", "verts_norm": [[0.31, 0.37]]}
    saved = client.put("/api/projects/demo-tour/canvas/annotations",
                       json={**ann, "base_rev": ann["rev"], "shapes": [*ann["shapes"], extra]})
    assert saved.status_code == 200, saved.text
    after = check()
    assert after["status"] == "warn" and cond["finish_tag"] in after["detail"] and "changed on the canvas" in after["detail"]


def _pdf_words(path, page=1):
    import pdfdoc as fitz
    doc = fitz.open(str(path))
    try:
        return [(w[4], w[:4]) for w in doc[page - 1].get_text("words")]
    finally:
        doc.close()


def _covers(box, word_rect):
    x0, y0, x1, y1 = word_rect
    cx, cy = (x0 + x1) / 2 / demo_tour.PAGE_W, (y0 + y1) / 2 / demo_tour.PAGE_H
    return box[0] <= cx <= box[2] and box[1] <= cy <= box[3]


@pytest.mark.parametrize("trades", [["roofing", "electrical"], ["flooring"]])
def test_the_sample_opens_its_assistant_on_a_recorded_answer_whose_every_citation_lands_on_what_it_says(client, trades):
    """Onboarding (2026-12-02): the sample shows what the Assistant answers from plans, cited to the sheet, before a card is
    on file; a citation that misses its words costs more trust than none, so each one is checked against the PDF."""
    settings.update_settings(trades_in_scope=trades)
    if trades != ["flooring"]:
        _library()
    assert client.post("/api/demo/reset").json()["ok"]
    convs = client.get("/api/assistant/conversations", params={"project_id": "demo-tour"}).json()
    convs = convs.get("conversations", convs) if isinstance(convs, dict) else convs
    assert [c["title"] for c in convs] == [demo_tour.SAMPLE_CHAT_TITLE]
    conv = client.get(f"/api/assistant/conversations/{convs[0]['id']}", params={"project_id": "demo-tour"}).json()
    conv = conv.get("conversation", conv)
    turns = conv["turns"]
    assert len(turns) == 3 and all(t["reply"].startswith("*Recorded sample answer") for t in turns)
    assert [t["ask"] for t in turns] == ["What floor finishes does the finish schedule call for?",
                                         "How many doors and windows are there, and what sizes?",
                                         "What's on the takeoff, and how much of each?"]
    assert "Try it on your own plans" in turns[-1]["reply"]
    src = store.PROJECTS_DIR / "demo-tour" / "source"
    ann = client.get("/api/projects/demo-tour/canvas/annotations").json()
    shapes = {s["sheet_id"]: [] for s in ann["shapes"]}
    for s in ann["shapes"]:
        shapes[s["sheet_id"]].append(s)
    import hashlib
    sha = hashlib.sha256((src / demo_tour.SAMPLE_PDF).read_bytes()).hexdigest()
    words = {}
    for t in turns:
        cites = t["steps"][0]["link"]["citations"]
        assert cites and all(c["row_key"] in t["reply"] for c in cites)          # each one is clickable in the text
        for c in cites:
            assert c["source_sha256"] == sha                                       # checked, not warned
            file, page = c["sheet_id"].rsplit("#", 1)
            assert file == demo_tour.SAMPLE_PDF
            if c["column"] == "Quantity":                                          # a shape of its condition inside
                cond = next(k for k in ann["conditions"] if (k.get("label") or k.get("finish_tag")) == c["row_key"])
                mine = [s for s in shapes[c["sheet_id"]] if s["condition_id"] == cond["id"]]
                b = c["bbox_norm"]
                assert any(all(b[0] <= x <= b[2] and b[1] <= y <= b[3] for x, y in s["verts_norm"]) for s in mine)
                continue
            # a schedule row: the value it quotes is printed inside the box it opens on, on A3-101
            assert int(page) == demo_tour.FLOOR_PAGE
            on = words.setdefault(page, _pdf_words(src / file, int(page)))
            want = c["text"].split(" × ")[0].split()[0]
            assert any(w == want and _covers(c["bbox_norm"], r) for w, r in on), (c, want)
            name = c["row_key"].split()[-1]                                        # the room name, or the door/window no.
            assert any(w == name and _covers(c["bbox_norm"], r) for w, r in on), (c, name)
    # what the schedules say, read by hand off the printed A3-101 (the index's read has to match it)
    finish = {(c["row_key"], c["text"]) for c in turns[0]["steps"][0]["link"]["citations"]}
    assert {("LIVING", "LVT"), ("BATH", "CT"), ("BEDROOM 1", "CPT"), ("BEDROOM 2", "CPT"), ("W.I.C.", "CPT"),
            ("CL", "LVT")} <= finish, finish
    assert "Every ceiling is GWB." in turns[0]["reply"] and "no base is scheduled" in turns[0]["reply"]
    open_ = {c["row_key"]: c["text"].replace(" ", "") for c in turns[1]["steps"][0]["link"]["citations"]}   # as printed: 3' - 0"
    assert {k: v for k, v in open_.items() if k.startswith("Door")} == {
        "Door 1": "3'-0\"", "Door 2": "2'-8\"", "Door 3": "3'-0\"", "Door 4": "5'-0\"", "Door 5": "3'-0\"",
        "Door 6": "2'-8\"", "Door 7": "2'-8\"", "Door 8": "5'-0\""}, open_
    assert sorted(k for k in open_ if k.startswith("Window")) == [f"Window {n}" for n in range(1, 9)], open_
    assert "**8 doors**" in turns[1]["reply"] and "**8 windows**" in turns[1]["reply"]
    # rebuilt fresh: still one recorded conversation, never a pile of them
    assert client.post("/api/demo/reset").json()["ok"]
    again = client.get("/api/assistant/conversations", params={"project_id": "demo-tour"}).json()
    again = again.get("conversations", again) if isinstance(again, dict) else again
    assert len(again) == 1
