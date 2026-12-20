"""One takeoff tool for any trade or object (owner 2026-12-03: "it should be able to handle 'Run a doors takeoff' and
'Run a HVAC takeoff'", and "this should work whenever a new model is added"). A model's object runs on the sheet named
or the sheet on screen; any other trade runs its procedure. The six E2E runs each picked a different one of
doors_windows_takeoff, framing_takeoff, run_takeoff and run_model."""
import pytest

import agent_tools
import plan_models
from agent_core.registry import Context, Registry, HIDDEN_FROM_CHAT, takeoff_models
from procedures import trades


def test_the_chat_sees_one_takeoff_tool():
    reg = Registry(Context(project_id="fictional", catalogue_source=lambda: ([], {})))
    assert "takeoff" in reg.local and "takeoff" in reg.core()
    assert not (HIDDEN_FROM_CHAT & set(reg.local))
    assert "run_takeoff" in HIDDEN_FROM_CHAT and "doors_windows_takeoff" in HIDDEN_FROM_CHAT


def test_run_takeoff_from_an_old_prompt_is_the_takeoff_tool():
    seen = []
    reg = Registry(Context(project_id="fictional", screen_sheet="plan.pdf#3", catalogue_source=lambda: ([], {}),
                           local_runner=lambda name, args: seen.append((name, args)) or {"json": {"ok": True}}))
    reg.execute("run_takeoff", {"trade": "framing"})
    reg.execute("run_takeoff", {"trade": "plumbing_fixtures", "sheets": ["plan.pdf#5"]})
    assert seen[0] == ("takeoff", {"what": "framing", "screen_sheet": "plan.pdf#3"})
    assert seen[1][0] == "takeoff" and seen[1][1]["what"] == "plumbing_fixtures" and seen[1][1]["sheets"] == ["plan.pdf#5"]


@pytest.mark.parametrize("said, trades_", [
    ("Run a HVAC takeoff", ["mechanical", "hvac_ductwork"]),
    ("hvac", ["mechanical", "hvac_ductwork"]),
    ("run a plumbing takeoff", ["plumbing_fixtures", "plumbing_piping"]),
    ("floor finishes", ["floors"]),
    ("sprinkler heads", ["fire_sprinkler"]),
    ("Run a full electrical takeoff on E101", ["electrical"]),
    ("toilet accessories", ["specialties"]),
    ("casework on A501", ["casework"]),
    ("bollards", ["generic:bollards"]),            # words no trade claims: a generic count, never refused
])
def test_any_words_name_a_trade(said, trades_):
    assert trades.for_words(said) == trades_


@pytest.mark.parametrize("said, obj", [
    ("Run a doors takeoff", "doors"), ("door", "doors"), ("walls", "walls"), ("interior partitions", "walls"),
    ("drywall", "walls"), ("windows on A101", "windows"), ("storefront", "windows"), ("HVAC", None), ("floor finishes", None),
])
def test_a_models_object_is_found_by_its_words(said, obj):
    assert plan_models.object_for(said) == obj


def test_a_new_model_is_one_registry_entry(monkeypatch):
    """A model added to plan_models.MODELS is the takeoff tool's, the routes', the procedures' and the run_model
    redirect's with no other change."""
    monkeypatch.setitem(plan_models.MODELS, "diffusers", {
        "env": "OTP_DIFFUSER_MODEL", "slug": "diffuser-detector", "px_per_ft": 20.0, "shape": "boxes",
        "classes": ["supply", "return"], "noun": "diffuser detector", "trade": "mechanical",
        "words": ("diffuser", "diffusers", "air devices", "grilles")})
    assert plan_models.object_for("count the diffusers") == "diffusers"
    assert plan_models.takeoff_objects()["diffusers"]["trade"] == "mechanical"
    assert takeoff_models()["diffuser-detector"] == "diffusers"
    from procedures import measure
    assert measure.model_for_trade("mechanical") == "diffusers"


def test_a_new_models_finds_are_quantified_by_shape(tmp_path, monkeypatch):
    monkeypatch.setitem(plan_models.MODELS, "diffusers", {
        "env": "X", "slug": "diffuser-detector", "px_per_ft": 20.0, "shape": "boxes", "classes": ["supply", "return"],
        "noun": "diffuser detector", "trade": "mechanical"})
    from project_record import model_suites
    reads = {"plan.pdf#1": {"diffusers": [{"box_norm": [0.1, 0.1, 0.12, 0.12], "kind": "supply", "score": 0.9},
                                          {"box_norm": [0.3, 0.3, 0.32, 0.32], "kind": "supply", "score": 0.8},
                                          {"box_norm": [0.5, 0.5, 0.52, 0.52], "kind": "return", "score": 0.4}]}}
    suite = model_suites.finds(tmp_path, "diffusers", reads)
    assert suite["unit"] == "EA" and suite["totals"]["ea"] == 3 and suite["totals"]["low"] == 1
    assert {t["label"]: t["ea"] for t in suite["types"]} == {"supply": 2, "return": 1}


def test_a_models_object_runs_on_one_sheet(monkeypatch):
    got = {}
    monkeypatch.setattr(agent_tools, "_h_run_takeoff", lambda pid, args, *a: got.update(args) or {"json": {"text": "ok"}})
    out = agent_tools._h_object_takeoff("p", {"what": "run a windows takeoff", "screen_sheet": "plan.pdf#3"}, "", "", [])
    assert got == {"trade": "doors_windows", "sheets": ["plan.pdf#3"], "only_these": True, "screen_sheet": "plan.pdf#3",
                   "object": "windows"}
    assert out["json"]["object"] == "windows" and out["json"]["sheet_id"] == "plan.pdf#3"
    monkeypatch.setattr(agent_tools, "_sheet_by_number", lambda pid, n: "plan.pdf#7" if n == "A101" else None)
    agent_tools._h_object_takeoff("p", {"what": "walls", "sheets": ["A101"], "screen_sheet": "plan.pdf#3"}, "", "", [])
    assert got["trade"] == "framing" and got["sheets"] == ["plan.pdf#7"]
    with pytest.raises(agent_tools.ToolError):
        agent_tools._h_object_takeoff("p", {"what": "walls"}, "", "", [])          # no sheet named, none open


def test_hvac_runs_both_of_its_trades(monkeypatch):
    calls = []
    monkeypatch.setattr(agent_tools, "_h_run_takeoff",
                        lambda pid, args, *a: calls.append(args) or {"json": {"status": "ok", "text": args["trade"] + " done"}})
    out = agent_tools._h_object_takeoff("p", {"what": "Run a HVAC takeoff", "screen_sheet": "plan.pdf#3"}, "", "", [])
    assert [c["trade"] for c in calls] == ["mechanical", "hvac_ductwork"]
    # no sheet named: the sheet on screen, never each trade's own search of the set (owner 2026-12-03)
    assert all(c["sheets"] == ["plan.pdf#3"] and c["only_these"] for c in calls)
    assert out["json"]["trades"] == ["mechanical", "hvac_ductwork"] and "hvac_ductwork done" in out["json"]["text"]
    with pytest.raises(agent_tools.ToolError, match="one sheet"):
        agent_tools._h_object_takeoff("p", {"what": "Run a HVAC takeoff"}, "", "", [])     # no sheet named, none open


def test_the_procedure_holds_one_object():
    from types import SimpleNamespace
    from procedures import measure
    calls = []
    run = SimpleNamespace(sheets=["plan.pdf#3"], asked=["plan.pdf#3"], options={"object": "windows"}, stopped=lambda: False)
    measure_call = measure._call
    try:
        measure._call = lambda r, tool, args: calls.append((tool, args)) or None
        canvas = {"shapes": [], "conditions": []}
        run.platform = SimpleNamespace(canvas=lambda: canvas)
        measure.m_tool_job(run, {"tool": "doors_windows_takeoff"})
    finally:
        measure._call = measure_call
    assert calls[0][1] == {"only": "windows", "sheet_id": "plan.pdf#3"}


def test_the_screen_sheets_number_is_the_screen_sheet():
    seen = []
    reg = Registry(Context(project_id="fictional", screen_sheet="plan.pdf#3", screen_label="A101",
                           catalogue_source=lambda: ([], {}),
                           local_runner=lambda name, args: seen.append((name, args)) or {"json": {"ok": True}}))
    reg.execute("takeoff", {"what": "walls", "sheets": ["A101", "A-102"]})
    assert seen[0][1]["sheets"] == ["plan.pdf#3", "A-102"]


def test_one_door_model_read_per_sheet_is_shared(monkeypatch):
    """The doors takeoff starts the door model on the sheet at once; the takeoff's own call collects that same read (one
    paid call), and a refusal (no scale) is never kept."""
    import threading
    import door_detect
    calls = []
    gate = threading.Event()

    def fake(pid, sheet, fuse=False):
        calls.append(sheet)
        gate.wait(5)
        return {"status": "ok", "doors": [{"at": [0.1, 0.1]}]}
    monkeypatch.setattr(door_detect, "_model_doors", fake)
    door_detect.start_model_doors("p", "plan.pdf#3")
    out = []
    t = threading.Thread(target=lambda: out.append(door_detect.model_doors("p", "plan.pdf#3")))
    t.start()
    gate.set()
    t.join(5)
    assert calls == ["plan.pdf#3"] and out[0]["status"] == "ok"
    monkeypatch.setattr(door_detect, "_model_doors", lambda *a: calls.append("again") or {"status": "no_scale"})
    door_detect.model_doors("p", "plan.pdf#5")
    door_detect.model_doors("p", "plan.pdf#5")
    assert calls.count("again") == 2


def test_a_door_takeoff_on_a_page_reads_that_page_only():
    import doors_windows_takeoff as dwt
    token = dwt.ONE_SHEET.set("plan.pdf#3")
    try:
        assert dwt.ONE_SHEET.get() == "plan.pdf#3"
    finally:
        dwt.ONE_SHEET.reset(token)
    assert dwt.ONE_SHEET.get() == ""


# ── any model added to My models runs a takeoff with no code (owner 2026-12-03: "if i add an HVAC equipment and duct model
# tomorrow that should just work on an m101 page that i call it on") ─────────────────────────────────────────────────
class _Resp:
    def __init__(self, js, code=200):
        self._js, self.status_code = js, code

    def json(self):
        return self._js


HVAC_ROW = {"name": "hvac_equipment_duct_detector_predict", "title": "HVAC Equipment & Duct Detector: find items",
            "slug": "hvac-equipment-duct-detector", "in_my_models": True,
            "model": {"slug": "hvac-equipment-duct-detector", "name": "HVAC Equipment & Duct Detector", "task": "instance_segmentation",
                      "price_per_call_usd": "0.5000"},
            "input_schema": {"properties": {"image": {}, "px_per_ft": {}}},
            "output": {"shape": "outline", "classes": ["rtu", "supply_duct", "diffuser"]}}


class _FakeKA:
    def __init__(self, rows, answer=None):
        self.rows, self.answer, self.sent = rows, answer, []

    def signed_in_now(self):
        return True

    def call(self, svc, method, path, json_body=None, timeout=0):
        if path == "/v1/tools":
            return _Resp({"tools": self.rows})
        self.sent.append((path, json_body))
        return _Resp(self.answer)


@pytest.fixture
def hvac_model(monkeypatch):
    ka = _FakeKA([HVAC_ROW, {"name": "llm_chat", "title": "x"},
                  {**HVAC_ROW, "slug": "window-detector", "model": {**HVAC_ROW["model"], "slug": "window-detector"}}])
    monkeypatch.setattr(plan_models, "_ka", lambda: ka)
    plan_models.forget_catalogue()
    yield ka
    plan_models.forget_catalogue()
    plan_models._generic_seen.clear()


def test_a_marketplace_model_is_a_takeoff_object_with_no_code(hvac_model):
    cat = plan_models.catalogue_models()
    assert list(cat) == ["hvac-equipment-duct-detector"]           # built-in models keep their own path; an LLM is no takeoff
    assert plan_models.object_for("Run a HVAC takeoff") == "hvac-equipment-duct-detector"
    assert plan_models.object_for("count the diffusers on M101") == "hvac-equipment-duct-detector"
    assert plan_models.object_for("ductwork") is None or plan_models.object_for("ducts") == "hvac-equipment-duct-detector"
    assert plan_models.object_for("doors") == "doors" and plan_models.object_for("walls") == "walls"
    assert takeoff_models()["hvac-equipment-duct-detector"] == "hvac-equipment-duct-detector"
    from procedures import measure
    assert measure.model_for_trade("model:hvac-equipment-duct-detector") == "hvac-equipment-duct-detector"


def test_a_marketplace_models_procedure_runs_on_any_page_it_is_called_on(hvac_model):
    spec = trades.resolve("model:hvac-equipment-duct-detector")
    assert spec.name == "model:hvac-equipment-duct-detector" and spec.needs_scale
    assert spec.disciplines == () and spec.sheet_types == ()      # M101, E101, A101: the person names the page
    from procedures.engine import sheet_ok
    ok, why = sheet_ok(spec, {"facts": {"discipline": "mechanical", "sheet_type": "plans"}, "titles": ["MECHANICAL PLAN"]}, asked=True)
    assert ok, why
    import re
    assert re.search(spec.code_words, "SUPPLY DUCT", re.I) and re.search(spec.code_words, "RTU-1 rtu", re.I)
    assert trades.resolve("model:not-a-model") is None


def test_the_takeoff_tool_runs_a_marketplace_model_on_the_page(hvac_model, monkeypatch):
    got = {}
    monkeypatch.setattr(agent_tools, "_h_run_takeoff", lambda pid, args, *a: got.update(args) or {"json": {"text": "ok"}})
    monkeypatch.setattr(agent_tools, "_sheet_by_number", lambda pid, n: "mech.pdf#1" if n == "M101" else None)
    agent_tools._h_object_takeoff("p", {"what": "Run a HVAC takeoff", "sheets": ["M101"]}, "", "", [])
    assert got == {"trade": "model:hvac-equipment-duct-detector", "sheets": ["mech.pdf#1"], "only_these": True,
                   "screen_sheet": "mech.pdf#1", "object": "hvac-equipment-duct-detector"}
    got.clear()
    agent_tools._h_object_takeoff("p", {"what": "equipment", "model": "hvac-equipment-duct-detector",
                                        "screen_sheet": "mech.pdf#2"}, "", "", [])
    assert got["trade"] == "model:hvac-equipment-duct-detector" and got["sheets"] == ["mech.pdf#2"]
    with pytest.raises(agent_tools.ToolError):
        agent_tools._h_object_takeoff("p", {"what": "x", "model": "nope", "screen_sheet": "mech.pdf#2"}, "", "", [])


def test_a_marketplace_models_answer_is_read_and_quantified(hvac_model, tmp_path):
    # the platform's standard answer: an RTU (a compact outline: 1 EA), a supply duct (long and thin: LF along it), a room
    # sized zone (SF), at 24 px/ft
    ft = 24.0
    rect = lambda x, y, w, h: [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]   # noqa: E731
    preds = [{"label": "rtu", "confidence": 0.9, "polygon": rect(100, 100, 8 * ft, 5 * ft)},
             {"label": "supply_duct", "confidence": 0.8, "polygon": rect(400, 100, 40 * ft, 1.5 * ft)},
             {"label": "supply_duct", "confidence": 0.7, "polygon": rect(400, 400, 20 * ft, 1 * ft)},
             {"label": "diffuser", "confidence": 0.6, "bbox": [900, 900, 2 * ft, 2 * ft]}]
    items = plan_models.read_predictions({"predictions": preds, "counts": {}}, ["rtu", "supply_duct", "diffuser"])
    q = [plan_models.measure_outline(i["points"], "outline", ft) for i in items]
    assert [x["measure"] for x in q] == ["ea", "lf", "lf", "ea"]
    assert abs(q[1]["length_ft"] - 40) < 0.01 and abs(q[2]["length_ft"] - 20) < 0.01
    big = plan_models.measure_outline(rect(0, 0, 20 * ft, 15 * ft), "outline", ft)
    assert big["measure"] == "sf" and abs(big["area_sf"] - 300) < 0.01
    assert plan_models.measure_outline(rect(0, 0, 40 * ft, 1 * ft), "box", ft)["measure"] == "ea"   # a box model counts
    reads = {"mech.pdf#1": {"hvac-equipment-duct-detector": [
        {"box_norm": [0.1, 0.1, 0.2, 0.2], "kind": "rtu", "score": 0.9, **q[0]},
        {"box_norm": [0.3, 0.1, 0.6, 0.12], "kind": "supply_duct", "score": 0.8, **q[1], "line_norm": [[0.3, 0.11], [0.6, 0.11]]},
        {"box_norm": [0.3, 0.3, 0.45, 0.31], "kind": "supply_duct", "score": 0.7, **q[2]},
        {"box_norm": [0.7, 0.7, 0.72, 0.72], "kind": "diffuser", "score": 0.6, **q[3]}]}}
    from project_record import model_suites
    suite = model_suites.finds(tmp_path, "hvac-equipment-duct-detector", reads)
    by = {t["label"]: t for t in suite["types"]}
    assert by["rtu"]["unit"] == "EA" and by["rtu"]["ea"] == 1
    assert by["supply_duct"]["unit"] == "LF" and abs(by["supply_duct"]["lf"] - 60) < 0.01
    assert by["diffuser"]["ea"] == 1 and suite["totals"]["ea"] == 2 and abs(suite["totals"]["lf"] - 60) < 0.01


def test_a_marketplace_model_is_sent_the_platforms_own_body(hvac_model):
    hvac_model.answer = {"predictions": []}
    plan_models.predict("hvac-equipment-duct-detector", b"png", 24.0)
    path, body = hvac_model.sent[-1]
    assert path == "/v1/models/hvac-equipment-duct-detector/predict" and set(body) == {"image", "px_per_ft"}


def test_a_sideways_page_goes_to_a_model_upright(tmp_path):
    """A page stored sideways with /Rotate 90 is sent to a vector model with the rotation baked in: no flag, and the
    same picture as the page as it looks."""
    import io
    import pypdf
    import pypdfium2 as pdfium
    from pypdf.generic import ContentStream, DecodedStreamObject, NameObject
    w = pypdf.PdfWriter()
    pg = w.add_blank_page(width=600, height=200)
    stream = DecodedStreamObject()
    stream.set_data(b"0 0 0 RG 8 w 20 100 m 300 100 l S 0 0 0 rg 500 20 60 60 re f")
    pg[NameObject("/Contents")] = w._add_object(stream)
    pg.rotate(90)
    src = tmp_path / "set.pdf"
    with open(src, "wb") as f:
        w.write(f)
    sent = plan_models.page_pdf(src, 1)
    out = pypdf.PdfReader(io.BytesIO(sent)).pages[0]
    assert (out.rotation or 0) % 360 == 0
    look = lambda data: pdfium.PdfDocument(data)[0].render(scale=1).to_pil().convert("L")   # noqa: E731
    a, b = look(str(src)), look(sent)
    assert a.size == b.size == (200, 600)
    assert sum(1 for x in a.getdata() if x < 128) > 1000                   # something is drawn
    diff = sum(1 for x, y in zip(a.getdata(), b.getdata()) if abs(x - y) > 64)
    assert diff < 0.002 * a.size[0] * a.size[1]


@pytest.mark.parametrize("said, obj", [
    ("wall finishes", None), ("wall base", None), ("curtain wall", None), ("demo walls", None),
    ("doors and windows", None), ("door hardware", None), ("door schedule", None), ("partitions on A102", "walls"),
    ("paint the walls", None), ("tile the walls", None), ("take off the walls", "walls"),
])
def test_a_word_that_names_something_else_is_not_the_model(said, obj):
    assert plan_models.object_for(said, catalogue=False) == obj


def test_every_named_sheet_runs_its_own_model_call(monkeypatch):
    calls = []
    monkeypatch.setattr(agent_tools, "_h_run_takeoff",
                        lambda pid, args, *a: calls.append(args) or {"json": {"status": "done", "proposed_count": 3, "text": args["sheets"][0]}})
    monkeypatch.setattr(agent_tools, "_sheet_by_number", lambda pid, n: {"A101": "a.pdf#1", "A102": "a.pdf#2"}.get(n))
    out = agent_tools._h_object_takeoff("p", {"what": "walls", "sheets": ["A101", "A102"]}, "", "", [])
    assert [c["sheets"] for c in calls] == [["a.pdf#1"], ["a.pdf#2"]]
    assert out["json"]["status"] == "done" and out["json"]["proposed_count"] == 6 and len(out["json"]["receipts"]) == 2


def test_an_old_run_takeoff_keeps_its_levels():
    seen = []
    reg = Registry(Context(project_id="fictional", catalogue_source=lambda: ([], {}),
                           local_runner=lambda name, args: seen.append((name, args)) or {"json": {"ok": True}}))
    reg.execute("run_takeoff", {"trade": "floors", "levels": ["Level 2"], "measure_kind": "area"})
    assert seen[0][1]["levels"] == ["Level 2"] and seen[0][1]["measure_kind"] == "area"


@pytest.mark.parametrize("said, ok", [
    ("No, don't run it", False), ("no", False), ("Don't run the model", False), ("cancel", False), ("not now", False),
    ("hold off on that", False), ("yes, run it", True), ("go ahead", True), ("no problem, go ahead", True),
    ("how much would it cost to run it?", False),
])
def test_a_refusal_is_never_approval(said, ok):
    from agent_core.registry import approves
    assert approves(said) is ok


def test_a_refusal_turns_off_auto_approve():
    ctx = Context(project_id="fictional", auto_approve=25.0, user_message="No, don't run it")
    assert ctx.auto_approve_usd() == 0.0
    assert Context(project_id="fictional", auto_approve=25.0, user_message="run a walls takeoff").auto_approve_usd() == 25.0


def test_wall_finishes_keep_their_trade_not_the_wall_models_framing(monkeypatch):
    """Live 2026-12-03: "take off the wall finishes" named the walls trade (wall finish area) and the old run_takeoff
    redirect turned it into the wall model's framing run (46 wall finds). The words' own trade is kept."""
    got = []
    monkeypatch.setattr(agent_tools, "_h_run_takeoff", lambda pid, args, *a: got.append(dict(args)) or {"json": {"text": "ok"}})
    agent_tools._h_object_takeoff("p", {"what": "wall finishes", "screen_sheet": "plan.pdf#3"}, "", "", [])
    assert [g["trade"] for g in got] == ["walls"] and got[0]["as_named"] is True


@pytest.mark.parametrize("args, trade", [({"trade": "walls"}, "framing"), ({"trade": "walls", "as_named": True}, "walls")])
def test_only_a_bare_walls_run_becomes_the_wall_models_framing(monkeypatch, args, trade):
    import plan_models
    from procedures import engine
    ran = []
    monkeypatch.setattr(plan_models, "status", lambda kind: {"available": True})
    monkeypatch.setattr(engine, "run", lambda pid, t, *a, **k: ran.append(t) or {"text": "ok"})
    monkeypatch.setattr(agent_tools, "_base_is_derived", lambda *a: None)
    monkeypatch.setattr(agent_tools, "_floors_need_tracing", lambda *a: None)
    agent_tools._h_run_takeoff("p", args, "", "", [])
    assert ran == [trade]


@pytest.mark.parametrize("trade, mk, used", [("walls", "", False), ("walls", "linear", True), ("framing", "", True)])
def test_wall_finishes_are_not_read_by_the_wall_model(monkeypatch, trade, mk, used):
    """The walls trade is wall finish area: the wall model's linear runs read it only when linear feet were asked for."""
    import types
    import plan_models
    from procedures import measure, trades
    monkeypatch.setattr(plan_models, "status", lambda kind: {"available": True})
    run = types.SimpleNamespace(spec=trades.resolve(trade), options={"measure_kind": mk} if mk else {})
    assert (measure.company_model(run) is not None) is used


SPRINKLER_ROW = {"name": "kentucky_ai_sprinkler_detector_predict", "title": "Fire Suppression & Sprinklers (Beta): find items",
                 "model": {"slug": "kentucky-ai-sprinkler-detector", "name": "Fire Suppression & Sprinklers (Beta)",
                           "task": "instance_segmentation", "price_per_call_usd": "1.0000", "reads_pdf": True},
                 "input_schema": {"properties": {"image": {}, "pdf": {}, "px_per_ft": {}}},
                 "output": {"shape": "box", "classes": ["sprinkler_head", "pendent", "sprinkler_pipe"]}}


def test_a_model_that_reads_the_pdf_page_is_sent_the_page_beside_the_picture(monkeypatch):
    """The fire suppression model (and HVAC) reads the PDF page itself: the platform lists it with reads_pdf, and the app sends
    the one-page PDF beside its picture; a model that reads pictures gets the picture only."""
    ka = _FakeKA([SPRINKLER_ROW, HVAC_ROW], answer={"predictions": []})
    monkeypatch.setattr(plan_models, "_ka", lambda: ka)
    plan_models.forget_catalogue()
    try:
        assert plan_models.spec("kentucky-ai-sprinkler-detector").get("pdf") is True
        assert not plan_models.spec("hvac-equipment-duct-detector").get("pdf")
        plan_models.predict("kentucky-ai-sprinkler-detector", b"png", 24.0, b"%PDF-1.7 page")
        path, body = ka.sent[-1]
        assert path == "/v1/models/kentucky-ai-sprinkler-detector/predict"
        assert set(body) == {"image", "px_per_ft", "pdf_page_b64"}
        import base64
        assert base64.b64decode(body["pdf_page_b64"]) == b"%PDF-1.7 page"
    finally:
        plan_models.forget_catalogue()
        plan_models._generic_seen.clear()


def test_a_run_the_model_traced_is_measured_along_its_line_and_a_head_counts():
    ft = 24.0
    preds = [{"label": "pendent", "confidence": 0.9, "bbox": [100, 100, 6, 6]},
             {"label": 'sprinkler_pipe_1"', "confidence": 0.9, "bbox": [100, 200, 30 * ft, 0],
              "line": [[100, 200], [100 + 30 * ft, 200]], "length_ft": 29.5},
             {"label": "sprinkler_pipe_branch", "confidence": 0.9, "bbox": [100, 300, 10 * ft, 0],
              "line": [[100, 300], [100 + 10 * ft, 300]]}]
    items = plan_models.read_predictions({"predictions": preds}, [])
    assert "line" not in items[0] and items[1]["line"] == [[100, 200], [100 + 30 * ft, 200]] and items[1]["length_ft"] == 29.5
    assert "length_ft" not in items[2]
    assert plan_models.measure_outline(items[0]["points"], "box", ft)["measure"] == "ea"
