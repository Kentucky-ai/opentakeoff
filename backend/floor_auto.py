"""The automatic floor takeoff, run once when a project's plans are first read.

owner 2026-10-18: "on floors my model starts them and a sonnet fixes them if needed. we check whats on a finish
schedule and we check if there are transitions and read the specs for the specified products for the buildups on
conditions supporting materials", and "lets get this wired in and make sure it should be happened when plans are first
read/parsed". Until now the chain started only when someone asked the assistant.

When plan_index finishes a pass that (re)built the sheet graph, ``on_index_ready`` queues ONE background run for that
index version (the graph key). The run is the deterministic chain, with zero model tokens:

  1. sheets       floor/finish plan sheets whose room tags a room-finish schedule covers (or that tag floor finish
                  codes), never RCP, roof, enlarged, elevation, detail, title or other-discipline sheets; one sheet per
                  set of rooms (a finish plan beats the floor plan that repeats its rooms).
  2. conditions   one finish-tag condition per floor and base code the schedule uses (add_condition, from the documents).
  3. floors       floor_takeoff on each picked sheet whose scale is confirmed: the same loopback tool call the assistant
                  makes (floor model, room check, splits, open area). A sheet with no confirmed scale is not run, as
                  floor_model_start refuses it before the paid run: it is listed in needs_you, and confirming its scale
                  on the canvas runs it then (``on_scale_confirmed``). Never a guessed scale.
  4. schedule     every room-finish schedule row has a floor shape and every floor shape a row; the rest is needs_you.
  5. transitions  derive_transitions on every pair of floor finishes on a picked sheet: butt joints propose as pencil,
                  wall-separated adjacency stays listed (withheld), never dropped.
  6. base         each room's schedule BASE code and its LF measured on the room (perimeter, wall-hug openings), per code.
                  derive_base derives from KEPT rooms only, so the runs propose when the rooms are kept.
  7. build-ups    the supporting materials (adhesive, underlayment, moisture mitigation, primer, transition strips, base
                  adhesive) the project specifications or the plans' notes state for each finish, as cited pencil rows
                  (src document, source kind spec). A material no document states is not added. No template assemblies.

Everything lands as pencil. The run record (``read``) carries timings per step, counts and needs_you; the assistant's
floor pre-step starts from it instead of redoing the work.

Cost: the floor model is the only step that can charge (the gateway meters each new sheet in AI credits; writes are
never metered, metering.check_write). Setting ``auto_floor_takeoff`` (company settings; a project record's own value
wins): "auto" (default) runs the floor model only on an unmetered workspace (self-host, unlimited or test account),
the free steps everywhere; "on" runs it on a metered workspace too; "off" runs nothing.
"""
from __future__ import annotations

import json
from agent_runtime.calibration import uniform_upp, uniform_upp_of, shape_upp
import logging
import os
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import floor_model_check
import store

log = logging.getLogger("spline")

VERSION = 1
SETTING = "auto_floor_takeoff"
MODES = ("auto", "on", "off")
RECORD_NAME = "floor_auto.json"
MAX_SHEETS = 6                 # picked floor sheets one run takes off
MAX_QUEUED = 32                # projects waiting for a run; more are dropped (a later index pass queues them again)
RUN_MAX_S = 45 * 60.0          # a run older than this is stale; the turn token lives this long
FLOOR_SHEET_MAX_S = 20 * 60.0  # one sheet's floor model may run this long (a dense sheet takes several minutes)
DUPLICATE_SHARE = 0.5          # this share of a sheet's scheduled rooms already on a picked sheet = the same rooms
UNASSIGNED = "UNASSIGNED FLOOR"
TRANSITION_TAG = "FLOOR TRANSITION"

_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="floor-auto")   # one run at a time per server
_GUARD = threading.Lock()
_QUEUED: set = set()

# Sheet picking. A sheet number outside these disciplines is skipped (no number: kept).
# VA / federal sets letter architecture as AE-102 (two letters, discipline + sub-discipline): live 2026-10-18, Office Finance
# Center AE-102 was dropped here as "another discipline" before any room was read. AD/AE/AS... still meet the title rules.
_SHEET_NO_OK = re.compile(r"^(A[A-Z]?|I|ID|IN|F|FF|FP)[\s\-.]?\d", re.I)
_HARD_SKIP = re.compile(r"\b(RCP|REFLECTED|CEILING|ROOF|ENLARGED|ELEVATIONS?|SECTIONS?|TITLE|COVER|SITE|DEMO(LITION)?|"
                        r"FURNITURE|FURNISHINGS?|SIGNAGE|LIFE\s+SAFETY|EGRESS|CODE\s+PLAN|POWER|LIGHTING|PLUMBING|"
                        r"MECHANICAL|ELECTRICAL|STRUCTURAL|FOUNDATION|FRAMING)\b", re.I)
_SOFT_SKIP = re.compile(r"\b(DETAILS?|SCHEDULES?|NOTES|LEGENDS?|SPECIFICATIONS?)\b", re.I)
_FLOOR_PLAN = re.compile(r"\b(FLOOR|FINISH)\b.*\bPLAN|\bPLAN\b.*\bFINISH", re.I)
_FINISH = re.compile(r"\bFINISH", re.I)
_LEVEL = re.compile(r"\b(LEVEL|FLOOR)\s*\d|\b(SECOND|THIRD|FOURTH|UPPER|LOWER|MEZZANINE|BASEMENT)\b", re.I)

# Floor and base finishes, by what the documents call them (the finish legend's material / description). Only used to
# give a condition its flooring type at birth and to read spec text for its family; never a material row.
_TYPE_WORDS = (("base", r"\b(COVE\s+BASE|RUBBER\s+BASE|VINYL\s+BASE|WALL\s+BASE|TILE\s+BASE|RESILIENT\s+BASE)\b"),
               ("carpet_tile", r"\bCARPET\s+TILES?\b"), ("carpet", r"\b(CARPET|BROADLOOM)\b"),
               ("lvt", r"\b(LUXURY\s+VINYL|LVT|LVP)\b"), ("vct", r"\b(VCT|VINYL\s+COMPOSITION)\b"),
               ("sheet_vinyl", r"\bSHEET\s+VINYL\b"), ("rubber", r"\bRUBBER\s+(FLOOR|TILE|SHEET)"),
               ("porcelain", r"\bPORCELAIN\b"), ("ceramic", r"\b(CERAMIC|QUARRY)\s+(FLOOR\s+)?TILE\b"),
               ("hardwood", r"\b(WOOD|HARDWOOD)\s+FLOOR"))
# A carpet row that sells by the tile ('Carpet ... 12" x 36" Tile', a hospital interiors set TCPT-1..4) is carpet tile, not roll goods.
_CARPET_AS_TILE = re.compile(r"\bTILES?\b", re.I)
_SOLD_BY_ROLL = re.compile(r"\b(BROADLOOM|ROLLS?|SHEET)\b", re.I)

# Roll goods (Flooring suite only): the roll spec a broadloom / sheet goods finish row states, so its cut plan is figured
# on the documents' roll width, pattern repeat and match instead of a blank 12' plain spec. a hospital interiors set I-901:
# 'CPT-1 Carpet ... 12' Broadloom; 48oz Weight; Pattern Rpt: 72"W x 66"L', 'CPT-5 ... Installation Pattern Rpt: 12'W x 12'L'.
ROLL_TYPES = ("carpet", "sheet_vinyl", "rubber")      # rollgoods.js ROLL_FLOORING_TYPES
_DIM = r"(\d+(?:\.\d+)?)\s*(?:(['’]|FT\b|FEET\b|FOOT\b)\s*-?\s*(?:(\d+(?:\.\d+)?)\s*(?:\"|”|''|IN(?:CH(?:ES)?)?\b))?|(\"|”|''|IN\b|INCH(?:ES)?\b))?"
_ROLL_WIDTH = (re.compile(_DIM + r"\s*(?:W\b|WIDE\b|WIDTH\b)?\s*(?:BROADLOOM|ROLL|SHEET\s+(?:VINYL|GOODS|RUBBER))", re.I),
               re.compile(r"\b(?:ROLL\s+)?WIDTH\s*:?\s*" + _DIM, re.I),
               re.compile(_DIM + r"\s*WIDE\b", re.I))
# 'Roll Dimensions: 6'7" x 65'5"' / 'Roll Dimensions:6.56 ft x 68.5' (a hospital interiors set SV-1 / SV-2): width x physical length,
# a bare number in feet
_ROLL_DIMS = re.compile(r"\bROLL\s+(?:DIMENSIONS?|SIZE)\s*:?\s*" + _DIM + r"\s*(?:[X×]|BY)\s*" + _DIM, re.I)
_ROLL_WIDTH_M = re.compile(r"(\d+(?:\.\d+)?)\s*(?:M|METERS?|METRES?)\b\s*(?:WIDE\s+)?(?:BROADLOOM|ROLL|SHEET|WIDE\b)", re.I)
_REPEAT_AT = re.compile(r"\b(?:PATTERN\s+)?(?:REPEAT|RPT)S?\b\.?\s*:?\s*", re.I)
_REPEAT_DIM = re.compile(r"\s*(?:([WLVH])\s*:?\s*)?" + _DIM + r"\s*(WIDE|WIDTH|LONG|LENGTH|[WLVH]\b)?\s*(?:[X×]|BY)?", re.I)
_LABEL = {"WIDE": "W", "WIDTH": "W", "LONG": "L", "LENGTH": "L"}
_HALF_DROP = re.compile(r"\b(?:HALF|1/2)[\s-]*DROP\b", re.I)
_FRACTION_DROP = re.compile(r"\b(QUARTER|THIRD|(\d)\s*/\s*(\d))[\s-]*DROP\b", re.I)
_STRAIGHT = re.compile(r"\b(?:STRAIGHT|SET)[\s-]*(?:ACROSS\s+)?MATCH\b|\bSTRAIGHT\s+ACROSS\b", re.I)


def _inches(m, base: int) -> float:
    """A _DIM match (starting at group `base`) in inches: feet (and inches) when a foot mark leads, else inches."""
    num, ft, inch, _in = m.group(base), m.group(base + 1), m.group(base + 2), m.group(base + 3)
    v = float(num)
    return v * 12 + float(inch or 0) if ft else v


def roll_spec(text: str) -> dict:
    """The roll_setup fields a finish row's own text states ({} when it states none). Roll width (ft), pattern repeat
    width / length (in) and the match; nothing is guessed — a repeat with no stated match stays straight (the engine's
    default), and fields the text does not state are left to the panel defaults."""
    text = str(text or "")
    out: dict = {}
    if m := _ROLL_DIMS.search(text):
        w, ln = (_inches(m, b) / 12 if (m.group(b + 1) or m.group(b + 3)) else float(m.group(b)) for b in (1, 5))
        if 3 <= w <= 20:
            out["roll_width_ft"] = round(w, 4)
            if 20 <= ln <= 300:
                out["roll_length_ft"] = round(ln, 2)
    if not out and (m := _ROLL_WIDTH_M.search(text)):
        if 1 <= float(m.group(1)) <= 6:
            out["roll_width_ft"] = round(float(m.group(1)) * 3.28084, 4)     # 2 m sheet vinyl = 6.56 ft
    for pat in () if out else _ROLL_WIDTH:
        m = pat.search(text)
        if m:
            # a foot or inch mark says which; a bare number ('12 BROADLOOM', 'WIDTH: 12') is feet
            w = _inches(m, 1) / 12 if (m.group(2) or m.group(4)) else float(m.group(1))
            if 3 <= w <= 20:
                out["roll_width_ft"] = round(w, 4)
                break
    for at in _REPEAT_AT.finditer(text):
        dims, pos = [], at.end()
        while len(dims) < 2:
            m = _REPEAT_DIM.match(text, pos)
            if not m or not m.group(2):
                break
            lab = (m.group(1) or m.group(6) or "").upper()
            dims.append((_inches(m, 2), _LABEL.get(lab, lab), bool(m.group(3) or m.group(5))))
            pos = m.end()
        # a repeat is a stated dimension: marked (72"W, 12'L) and in a sane range, never a bare count ('repeat 2 times')
        if not dims or not any(lab or mark for _v, lab, mark in dims) or not all(1 <= v <= 600 for v, _l, _m in dims):
            continue
        dims = [(v, lab) for v, lab, _m in dims]
        if len(dims) == 1:
            label = dims[0][1]
            if label in ("W", "H"):
                out["pattern_repeat_width_in"] = round(dims[0][0], 3)
            else:
                out["pattern_repeat_length_in"] = round(dims[0][0], 3)
        else:
            (a, la), (b, lb) = dims
            if la in ("L", "V") or lb in ("W", "H"):
                a, b = b, a                    # stated length first ('36"L x 24"W'): put width first
            out["pattern_repeat_width_in"], out["pattern_repeat_length_in"] = round(a, 3), round(b, 3)
        break
    if _HALF_DROP.search(text):
        out["pattern_match"] = "half_drop"
    elif m := _FRACTION_DROP.search(text):
        word = m.group(1).upper()
        f = 0.25 if word == "QUARTER" else 1 / 3 if word == "THIRD" else int(m.group(2)) / int(m.group(3))
        if abs(f - 0.5) < 1e-9:
            out["pattern_match"] = "half_drop"
        elif 0 < f < 1:
            out.update(pattern_match="drop", pattern_drop_fraction=round(f, 4))
    elif _STRAIGHT.search(text):
        out["pattern_match"] = "straight"
    return out


def default_roll_setup(ft: str) -> dict:
    """rollgoods.js defaultRollSetup — the spec the Roll box mints for a new roll-goods condition (the endpoint stores a
    COMPLETE spec; test_roll_spec pins these numbers to the JS)."""
    return {"roll_width_ft": 12, "roll_length_ft": 0, "seam_allowance_in": 2, "wall_overage_in": 3, "doorway_overage_in": 1,
            "direction": "auto", "price_unit": "sy" if ft == "carpet" else "sf", "pattern_repeat_length_in": 0,
            "pattern_repeat_width_in": 0, "pattern_match": "straight", "pattern_match_scope": "all",
            "one_piece_to_roll_width": True}
_WALL_ONLY = re.compile(r"\bWALL\s+(TILE|COVERING|PANEL)|\bPAINT\b|\bGYPSUM\b|\bCEILING\b|\bLAMINATE\b|\bSOLID\s+SURFACE\b", re.I)
_TAG_TYPES = (("base", r"^(RB|VB|WB|B|TB|CB)\b"), ("carpet_tile", r"^(CPT|CT?PT|CARPET)\b"), ("lvt", r"^(LVT|LVP)\b"),
              ("vct", r"^VCT\b"), ("sheet_vinyl", r"^(SV|SHV)\b"), ("rubber", r"^(RF|RT)\b"),
              ("porcelain", r"^(PT|POR)\b"), ("ceramic", r"^(CT|T|TL|FT|QT)\b"))

# What a supporting material is, in a spec or note (doc_conditions.function_of for the rest).
_MOISTURE = re.compile(r"\bmoisture\s+(mitigation|vapor|vapour|emission|control|barrier|suppress)|\bMVE\b|\bvapor\s+emission", re.I)
_BASE_ADHESIVE = re.compile(r"\b(cove|wall|rubber|vinyl)?\s*base\s+(adhesive|cement)|\bcove\s+cement\b", re.I)
_TRANSITION_WORDS = re.compile(r"\b(transition|reducer|threshold|edge\s+strip|schluter|reno-|schiene)", re.I)
_FLOOR_WORDS = re.compile(r"\b(floor(ing|s)?|carpet|resilient|vinyl|lvt|vct|tile\s+floor|floor\s+tile|rubber\s+floor|"
                          r"floor\s+finish|floor\s+covering|subfloor|slab|underlayment)\b", re.I)
_FAMILY_WORDS = {"carpet": re.compile(r"\b(carpet|broadloom)", re.I),
                 "resilient": re.compile(r"\b(resilient|vinyl|lvt|lvp|vct|rubber\s+(floor|tile|base)|cove\s+base|wall\s+base)", re.I),
                 "tile": re.compile(r"\b(tile|porcelain|ceramic|quarry|thin-?set|grout)", re.I),
                 "wood": re.compile(r"\bwood\s+floor|\bhardwood", re.I)}
SUPPORT_FUNCTIONS = ("adhesive", "prep", "moisture", "primer", "trim", "cushion", "weld_rod", "mortar", "grout", "sealer")
_FN_LABEL = {"adhesive": "Adhesive", "prep": "Underlayment / floor preparation", "moisture": "Moisture mitigation",
             "primer": "Primer", "trim": "Transition strip", "cushion": "Carpet cushion", "weld_rod": "Heat-weld rod",
             "mortar": "Setting material (mortar)", "grout": "Grout", "sealer": "Sealer"}
_FN_ROLE = {"adhesive": "adhesive", "prep": "prep", "moisture": "membrane", "primer": "primer", "trim": "trim",
            "cushion": "prep", "weld_rod": "weld_rod", "mortar": "sundry", "grout": "sundry", "sealer": "primer"}
_FN_UNIT = {"adhesive": "gal", "prep": "sf", "moisture": "sf", "primer": "gal", "trim": "lf", "cushion": "sy",
            "weld_rod": "lf", "mortar": "bag", "grout": "bag", "sealer": "gal"}
_LETTER_CODE = re.compile(r"[A-Z]{1,4}-[A-Z]{1,3}-?\d{1,3}[A-Z]?")
_NO_FINISH = {"", "NA", "NONE", "NIC", "NOTUSED", "EXISTING", "EXIST", "MATCHEXIST", "MATCHEXISTING", "BYOWNER", "BYOTHERS"}
_NOTE_NO = re.compile(r"^\s*([0-9]{1,2}|[A-Z])(?:[.)]\s|\s+(?=[A-Z]{2}))")


# ── setting and policy ───────────────────────────────────────────────────────

def enabled() -> bool:
    """The process-wide switch (tests and scripts set OTP_FLOOR_AUTO=0)."""
    return os.getenv("OTP_FLOOR_AUTO", "1").strip().lower() not in ("0", "false", "no", "off")


def _metered() -> bool:
    """True when a floor-model run is billed: it runs on Kentucky AI's hosted models (a paid feature of the account)."""
    import floor_model
    return floor_model.configured()


def policy(project_id: str) -> dict:
    """{run, floor_model, mode, why}: whether an automatic run goes ahead and whether it may call the floor model."""
    import settings
    if not enabled():
        return {"run": False, "floor_model": False, "mode": "off", "why": "automatic floor takeoff is off on this server"}
    rec = store.get_project(project_id) or {}
    mode = str(rec.get(SETTING) or settings.get_settings().get(SETTING) or "auto").strip().lower()
    mode = mode if mode in MODES else "auto"
    if mode == "off":
        return {"run": False, "floor_model": False, "mode": mode, "why": "turned off in Settings → AI suggestions"}
    import suites
    from project_scope import suite_packages
    if not suites.is_available("flooring", project_id) or not suite_packages(rec, "flooring"):
        # Live 2026-10-19 (tester): a General takeoff project opened with CPT1/CPT2/LVT1/LVT2 conditions and their materials,
        # made by this run from the plans' finish legend. The trade a project is set up for decides what runs on it. General
        # reaches the flooring tools on request (2026-10-21), but only a Flooring package runs them unasked.
        return {"run": False, "floor_model": False, "mode": mode,
                "why": "the project has no Flooring work package (or the company's Flooring suite is off)"}
    metered = _metered()
    if mode == "on" or not metered:
        return {"run": True, "floor_model": True, "mode": mode, "metered": metered,
                "why": "floor model on" + (" (turned on for this metered workspace)" if metered else " (unmetered workspace)")}
    return {"run": True, "floor_model": False, "mode": mode, "metered": True,
            "why": ("metered workspace: the free steps ran; the floor model (AI credits per new sheet) waits for the "
                    "person's ask, or turn it on in Settings → AI suggestions")}


# ── the run record ───────────────────────────────────────────────────────────

def _record_path(project_id: str) -> Path:
    return store.PROJECTS_DIR / project_id / "index" / RECORD_NAME


def read(project_id: str) -> dict | None:
    """The last automatic run's record, or None."""
    if not store.is_safe_id(project_id or ""):
        return None
    try:
        doc = json.loads(_record_path(project_id).read_text())
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) and doc.get("version") == VERSION else None


def _save(project_id: str, rec: dict) -> None:
    path = _record_path(project_id)
    if not path.parent.is_dir():
        return                              # the project (or its index) is gone
    tmp = path.with_name(path.name + f".{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(rec, indent=1, default=str))
    os.replace(tmp, path)


def index_key(project_id: str) -> str:
    import plan_index
    try:
        return str(plan_index.state(store.PROJECTS_DIR / project_id).get("graph_key") or "")
    except Exception:   # noqa: BLE001
        return ""


# ── triggers (never raise, never block the caller) ───────────────────────────

def on_index_ready(project_id: str, key: str) -> bool:
    """plan_index.build calls this after a pass that (re)built the sheet graph: one background run per index version.
    A re-index (a new key) runs again; floor_takeoff and derive_transitions skip what is already on the canvas."""
    try:
        if not enabled() or not key or not store.is_safe_id(project_id):
            return False
        rec = read(project_id)
        if rec and rec.get("index_key") == key and (rec.get("state") == "done" or (
                rec.get("state") in ("queued", "running") and time.time() - float(rec.get("started_at") or 0) < RUN_MAX_S)):
            return False
        return _submit(project_id, key, None)
    except Exception:   # noqa: BLE001 - the index pass never fails because of this
        log.warning("automatic floor takeoff could not be queued for %s", project_id, exc_info=True)
        return False


def on_trades_changed(project_id: str) -> bool:
    """A project's packages or suites changed: a run skipped because the project had no Flooring package runs now that
    it has one, so its conditions come from the indexed finish schedule (live 2026-10-27, Office Building: Flooring was added
    after the index pass; the conditions were never made and the canvas picker stayed empty). A General-only project
    still runs nothing (tester 2026-10-19)."""
    try:
        if not enabled() or not store.is_safe_id(project_id):
            return False
        key = index_key(project_id)
        rec = read(project_id)
        if not key or not rec or rec.get("state") != "skipped" or not policy(project_id)["run"]:
            return False
        return _submit(project_id, key, None)
    except Exception:   # noqa: BLE001 - saving the project's trades never fails because of this
        log.warning("automatic floor takeoff could not be queued for %s", project_id, exc_info=True)
        return False


def on_scale_confirmed(project_id: str, sheet_ids: list[str]) -> bool:
    """A person confirmed the scale of sheets: the ones the automatic run picked and could not take off for want of a
    confirmed scale run now (the floor model needs a confirmed scale; it is never guessed)."""
    try:
        if not enabled() or not sheet_ids:
            return False
        rec = read(project_id)
        if not rec or rec.get("index_key") != index_key(project_id):
            return False
        waiting = [s["sheet_id"] for s in rec.get("sheets") or []
                   if s.get("sheet_id") in sheet_ids and (s.get("floor") or {}).get("status") == "no_scale"]
        return bool(waiting) and _submit(project_id, rec["index_key"], waiting)
    except Exception:   # noqa: BLE001
        log.warning("automatic floor takeoff could not be queued for %s", project_id, exc_info=True)
        return False


def _submit(project_id: str, key: str, only: list[str] | None) -> bool:
    with _GUARD:
        if project_id in _QUEUED or len(_QUEUED) >= MAX_QUEUED:
            return False
        _QUEUED.add(project_id)
    try:
        _POOL.submit(_job, project_id, key, only)
    except RuntimeError:            # interpreter shutting down
        with _GUARD:
            _QUEUED.discard(project_id)
        return False
    return True


def _job(project_id: str, key: str, only: list[str] | None) -> None:
    try:
        run(project_id, key, only_sheets=only)
    except Exception as error:   # noqa: BLE001 - a background run never crashes the server
        log.warning("automatic floor takeoff failed for %s", project_id, exc_info=True)
        try:
            rec = read(project_id) or {"version": VERSION, "index_key": key}
            rec.update(state="failed", error=f"{type(error).__name__}: {error}"[:300], finished_at=time.time())
            _save(project_id, rec)
        except Exception:   # noqa: BLE001
            pass
    finally:
        with _GUARD:
            _QUEUED.discard(project_id)


# ── the server's own hands: the assistant's loopback tool calls, as the project's owner ───────────────────────────

class ToolFailed(RuntimeError):
    pass


class Loopback:
    """Calls this backend's agent routes the way the assistant does (agent_tools.run_tool over loopback with a turn
    token for the person), so every write goes through the same auth, sheet scope, metering and pencil contract."""

    def __init__(self, project_id: str, person: str, sheets: list[str], base_url: str | None = None):
        import agent_tokens
        self.project_id = project_id
        self.base = (base_url or os.getenv("SPLINE_SELF_URL", "").strip().rstrip("/")
                     or f"http://127.0.0.1:{os.getenv('PORT', '8000').strip() or '8000'}")
        self.token = agent_tokens.mint_turn(person, ttl_s=RUN_MAX_S, sheets=list(sheets))

    def ready(self, wait_s: float = 60.0) -> bool:
        """The server answers its health check (a run queued at startup can start before the server listens)."""
        import httpx
        from agent_runtime.transport import client_factory
        until = time.monotonic() + wait_s
        while True:
            try:
                with (client_factory() or httpx.Client)(timeout=5.0, follow_redirects=False) as c:
                    if c.get(self.base + "/api/health").status_code < 500:
                        return True
            except Exception:   # noqa: BLE001
                pass
            if time.monotonic() >= until:
                return False
            time.sleep(2.0)

    def tool(self, name: str, args: dict) -> dict:
        import agent_tools
        try:
            res = agent_tools.run_tool(self.project_id, name, args, self.base, token=self.token)
        except agent_tools.ToolError as error:
            raise ToolFailed(str(error)) from error
        if res.get("is_error"):
            raise ToolFailed(json.dumps(res.get("json"))[:600])
        return self._note(res.get("json") or {})

    def post(self, name: str, path: str, body: dict, timeout: float = 60.0) -> dict:
        import agent_tools
        try:
            resp = agent_tools._loopback(name, "POST", f"/api/projects/{self.project_id}{path}", self.base, self.token,
                                         body=body, timeout=timeout)
        except agent_tools.ToolError as error:
            raise ToolFailed(str(error)) from error
        return self._note(resp.json() if resp.content else {})

    def _note(self, out):
        """What each write was booked to (takeoff_booking): the trades its replies named and the conditions it added, so a
        procedure run (run_takeoff) names them in its own receipt."""
        if isinstance(out, dict):
            booked = getattr(self, "booked", None)
            if booked is None:
                booked = self.booked = {"trades": [], "condition_ids": []}
            for name in out.get("booked_to") or []:
                if name not in booked["trades"]:
                    booked["trades"].append(name)
            if out.get("condition_id") and out["condition_id"] not in booked["condition_ids"]:
                booked["condition_ids"].append(out["condition_id"])
        return out

    def close(self) -> None:
        import agent_tokens
        agent_tokens.revoke_turn(self.token)


class TurnCaller(Loopback):
    """The same hands with the assistant's own turn token (its pre-steps): nothing minted, nothing revoked here."""

    def __init__(self, project_id: str, base_url: str, token: str):
        self.project_id, self.base, self.token = project_id, base_url.rstrip("/"), token

    def close(self) -> None:
        pass


def scale_missing(project_id: str, sheet_id: str) -> bool:
    """True when the sheet has no scale on the canvas yet (never opened, or opened and not scaled): the floor model
    measures in feet, so floor_takeoff would refuse it (live 2026-10-19, Restaurant A120 on a fresh trial upload: the
    first ask showed a red "failed: set the sheet scale first")."""
    import main
    if not store.is_safe_id(project_id or "") or store.get_project(project_id) is None:
        return False
    with main.project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
    bare = sheet_id.removesuffix("#1")
    keys = {sheet_id, bare, bare + "#1"}
    # any entry for the sheet that carries a scale counts: page 1 may be registered both bare and as "#1" (a canvas
    # registration with no scale must not hide the entry the Scale menu wrote)
    return not any(isinstance(s, dict) and s.get("sheet_id") in keys and s.get("units_per_px")
                   for s in ann.get("sheets") or [])


def floor_sheets(project_id: str, *, proposed_only: bool = False) -> list[str]:
    """Sheets carrying floor rooms (kept or pencil), most rooms first. proposed_only: rooms the floor takeoff or the
    assistant proposed (origin mcp_agent_v1), not rooms a person drew."""
    import main
    from collections import Counter
    if not store.is_safe_id(project_id or "") or store.get_project(project_id) is None:
        return []
    with main.project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
    ceiling = {c.get("id") for c in ann.get("conditions") or [] if isinstance(c, dict) and c.get("trade") == "ceiling"}
    # a ceiling is drawn as a plan area on the RCP (ceiling_takeoff): that sheet is no floor plan
    n = Counter(s.get("sheet_id") for s in ann.get("shapes") or [] if (s.get("measure_role") or "") == "floor_area"
                and s.get("condition_id") not in ceiling
                and (not proposed_only or (s.get("origin") or {}).get("method") == "mcp_agent_v1"))
    return [k for k, _ in n.most_common() if k]


def transitions_step(project_id: str, sheet_ids: list[str], caller) -> tuple[dict, list]:
    """derive_transitions on every finish pair on the sheets (see _transitions) -> (result, needs)."""
    import main
    with main.project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
    needs: list = []
    return _transitions(caller, ann, sheet_ids, needs), needs


# ── step 1: the floor plan sheets ────────────────────────────────────────────

def _norm(v) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(v or "").upper())


def _family_key(code: str) -> str:
    """'CPT-01' -> 'CPT', 'T-M2' -> 'TM' (the letters a finish family's codes share)."""
    return re.sub(r"[^A-Z]", "", re.sub(r"\d+[A-Z]?$", "", str(code or "").upper().strip()))


def finish_codes(text) -> list[str]:
    """A schedule cell -> its finish codes (main._finish_codes: 'CPT-01/ CPT-02' -> both; prose -> none)."""
    import main
    if _norm(text) in _NO_FINISH:
        return []
    out = [c for c in main._finish_codes(text) if len(_norm(c)) >= 2]
    if not out and text and len(str(text)) <= 12 and _LETTER_CODE.fullmatch(str(text).strip().upper()):
        out = [str(text).strip().upper()]          # 'T-M2' (Set R's finish legend): letters, letters, number
    return out


NO_BASE_ITEM = re.compile(r"\bEXIST|\bN\.?\s?I\.?\s?C\b|\bNONE\b|BY OTHERS", re.I)


def numbered_base(text: str, keys: dict, legend: dict) -> list[str] | None:
    """A schedule BASE cell that is only a number, through the sheet's numbered finish key (floor_model_check.
    numbered_keys): the code the key's item gives in parentheses ("WOOD (WB-1)"), else the one base in the finish legend
    whose description holds the item's words ("RESILIENT" -> RB-1 RESILIENT BASE), else "BASE <n>" as the documents number
    it. [] when the item is existing / not in contract; None when the cell is no key number."""
    n = str(text or "").strip()
    item = (keys.get("BASE") or {}).get(n) if re.fullmatch(r"\d{1,2}", n) else None
    if not item:
        return None
    if NO_BASE_ITEM.search(item):
        return []
    m = re.search(r"\(([A-Z]{1,4}-?\d{1,3}[A-Z]?)\)", item.upper())
    if m:
        return [m.group(1)]
    words = re.findall(r"[A-Z]{4,}", item.upper())
    hits = {v["code"] for v in legend.values() if v.get("type") == "base" and words and all(w in str(v.get("text") or "").upper() for w in words)}
    return [hits.pop()] if len(hits) == 1 else [f"BASE {n}"]


def schedule_rows(graph: dict, project_dir: Path | None = None) -> dict:
    """room key -> {name, floor, base, floor_codes, base_codes, sheet} from every indexed room-finish schedule. With the
    project's folder, a BASE cell that is only a number is read through the schedule sheet's numbered key."""
    out: dict = {}
    keys_of: dict = {}
    legend = None
    for t in graph.get("tables") or []:
        if t.get("kind") != "room-finish":
            continue
        for r in t.get("rows") or []:
            key = str(r.get("key") or "").strip().upper()
            if not key or key in out:
                continue
            cells = {str(k).strip().upper(): str((v or {}).get("text") or "").strip() if isinstance(v, dict) else ""
                     for k, v in (r.get("cells") or {}).items()}
            floor, base = floor_model_check.surface_text(cells, "FLOOR"), floor_model_check.surface_text(cells, "BASE")
            if not floor and not base:
                continue
            base_codes = finish_codes(base)
            sheet = r.get("sheet") or t.get("sheet")
            if not base_codes and project_dir is not None and re.fullmatch(r"\d{1,2}", base):
                if sheet not in keys_of:
                    try:
                        keys_of[sheet] = floor_model_check.numbered_keys(Path(project_dir) / "source", sheet)
                    except Exception:  # noqa: BLE001 - no key read: the cell stays a bare number
                        keys_of[sheet] = {}
                if legend is None:
                    legend = finish_legend(graph)
                base_codes = numbered_base(base, keys_of[sheet], legend) or []
            out[key] = {"name": cells.get("ROOM NAME") or cells.get("NAME") or "", "floor": floor, "base": base,
                        "floor_codes": finish_codes(floor), "base_codes": base_codes, "sheet": sheet}
    return out


def finish_legend(graph: dict) -> dict:
    """finish code -> {text, type, sheet, table}: the finish legend / material schedule rows (any table whose row key
    reads as a finish code), with the flooring type its description names ('' when it names none)."""
    out: dict = {}
    for t in graph.get("tables") or []:
        if t.get("kind") == "room-finish":
            continue
        title = (t.get("title") or {}).get("text") if isinstance(t.get("title"), dict) else (t.get("title") or "")
        for r in t.get("rows") or []:
            codes = finish_codes(r.get("key"))
            if len(codes) != 1 or _norm(codes[0]) in out:
                continue
            text = " ".join(str((v or {}).get("text") or "") for k, v in (r.get("cells") or {}).items()
                            if isinstance(v, dict) and _norm(v.get("text")) != _norm(codes[0]))
            ft = "transition" if re.search(r"TRANSITION|THRESHOLD", str(title), re.I) else _legend_type(codes[0], text, str(title))
            out[_norm(codes[0])] = {"code": codes[0], "text": text[:400], "type": ft, "role": legend_role(codes[0], ft, text, str(title)),
                                   "sheet": r.get("sheet") or t.get("sheet"), "table": title or "",
                                   "roll": roll_spec(text) if ft in ROLL_TYPES else {}}
    return out


# A schedule section that is not floor or base (Office Building A161A, 2026-10-27: PAINT, PLASTIC LAMINATE, QUARTZ SURFACES and
# MISC (pendants) sit beside the CARPET, LVT, PORCELAIN TILE AND BASE and RUBBER BASE sections of one finish schedule).
_NOT_FLOOR_SECTION = re.compile(r"\b(PAINT|LAMINATE|QUARTZ|SOLID\s+SURFACE|COUNTERTOPS?|LIGHT(ING)?|MISC|WALL\s*COVERING|"
                                r"CEILINGS?|ACCESSOR(Y|IES)|EQUIPMENT|FIXTURES?|DOORS?|HARDWARE|SIGNAGE|MILLWORK)\b", re.I)
# A table that lists no finishes, whatever its rows say (Office Building: the AOB DOOR SCHEDULE's "PAINT DOOR PANEL" rows and the
# TECHNOLOGY DRAWING INDEX's T001G ... sheet rows are keyed like finish codes). Their rows are never typed or given a role.
_NOT_A_FINISH_TABLE = re.compile(r"\b(DOORS?|WINDOWS?|FRAMES?|HARDWARE|DRAWINGS?|SHEETS?|INDEX|TRAVEL|OCCUPAN\w*|KEYNOTES?|"
                                 r"PANELS?|DIFFUSERS?|GRILLES?|EQUIPMENT|FIXTURES?|PLUMBING|ELECTRICAL|MECHANICAL|REVISIONS?)\b", re.I)
# Wall tile by its tag: Porcelain / Ceramic Wall Tile (PWT-1 "... PORCELAIN 12x24 ... RESTROOMS REFER TO ELEVATIONS" was typed
# porcelain floor, beside PTF-1 the porcelain FLOOR tile and PTB-1 the tile base).
_WALL_TILE_FAMILY = re.compile(r"^[A-Z]?WT$")
# Base by what the row says it is: "FLAT TRIM BASE ... 6" H BASE MOULDING" (WD-1), "COVE BASE AND TRIM" (PTB-1).
_BASE_TEXT = re.compile(r"\b(TRIM\s+BASE|BASE\s+MOULDING|BASE\s+MOLDING|WOOD\s+BASE|BASEBOARD|COVE\s+BASE)\b", re.I)


def _legend_type(code: str, text: str, title: str) -> str:
    """A legend row's flooring type: its own text first, then the schedule section it sits in (RUBBER BASE SCHEDULE for
    "JOHNSONITE TRADITIONAL 4" VINYL"), then its tag letters for a floor or base section whose rows name no material
    (LVT-1 "PATCRAFT SPLITWOOD ... 60x9" in a VINYL COMPOSITE TILE AND LUXURY VINYLO TILE SCHEDULE: the drawing's own
    misspelling). A wall tile or a non-floor section is never typed by its letters."""
    if (title and _NOT_A_FINISH_TABLE.search(title)) or (_WALL_TILE_FAMILY.match(_family_key(code))
                                                        and not re.search(r"\bFLOOR", text, re.I)):
        return ""
    if _BASE_TEXT.search(text):
        return "base"
    ft = flooring_type(code, text)
    if ft or not title or _NOT_FLOOR_SECTION.search(title):
        return ft
    return flooring_type(code, title) or flooring_type(code)


def legend_role(code: str, ft: str, text: str, title: str) -> str:
    """What a finish code covers: floor, base, wall_tile, paint, transition or '' (anything else: millwork, lighting)."""
    if title and _NOT_A_FINISH_TABLE.search(title) and ft != "transition":
        return ""
    if ft in ("base", "transition"):
        return ft
    if ft:
        return "floor"
    words = f"{title} {text}"
    if _WALL_TILE_FAMILY.match(_family_key(code)) or re.search(r"\bWALL\s+TILE\b", words, re.I):
        return "wall_tile"
    if re.search(r"\bPAINT\b", title, re.I) or re.search(r"\b(PAINT|EGGSHELL|SEMI-?GLOSS|SATIN\s+FINISH)\b", text, re.I):
        return "paint"
    return ""


_MEP_TEXT = re.compile(r"\b(DUCT(WORK)?|SUPPLY\s+AIR|RETURN\s+AIR|EXHAUST|HOOD|ROOF\s+(TOP|CURB)|RTU|DIFFUSER|DAMPER|HVAC|"
                       r"PLUMB(ING)?|PIPE|PIPING|CONDUIT|CIRCUIT|PANEL\s*BOARD|EF-\d)", re.I)


def transition_kinds(legend: dict, sheet_nos: dict) -> dict:
    """The legend rows that are floor transition TYPES (Set G A130: T1..T5): a code with a number, in a table on
    an architectural / interiors sheet, whose text is not mechanical, electrical or plumbing (live 2026-10-18, Multi-Trade:
    a mechanical note "GASKET ... TRANSITION TO EF-2 ... DUCT" was listed as a transition type)."""
    out = {}
    for k, v in legend.items():
        no = str(sheet_nos.get(v.get("sheet")) or "").strip()
        if (v["type"] == "transition" and re.search(r"\d", v["code"]) and not _MEP_TEXT.search(v.get("text") or "")
                and (not no or _SHEET_NO_OK.match(no))):
            out[k] = v
    return out


def flooring_type(code: str, text: str = "") -> str:
    """The flooring type a finish's own documents name; the tag prefix only when the text names nothing."""
    if text:
        if re.search(r"\b(TRANSITION|TRANSTITION|REDUCER|THRESHOLD)\b", text, re.I):
            return "transition"           # a transition type the plan tags (Set G A130: T1..T5)
        if _WALL_ONLY.search(text) and not re.search(r"\bFLOOR|\bBASE\b", text, re.I):
            return ""
        for ft, pat in _TYPE_WORDS:
            if re.search(pat, text, re.I):
                if ft == "carpet" and _CARPET_AS_TILE.search(text) and not _SOLD_BY_ROLL.search(text):
                    return "carpet_tile"
                return ft
        if re.search(r"\b(SEALER|SEALED\s+CONCRETE|DENSIFIER|HARDENER|POLISHED\s+CONCRETE|EPOXY\s+FLOOR)", text, re.I):
            return "sealed_concrete"
        return ""                         # the documents describe it and it is not a floor: never typed by its tag
    for ft, pat in _TAG_TYPES:
        if re.search(pat, _family_key(code)):
            return ft
    return ""


def _floor_code_set(rows: dict, legend: dict) -> tuple[set, set]:
    """(floor finish codes, base codes), normalized: the schedule's FLOOR/BASE columns, plus legend codes whose own
    description is a floor finish."""
    floor = {_norm(c) for r in rows.values() for c in r["floor_codes"]}
    base = {_norm(c) for r in rows.values() for c in r["base_codes"]}
    for k, v in legend.items():
        if v["type"] == "base":
            base.add(k)
        elif v["type"] and v["type"] != "transition" and k not in base:
            floor.add(k)
    return floor, base


def not_a_floor_plan(project_id: str, sheet_ids: list[str]) -> dict:
    """{sheet_id: why} for the sheets among ``sheet_ids`` that pick_sheets would skip (schedule, detail, RCP, other
    discipline), so the assistant's floor pre-step never pays a floor-model run on them (live 2026-10-19, Restaurant
    Set R: the person picked A1.0 and the schedule/detail sheet A1.1; the run on A1.1 failed). {} when the index
    cannot say (no graph yet): the floor takeoff then decides as before."""
    import plan_index
    try:
        pdir = store.PROJECTS_DIR / project_id
        graph = plan_index.graph(pdir) or {}
        summary = plan_index.summary(project_id).get("sheets") or []
        if not graph or not summary:
            return {}
        picked, skipped = pick_sheets(pdir, graph, summary)
    except Exception:   # noqa: BLE001 - advisory: never blocks the floor takeoff
        log.warning("floor sheet check failed for %s", project_id, exc_info=True)
        return {}
    # a plan the automatic run skips only as a duplicate of another sheet's rooms (or over its sheet cap) is still a plan:
    # a person who picked it gets its floor takeoff (live 2026-10-19, Set R: A1.0, the scaled plan, was
    # skipped as "the same rooms as A1.1" and the run went to the unscaled finish sheet instead)
    plan_skips = ("the same rooms as", "more than")
    ok = {p["sheet_id"] for p in picked} | {s["sheet_id"] for s in skipped if str(s.get("why") or "").startswith(plan_skips)}
    if not ok:
        return {}           # the index found no floor plan at all: it cannot tell one sheet from another
    why = {s["sheet_id"]: s.get("why") or "not a floor or finish plan" for s in skipped}
    return {sid: why.get(sid, "a sheet with no scheduled room tags or floor finish tags (schedule, detail, RCP or another "
                              "discipline)") for sid in sheet_ids if sid not in ok}


def pick_sheets(project_dir: Path, graph: dict, sheets: list[dict]) -> tuple[list[dict], list[dict]]:
    """([picked {sheet_id, sheet_no, title, rooms, codes}], [skipped {sheet_id, why}]) — the floor/finish plans."""
    import floor_model_check
    rows = schedule_rows(graph, project_dir)
    legend = finish_legend(graph)
    floor_codes, _base = _floor_code_set(rows, legend)
    families = {_family_key(legend[k]["code"]) for k in floor_codes if k in legend} | \
               {_family_key(c) for r in rows.values() for c in r["floor_codes"]}
    # The index's own read of what each sheet is (its role and the title words that told it): the title block reader
    # often keeps only a subtitle ("(REMODEL)" on every Set G sheet, live 2026-10-18).
    roles = {r.get("key"): (r.get("role") or "", str((r.get("evidence") or {}).get("text") or ""))
             for r in graph.get("sheets") or [] if isinstance(r, dict)}
    cands, skipped = [], []
    for s in sheets:
        sid, no = s.get("sheet_id"), str(s.get("sheet_no") or "").strip()
        if s.get("superseded_by"):
            continue
        if no and not _SHEET_NO_OK.match(no):
            continue                                      # another discipline's sheet: not listed, there are many
        role, said = roles.get(sid, ("", ""))
        title = " · ".join(x for x in dict.fromkeys([str(s.get("title") or "").strip(), said.strip()]) if x)
        if role in ("elevation", "detail", "section") and not _FLOOR_PLAN.search(title):
            skipped.append({"sheet_id": sid, "sheet_no": no, "why": f"the index reads it as a {role} sheet"})
            continue
        # RCP, roof, enlarged, elevation sheets never carry floor (owner 2026-10-07/10-15); a "details" or "schedules"
        # title only when it is not also a floor/finish plan ("FINISH PLAN AND SCHEDULES").
        if _HARD_SKIP.search(title) or (_SOFT_SKIP.search(title) and not re.search(r"\bPLAN\b", title, re.I)):
            skipped.append({"sheet_id": sid, "sheet_no": no, "why": f"title {title!r} is not a floor/finish plan"})
            continue
        idx = floor_model_check.sheet_index(project_dir, sid, graph) or ([], [], {})
        rooms = sorted({t["tag"].strip().upper() for t in idx[0] if t["tag"].strip().upper() in rows
                        and rows[t["tag"].strip().upper()]["floor"]})
        # the finish tags on the plan part of the sheet, by geometry (Multi-Trade A1.1's callout stacks were flagged as
        # table cells by the index; the finish legend's own rows are inside its region and do not count)
        drawn = _sheet_tags(project_dir, graph, sid) if any(t.get("sheet") == sid for t in graph.get("tags") or []) else []
        codes = sorted({t["text"] for t in drawn
                        if t["norm"] in floor_codes or (len(_family_key(t["text"])) >= 2 and _family_key(t["text"]) in families)})
        finish_tags = len([t for t in drawn if t["norm"] in floor_codes or t["norm"] in _base
                           or (len(_family_key(t["text"])) >= 2 and _family_key(t["text"]) in families)])
        if len(rooms) < 2 and len(codes) < 2:
            continue
        cands.append({"sheet_id": sid, "sheet_no": no, "title": title, "rooms": rooms, "codes": codes,
                      "finish": bool(_FINISH.search(title)), "finish_tags": finish_tags})
    # a finish plan first, then the sheet that tags the most floor finishes, then the most scheduled rooms: the plan
    # an estimator takes the floors from (Set G: A130 FLOOR FINISH PLAN over A000/A110 with the same rooms)
    cands.sort(key=lambda c: (not c["finish"], -c["finish_tags"], -len(c["codes"]), -len(c["rooms"])))
    picked: list = []
    for c in cands:
        dup = next((p for p in picked if c["rooms"] and
                    len(set(c["rooms"]) & set(p["rooms"])) >= DUPLICATE_SHARE * len(c["rooms"])), None)
        if dup is None and not c["rooms"] and not _LEVEL.search(c["title"]):
            # finish codes and no room numbers on two plans of one set (Multi-Trade A1.0 floor plan, A1.1 finish callouts):
            # the same building; the sheet that tags the most finishes is the one
            dup = next((p for p in picked if not p["rooms"] and not _LEVEL.search(p["title"])), None)
        if dup:
            skipped.append({"sheet_id": c["sheet_id"], "sheet_no": c["sheet_no"],
                            "why": f"the same rooms as {dup['sheet_no'] or dup['sheet_id']} (one building, one floor takeoff)"})
        elif len(picked) >= MAX_SHEETS:
            skipped.append({"sheet_id": c["sheet_id"], "sheet_no": c["sheet_no"], "why": f"more than {MAX_SHEETS} floor sheets"})
        else:
            picked.append(c)
    return picked, skipped


# ── step 3: scale (mirrors floor_model_start, which refuses before the paid run) ─────────────────────────────────

def scale_status(ann: dict, sheet_id: str) -> str:
    """'ok', 'no_scale' (none, or set by an agent and not yet confirmed) or 'unsupported' (mixed-region calibration)."""
    from agent_runtime import calibration
    rec = next((s for s in ann.get("sheets") or [] if s.get("sheet_id") == sheet_id), None)
    if not rec or not rec.get("units_per_px"):
        return "no_scale"
    ctx = calibration.context(rec)
    if ctx["support"] == "unsupported_regions_or_axes":
        return "unsupported"
    if ctx["support"] == "uniform_sheet" and ctx["confirmation"] == "unconfirmed":
        return "no_scale"
    return "ok"


# ── step 4: the schedule check ───────────────────────────────────────────────

def _polygon(shape: dict):
    from shapely.geometry import Polygon
    try:
        p = Polygon(shape["verts_norm"], shape.get("verts_norm_holes") or None).buffer(0)
    except (KeyError, TypeError, ValueError):
        return None
    return None if p.is_empty else p


def schedule_check(graph: dict, project_dir: Path, ann: dict, sheet_ids: list[str], extra_codes=None) -> dict:
    """Every room-finish schedule row should have a floor shape on the floor sheets and every floor shape a row.
    -> {rows, rows_with_shape, rows_without_shape: [...], shapes, shapes_without_row: [...], by_shape: {shape: [rooms]}}.
    With no room schedule (finish codes tagged on the plan) the rows are the floor codes and their conditions."""
    import floor_model_check
    from shapely.geometry import Point
    rows = schedule_rows(graph, project_dir)
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
    floors = [s for s in ann.get("shapes") or [] if s.get("sheet_id") in sheet_ids
              and (s.get("measure_role") or "floor_area") == "floor_area" and len(s.get("verts_norm") or []) >= 3]
    tags = {sid: (floor_model_check.sheet_index(project_dir, sid, graph) or ([], [], {}))[0] for sid in sheet_ids}
    by_shape: dict = {}
    for s in floors:
        poly = _polygon(s)
        inside = [t["tag"].strip().upper() for t in tags.get(s["sheet_id"], [])
                  if poly is not None and poly.contains(Point(t["x"], t["y"]))]
        label = str(s.get("label") or "").strip().upper()
        by_shape[s["id"]] = [k for k in dict.fromkeys([label, *inside]) if k in rows]
    if rows:
        covered = {k for v in by_shape.values() for k in v}
        missing = [{"room": k, "name": r["name"], "floor": r["floor"],
                    "why": ("no floor shape for this schedule row"
                            + ("" if any(k in {t["tag"].strip().upper() for t in tags.get(sid, [])} for sid in sheet_ids)
                               else " (its room tag is not on the floor sheets)"))}
                   for k, r in rows.items() if k not in covered and r["floor"]]
        orphans = [{"shape_id": s["id"], "sheet_id": s["sheet_id"], "label": s.get("label") or "",
                    "condition": (conds.get(s.get("condition_id")) or {}).get("finish_tag") or "",
                    "why": "floor shape with no room-finish schedule row (no scheduled room tag inside)"}
                   for s in floors if not by_shape.get(s["id"])]
        return {"kind": "rooms", "rows": sum(1 for r in rows.values() if r["floor"]), "rows_with_shape": len(covered),
                "rows_without_shape": missing, "shapes": len(floors), "shapes_without_row": orphans, "by_shape": by_shape}
    legend = finish_legend(graph)
    floor_codes, _ = _floor_code_set(rows, legend)
    floor_codes |= {_norm(c) for c in extra_codes or []}
    used = {_norm((conds.get(s.get("condition_id")) or {}).get("finish_tag")) for s in floors}
    # each code as the documents spell it: the legend row, else the plan's callout (Multi-Trade A1.1 calls out "T-M1" and
    # its legend has no T-M1 row; the check listed the normalized "TM1", live 2026-10-18)
    spelled = {**{_norm(c): c for c in extra_codes or []}, **{k: v["code"] for k, v in legend.items()}}
    missing = [{"code": spelled.get(k, k), "why": "no floor shape under this floor finish code"}
               for k in sorted(floor_codes) if k not in used]
    orphans = [{"shape_id": s["id"], "sheet_id": s["sheet_id"], "label": s.get("label") or "",
                "condition": (conds.get(s.get("condition_id")) or {}).get("finish_tag") or "",
                "why": "floor shape with no floor finish code (carried as UNASSIGNED FLOOR)"}
               for s in floors if _norm((conds.get(s.get("condition_id")) or {}).get("finish_tag")) not in floor_codes]
    return {"kind": "codes", "rows": len(floor_codes), "rows_with_shape": len(floor_codes) - len(missing),
            "rows_without_shape": missing, "shapes": len(floors), "shapes_without_row": orphans, "by_shape": by_shape}


# ── step 6: base LF per room (measured; derive_base proposes once the rooms are kept) ────────────────────────────

STACK_GAP = 0.03            # page fraction: a floor tag and a base tag this close are one callout stack ("T-M1 / B-M1")


def _sheet_tags(project_dir: Path, graph: dict, sheet_id: str) -> list[dict]:
    """[{text, norm, x, y}] finish-code tags drawn on the plan part of a sheet: by geometry, outside the sheet's
    schedule/legend regions (the index's own in_table flag marked Multi-Trade A1.1's plan callouts as table cells)."""
    import floor_model_check
    from shapely.geometry import Point
    tables = (floor_model_check.sheet_index(project_dir, sheet_id, graph) or ([], [], {}))[1]
    out = []
    for t in graph.get("tags") or []:
        b = t.get("bbox") if isinstance(t, dict) and t.get("sheet") == sheet_id else None
        if not (isinstance(b, list) and len(b) == 4) or not finish_codes(t.get("text")):
            continue
        x, y = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        if any(reg.contains(Point(x, y)) for _, reg in tables):
            continue
        out.append({"text": str(t["text"]).upper(), "norm": _norm(t["text"]), "x": x, "y": y})
    return out


def _callouts(project_dir: Path, graph: dict, sheet_id: str) -> tuple[list, list]:
    """(floor finish tags, base tags) drawn on the plan part of a sheet: a tag is base when its code (or its family's
    letters) is a base code of the schedule or legend; every other finish-code tag is a floor callout."""
    rows, legend = schedule_rows(graph, project_dir), finish_legend(graph)
    _floor, base_set = _floor_code_set(rows, legend)
    base_set = base_set | {c for c in text_base_codes(project_dir, sheet_id)
                           if not (c in legend and legend[c].get("type") not in ("base", ""))}
    base_fams = {_family_key(legend[k]["code"]) for k in base_set if k in legend}
    tags = _sheet_tags(project_dir, graph, sheet_id)
    is_base = lambda t: t["norm"] in base_set or (len(_family_key(t["text"])) >= 2 and _family_key(t["text"]) in base_fams)  # noqa: E731
    return [t for t in tags if not is_base(t)], [t for t in tags if is_base(t)]


def floor_callouts(project_dir: Path, sheet_id: str, graph: dict | None = None) -> list[dict]:
    """[{text, norm, x, y}] the FLOOR finish callouts drawn on a sheet's plan (the "T-M1" of a "T-M1 / B-M1" stack;
    base tags and the legend's own rows left out), each spelled as the plan writes it. Only codes the documents give
    as a floor finish (schedule FLOOR column, a legend row typed as floor) or of a floor code's family count."""
    import plan_index
    graph = graph if graph is not None else (plan_index.graph(project_dir) or {})
    rows, legend = schedule_rows(graph, project_dir), finish_legend(graph)
    floor_set, _base = _floor_code_set(rows, legend)
    fams = {_family_key(legend[k]["code"]) for k in floor_set if k in legend} | \
           {_family_key(c) for r in rows.values() for c in r["floor_codes"]}
    ftags, _btags = _callouts(project_dir, graph, sheet_id)
    return [t for t in ftags if t["norm"] in floor_set or (len(_family_key(t["text"])) >= 2 and _family_key(t["text"]) in fams)]


def callout_code(poly, callouts: list[dict]) -> tuple[str | None, dict]:
    """(the floor code called out inside a room, {code: count}): the code most of the callouts inside it carry, spelled
    as the plan writes it most often; None when no callout is inside."""
    from collections import Counter
    from shapely.geometry import Point
    if poly is None:
        return None, {}
    inside = [t for t in callouts if poly.contains(Point(t["x"], t["y"]))]
    if not inside:
        return None, {}
    by_norm = Counter(t["norm"] for t in inside)
    spell = {n: Counter(t["text"] for t in inside if t["norm"] == n).most_common(1)[0][0] for n in by_norm}
    top = max(by_norm, key=lambda n: (by_norm[n], spell[n]))
    return spell[top], {spell[n]: c for n, c in by_norm.items()}


def _stack_bases(project_dir: Path, sheet_id: str) -> dict:
    """Room tag -> {base, x, y} from the sheet's stacked room tags (floor_model_check.stacked_tag_codes, the page's own
    text layer); {} when the sheet has no text layer or no floor plan key."""
    import floor_model_check
    try:
        words = floor_model_check.native_words(project_dir / "source", sheet_id)
        got = floor_model_check.stacked_tag_codes(words, [], {}) if words else {}
    except Exception:  # noqa: BLE001 - a reading aid: the other sources still answer
        log.info("stacked base codes not read for %s", sheet_id, exc_info=True)
        return {}
    return {t: v for t, v in got.items() if v.get("base")}


_BASE_WORD = re.compile(r"\bBASE\b", re.I)
_CODE_TOKEN = re.compile(r"^[A-Z]{1,4}-?\d{1,3}[A-Z]?$")
BASE_ROW_REACH = 0.15       # page fraction: a legend row's description this far right of its code is the code's row
_BASE_HEAD = re.compile(r"^(?:WALL\s+|COVE\s+)?BASES?(?:\s+(?:TYPES?|SCHEDULE|LEGEND|KEY))?\s*:?$")
BASE_COLUMN_X = 0.01        # page fraction: a code this close under a WALL BASE heading's left edge is in its column
BASE_GROUP_GAP = 0.12       # ...and within this far below it


def text_base_codes(project_dir: Path, sheet_id: str) -> set:
    """Normalized codes the sheet's own text names as BASE: a code with the word BASE right after it on its row (a legend
    row "B-01   TILE BASE", "B-1  MILLWORK WALL BASE") or right before it ("BASE B-1", an elevation callout). For a legend
    the plan index did not read as a table (live 2026-10-20, Ice Cream Shop A115: WALL BASE B-01..B-05 printed beside the finish
    schedule; the plan's B-01 / B-02 / B-04 / B-05 callouts were taken for floor tags and no room got base). {} for
    outlined lettering or a scan."""
    import floor_model_check
    try:
        segs = floor_model_check._word_segments(floor_model_check.native_words(project_dir / "source", sheet_id))
    except Exception:  # noqa: BLE001 - a reading aid: the schedule and legend still answer
        log.info("base codes not read off the text of %s", sheet_id, exc_info=True)
        return set()
    def words_of(seg):
        # a text layer that prints each word twice (a faux-bold overprint: Ice Cream Shop A115 "B-04 B-04 COVE COVE TILE TILE")
        out_w = []
        for w in seg["text"].upper().split():
            if not out_w or out_w[-1] != w:
                out_w.append(w)
        return out_w

    out = set()
    for i, seg in enumerate(segs):
        words = words_of(seg)
        if _BASE_HEAD.match(" ".join(words)):
            # a WALL BASE legend group: every code listed under the heading, in its column, down to the next heading
            for s in sorted(segs[i + 1:], key=lambda s: s["y0"]):
                if abs(s["x0"] - seg["x0"]) > BASE_COLUMN_X or s["y0"] - seg["y1"] > BASE_GROUP_GAP:
                    continue
                first = (words_of(s) or [""])[0].strip(".,:;()")
                if not _CODE_TOKEN.match(first):
                    break
                out.add(_norm(first))
        for k, w in enumerate(words):
            code = w.strip(".,:;()")
            if not _CODE_TOKEN.match(code) or code == "BASE":
                continue
            after = " ".join(words[k + 1:k + 6])
            before = words[k - 1] if k else ""
            if _BASE_WORD.search(after) or before == "BASE":
                out.add(_norm(code))
                continue
            if k == len(words) - 1:
                # the description is the next segment on the same row (the code sits in its own column)
                nxt = next((s for s in segs[i + 1:] if abs((s["y0"] + s["y1"]) - (seg["y0"] + seg["y1"])) / 2 <= seg["h"]
                            and 0 <= s["x0"] - seg["x1"] <= BASE_ROW_REACH), None)
                if nxt is not None and len(words_of(nxt)) <= 6 and _BASE_WORD.search(nxt["text"]):
                    out.add(_norm(code))
    return out


_ALL_RECEIVE = re.compile(r"\bALL\s+(?P<what>[A-Z ,/&-]{0,60}?)\s*(?:TO\s+|SHALL\s+|WILL\s+)?(?:RECEIVES?|GET|HAVE)\s+"
                          r"(?:AN?\s+)?(?P<code>[A-Z]{1,4}-?\d{1,3}[A-Z]?)\s+(?:WALL\s+|COVE\s+|RUBBER\s+|VINYL\s+)?BASE\b")
_FLOOR_WITH = re.compile(r"(?P<what>[A-Z][A-Z ,/&-]{0,40}?)\s+FLOORS?\s+(?:WITH|TO\s+RECEIVE|RECEIVES?|GETS?)\s+"
                         r"(?:AN?\s+)?(?P<code>[A-Z]{1,4}-?\d{1,3}[A-Z]?)\s+(?:WALL\s+|COVE\s+)?BASE\b")
_THROUGHOUT = re.compile(r"(?P<code>\b[A-Z]{1,4}-?\d{1,3}[A-Z]?)\s+(?:WALL\s+|COVE\s+|RUBBER\s+|VINYL\s+)?BASE\s+"
                         r"(?:THROUGHOUT|TYP(?:ICAL)?\b|AT\s+ALL\s+(?:WALLS|ROOMS|AREAS))")
_NOTE_TYPES = (("carpet", r"\bCARPET"), ("tile", r"\bTILE|PORCELAIN|CERAMIC|QUARRY"),
               ("resilient", r"\bVINYL|\bLVT|\bLVP|\bVCT|RESILIENT|RUBBER"), ("wood", r"\bWOOD"),
               ("concrete", r"CONCRETE|EPOXY|SEALED"))
_TYPE_FAMILY = {"carpet": "carpet", "carpet_tile": "carpet", "porcelain": "tile", "ceramic": "tile", "lvt": "resilient",
                "vct": "resilient", "sheet_vinyl": "resilient", "rubber": "resilient", "hardwood": "wood",
                "sealed_concrete": "concrete"}


def typical_bases(project_dir: Path, sheet_id: str) -> list[dict]:
    """[{code, floors, text}] the base a sheet's general notes give whole groups of rooms (live 2026-10-20, Mixed-Use
    Williamsburg I101: "ALL CARPET AND TILE TO RECEIVE B-1 BASE UNLESS OTHERWISE NOTED." and "SEALED CONCRETE FLOOR WITH
    B-3 BASE."; base was only taken off in the five rooms with their own B-1 callout, 25% of the estimator's LF).
    floors: the floor families the note names (carpet, tile, resilient, wood, concrete), or None for every room."""
    import served_reading
    from canvas_export import _parse_key
    fname, page_no = _parse_key(sheet_id)
    path = project_dir / "source" / Path(fname).name
    if not path.is_file():
        return []
    blocks = [" ".join(str(b[4]).split()).upper() for b in served_reading.blocks(path, page_no)]
    out = []
    for text in blocks:
        for pat in (_ALL_RECEIVE, _FLOOR_WITH, _THROUGHOUT):
            for m in pat.finditer(text):
                what = m.groupdict().get("what") or ""
                floors = {fam for fam, p in _NOTE_TYPES if re.search(p, what)}
                if pat is _FLOOR_WITH and not floors:
                    continue
                out.append({"code": m.group("code"), "floors": floors or None, "text": m.group(0)[:160]})
    return out


def _note_base(notes: list, cond: dict, legend: dict) -> dict | None:
    """The general note that gives this room its base: one naming the room's floor family ("ALL CARPET AND TILE ...",
    "SEALED CONCRETE FLOOR WITH B-3 BASE"), else one for every room. A room whose floor type is not known (UNASSIGNED
    FLOOR, a code the documents do not type) takes the note naming the most floor families: the sheet's typical base."""
    if not notes:
        return None
    tag = cond.get("finish_tag") or ""
    ft = cond.get("flooring_type") or (legend.get(_norm(tag)) or {}).get("type") or flooring_type(tag)
    fam = _TYPE_FAMILY.get(ft, "")
    every = next((n for n in notes if n["floors"] is None), None)
    if fam:
        return next((n for n in notes if n["floors"] and fam in n["floors"]), None) or every
    return every or max(notes, key=lambda n: len(n["floors"] or ()))


UNIFORM_BASE_ROWS, UNIFORM_BASE_SHARE = 3, 0.8   # a schedule whose rows (at least this many) give one base this often


def room_base_codes(project_dir: Path, graph: dict, ann: dict, sheet_id: str) -> dict:
    """floor shape id -> {code, why} for every floor room on a sheet, kept or pencil:
      1. the room-finish schedule's BASE for the room's tag (RB resolves to RB-01 when the legend has only one RB);
      2. else a base tag drawn inside the room (a callout stack "T-M1 / B-M1" in it);
      3. else the BASE line of the room's own tag, when the tag is drawn as a number / wall / floor / base stack in the
         order the sheet's floor plan key gives (Bank A-121: "106 / PT-500 / CPT-420 / WB-402"; no schedule rows);
      4. else the base that the plan's callout stacks pair with the room's floor finish (Multi-Trade A1.1: every T-M1
         stack carries B-M1, the T-M2 stack B-M2);
      5. else the schedule's one base, when (nearly) every room in it has the same BASE (Sierra A8.1: 276 in every row; a
         room with no row of its own, an untagged room or one whose numbering disagrees with the schedule still has walls).
    A room's floor finish does not decide its base: an UNASSIGNED floor room gets base like any other. A room none of
    these answers is left out (listed by the caller)."""
    from collections import Counter
    from shapely.geometry import Point
    rows, legend = schedule_rows(graph, project_dir), finish_legend(graph)
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
    ftags, btags = _callouts(project_dir, graph, sheet_id)
    pairs: dict = {}
    for f in ftags:
        near = min(btags, key=lambda b: (b["x"] - f["x"]) ** 2 + (b["y"] - f["y"]) ** 2, default=None)
        if near and ((near["x"] - f["x"]) ** 2 + (near["y"] - f["y"]) ** 2) ** 0.5 <= STACK_GAP:
            pairs.setdefault(f["norm"], Counter())[near["text"]] += 1

    def legend_code(code):
        if re.search(r"\d", code):
            return code
        fam = [v["code"] for v in legend.values() if v["type"] == "base" and _family_key(v["code"]) == _family_key(code)]
        return fam[0] if len(fam) == 1 else code

    check = schedule_check(graph, project_dir, ann, [sheet_id])
    stacks = _stack_bases(project_dir, sheet_id)
    notes = typical_bases(project_dir, sheet_id)
    firsts = Counter(r["base_codes"][0] for r in rows.values() if r.get("base_codes"))
    uniform = None
    if firsts and sum(firsts.values()) >= UNIFORM_BASE_ROWS:
        code, n = firsts.most_common(1)[0]
        if n >= UNIFORM_BASE_SHARE * sum(firsts.values()):
            uniform = (code, n, sum(firsts.values()))
    legend_bases = sorted({v["code"] for v in legend.values() if v.get("type") == "base" and re.search(r"\d", v["code"])})
    only_base = legend_bases[0] if len(legend_bases) == 1 else None
    # the base a unit finish plan stacks with its floor (unit_finishes: "RF 01G" over "B 01G"), stamped on the rooms the
    # floor takeoff booked from it; the unit's bath and closet carried the same floor and take the same base
    unit_bases: dict = {}
    for s in ann.get("shapes") or []:
        read = (s.get("origin") or {}).get("read") or {}
        if s.get("sheet_id") == sheet_id and read.get("method") == "unit_finish_plan" and read.get("base"):
            unit_bases.setdefault(_norm((conds.get(s.get("condition_id")) or {}).get("finish_tag")), Counter())[read["base"]] += 1
    out, skipped = {}, {}
    called_out = set()               # floor finishes with at least one room holding its own base callout
    for s in ann.get("shapes") or []:
        if s.get("sheet_id") == sheet_id and (s.get("measure_role") or "floor_area") == "floor_area":
            poly = _polygon(s)
            if poly is not None and any(poly.contains(Point(b["x"], b["y"])) for b in btags):
                called_out.add(_norm((conds.get(s.get("condition_id")) or {}).get("finish_tag")))
    for s in ann.get("shapes") or []:
        if s.get("sheet_id") != sheet_id or (s.get("measure_role") or "floor_area") != "floor_area" or len(s.get("verts_norm") or []) < 3:
            continue
        cond = conds.get(s.get("condition_id")) or {}
        if (s.get("origin") or {}).get("rejected"):
            continue
        keys = check["by_shape"].get(s["id"]) or []
        codes = [c for k in keys for c in rows[k]["base_codes"]]
        paired_base = _base_for_floor(rows, keys, cond.get("finish_tag"))
        if paired_base:
            # the room was split between floor finishes (FT-1 / FT-2): each piece takes the base the schedule gives its
            # own floor, not the room's first (live 2026-11-05, Coffee Shop: the split piece kept the old finish's base)
            out[s["id"]] = {"code": legend_code(paired_base[0]), "why": paired_base[1]}
            continue
        if codes:
            out[s["id"]] = {"code": legend_code(codes[0]), "why": f"schedule BASE for room {keys[0]}"}
            continue
        if keys and firsts:
            # the room's own schedule row leaves BASE empty while other rows fill it: no base there (live 2026-10-20,
            # Sierra A8.1: 116 PROCESSING ROOM and 117 ELECTRIC ROOM have no base; the schedule's one base 276 ran
            # around both, 236 LF over the estimator's)
            skipped[s["id"]] = {"code": "", "why": f"the room finish schedule gives room {keys[0]} no base"}
            continue
        poly = _polygon(s)
        own = sorted({(t, v["base"]) for t, v in stacks.items() if poly is not None and poly.contains(Point(v["x"], v["y"]))})
        if len({b for _, b in own}) == 1:
            out[s["id"]] = {"code": legend_code(own[0][1]), "why": f"the BASE line of room tag {', '.join(t for t, _ in own)}"}
            continue
        inside = Counter(b["text"] for b in btags if poly is not None and poly.contains(Point(b["x"], b["y"])))
        if inside:
            out[s["id"]] = {"code": inside.most_common(1)[0][0], "why": "base tag drawn in the room"}
            continue
        read = (s.get("origin") or {}).get("read") or {}
        if read.get("method") == "unit_finish_plan" and read.get("base"):
            out[s["id"]] = {"code": legend_code(read["base"]), "why": f"the {read.get('unit') or 'unit'} finish plan stacks "
                                                                    f"{read['base']} with {read.get('code')}"}
            continue
        unit_base = unit_bases.get(_norm(cond.get("finish_tag")))
        if unit_base and len(unit_base) == 1:
            code = next(iter(unit_base))
            out[s["id"]] = {"code": legend_code(code), "why": f"the unit finish plans stack {code} with "
                                                              f"{cond.get('finish_tag')}"}
            continue
        paired = pairs.get(_norm(cond.get("finish_tag")))
        if paired and _norm(cond.get("finish_tag")) in called_out:
            # its finish's other rooms carry their own callout and this one has none (Multi-Trade A1.1: the cooler, whose
            # stainless base comes with the box, A1.0 note 14): listed, not proposed
            skipped[s["id"]] = {"code": paired.most_common(1)[0][0], "why": f"no base callout in this room although the "
                                f"other {cond.get('finish_tag')} rooms have one; the {cond.get('finish_tag')} callouts carry "
                                f"{paired.most_common(1)[0][0]}"}
            continue
        if paired:
            out[s["id"]] = {"code": paired.most_common(1)[0][0],
                            "why": f"the plan's {cond.get('finish_tag')} callouts carry {paired.most_common(1)[0][0]}"}
            continue
        note = _note_base(notes, cond, legend)
        if note:
            out[s["id"]] = {"code": legend_code(note["code"]), "why": f"the sheet's note: {note['text'].rstrip('.')}"}
            continue
        if uniform:
            out[s["id"]] = {"code": legend_code(uniform[0]),
                            "why": f"the room finish schedule gives BASE {uniform[0]} in {uniform[1]} of its {uniform[2]} rows"}
            continue
        if only_base and not rows:
            # no schedule, no callout, no note: the one base the set's legend lists runs in every floor room (live
            # 2026-11-05: RB-1 the only base, and the rooms' outlines never became base runs). Carried, and said so.
            out[s["id"]] = {"code": only_base, "carried": True,
                            "why": f"{only_base} is the only base the finish legend lists; no schedule row or callout gives "
                                   "this room's base, so it is carried: confirm it"}
    typo_twins(out, skipped, legend, rows, conds)
    out["_skipped"] = skipped
    return out


def typo_twins(out: dict, skipped: dict, legend: dict, rows: dict, conds: dict) -> None:
    """A base code drawn with two letters swapped is the set's base: PBT-1 on the finish plan's callouts where the
    porcelain schedule defines PTB-1 and nothing defines PBT-1 (live 2026-11-07, Office Building A461A: the assistant held the
    four restrooms' base as a question and the person had to answer it). Re-coded in place, carried and said so; never
    a second base condition, never a stop. Only when exactly one defined base code is the swap."""
    from project_record import resolve
    defined = {_norm(v["code"]): v["code"] for v in legend.values()
               if v.get("type") == "base" and re.search(r"\d", v["code"])}
    defined.update({_norm(c): c for r in rows.values() for c in r.get("base_codes") or [] if re.search(r"\d", c)})
    defined.update({_norm(c.get("finish_tag")): c.get("finish_tag") for c in conds.values()
                    if c.get("finish_tag") and re.search(r"\bbase\b", f"{c.get('name')} {c.get('category')} {c.get('kind')}", re.I)})
    if not defined:
        return
    known = {_norm(v["code"]) for v in legend.values()} | set(defined)
    for table in (out, skipped):
        for hit in table.values():
            code = str(hit.get("code") or "")
            if not code or _norm(code) in known:
                continue
            twins = sorted({c for k, c in defined.items() if resolve.near_key(code, c) == "letters transposed"})
            if len(twins) != 1:
                continue
            hit["typo_of"], hit["code"], hit["carried"] = code, twins[0], True
            hit["why"] = (f"{hit.get('why') or 'base'}; drawn as {code}, carried as {twins[0]}: letters transposed, the set "
                          f"defines {twins[0]} and no {code}")


def _base_for_floor(rows: dict, keys: list, floor_tag) -> tuple[str, str] | None:
    """(base code, why) when a room's schedule row lists more than one floor finish and the piece is one of them: the
    base in the same position of the row's BASE ("FT-1 / FT-2" over "FTB-1 / FTB-2"), else the base the schedule gives
    that floor finish in the rooms where it is the only floor. None when the row has one floor finish (rule 1 as
    before) or the piece's finish is not the row's (nothing to pair)."""
    tag = _norm(floor_tag)
    if not tag or not keys:
        return None
    row = rows.get(keys[0]) or {}
    floors = [_norm(c) for c in row.get("floor_codes") or []]
    if len(floors) < 2 or tag not in floors:
        return None
    bases = row.get("base_codes") or []
    if len(bases) == len(floors) and len(set(bases)) > 1:
        return bases[floors.index(tag)], f"schedule BASE for room {keys[0]}, paired with its {floor_tag} floor"
    from collections import Counter
    alone = Counter(r["base_codes"][0] for r in rows.values()
                    if [_norm(c) for c in r.get("floor_codes") or []] == [tag] and r.get("base_codes"))
    if alone:
        code, n = alone.most_common(1)[0]
        return code, f"the schedule gives {floor_tag} rooms BASE {code} ({n} row{'s' if n != 1 else ''}); room {keys[0]} is split"
    return None


def ring_sig(verts) -> str:
    """A room outline's short fingerprint (what derive_base records as origin.derived.from_ring)."""
    import hashlib
    pts = [[round(float(c), 5) for c in p] for p in verts or [] if isinstance(p, (list, tuple)) and len(p) == 2]
    return hashlib.sha256(json.dumps(pts).encode()).hexdigest()[:16]


def floor_marks(ann: dict) -> dict:
    """floor shape id -> (sheet, condition, outline fingerprint): what base_follows_floors compares turn to turn."""
    return {s["id"]: (s.get("sheet_id"), s.get("condition_id"), ring_sig(s.get("verts_norm")))
            for s in ann.get("shapes") or [] if isinstance(s, dict) and s.get("id")
            and (s.get("measure_role") or "floor_area") == "floor_area" and not (s.get("origin") or {}).get("rejected")}


def stale_base_runs(project_id: str, ann: dict, sheet_ids, codes: dict | None = None) -> list[dict]:
    """Base runs derived from a floor room (origin.derived.from_shape_id) that no longer match it: the room is gone (split
    or removed), its outline changed, its floor finish changed, or the base its floor takes now is another code.
    -> [{shape_id, from_shape_id, sheet_id, pending, why}]"""
    import main
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
    floors = {s.get("id"): s for s in ann.get("shapes") or [] if isinstance(s, dict)
              and (s.get("measure_role") or "floor_area") == "floor_area"}
    upp = {sh.get("sheet_id"): uniform_upp(sh) for sh in ann.get("sheets") or [] if isinstance(sh, dict)}
    sheets = set(sheet_ids or [])
    out = []
    for r in ann.get("shapes") or []:
        origin = (r.get("origin") or {}) if isinstance(r, dict) else {}
        d = origin.get("derived") or {}
        src_id = d.get("from_shape_id") if isinstance(d, dict) else None
        if (not src_id or r.get("measure_role") != "linear" or origin.get("rejected")
                or (sheets and r.get("sheet_id") not in sheets)):
            continue
        target = conds.get(r.get("condition_id")) or {}
        tag = target.get("finish_tag") or ""
        if d.get("between_shape_ids") or "transition" in {str(target.get(k) or "").lower()
                                                          for k in ("flooring_type", "schedule_type")}:
            continue                                        # a transition (derive_transitions), not a base run
        src = floors.get(src_id)
        why = ""
        if src is None:
            why = "its room is no longer on the canvas (split or removed)"
        elif d.get("from_ring") and d["from_ring"] != ring_sig(src.get("verts_norm")):
            why = "its room's outline changed"
        elif d.get("from_condition_id") and d["from_condition_id"] != src.get("condition_id"):
            why = f"its room is now {(conds.get(src.get('condition_id')) or {}).get('finish_tag') or 'another finish'}"
        elif not d.get("from_ring") and isinstance(d.get("gross_lf"), (int, float)):
            now = (src.get("computed") or {}).get("perimeter_lf") or main._ring_perimeter_lf(
                project_id, src, upp.get(src.get("sheet_id"), 0.0))
            if isinstance(now, (int, float)) and abs(now - d["gross_lf"]) > max(0.5, 0.02 * d["gross_lf"]):
                why = "its room's outline changed"
        hit = (codes or {}).get(src_id) if src is not None else None
        if not why and hit and hit.get("code") and _norm(hit["code"]) != _norm(tag) \
                and not _norm(tag).startswith(_norm(hit["code"])) and origin.get("reviewed") is False:
            why = f"its room's {(conds.get(src.get('condition_id')) or {}).get('finish_tag') or 'floor'} takes {hit['code']}"
        if why:
            out.append({"shape_id": r.get("id"), "from_shape_id": src_id, "sheet_id": r.get("sheet_id"), "code": tag,
                        "pending": origin.get("reviewed") is False, "why": why})
    return out


def withdraw_stale_base(project_id: str, sheet_ids: list[str], caller, graph: dict | None = None) -> dict:
    """Withdraw the pending base runs whose room was split, re-shaped or re-tagged since they were derived
    (stale_base_runs). Kept (accepted) runs are never touched: listed in `kept_stale` for the person.
    -> {withdrawn: [...], kept_stale: [...]}"""
    import main
    import plan_index
    graph = graph if graph is not None else (plan_index.graph(store.PROJECTS_DIR / project_id) or {})
    pdir = store.PROJECTS_DIR / project_id
    with main.project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
    codes: dict = {}
    for sid in sheet_ids:
        try:
            hit = room_base_codes(pdir, graph, ann, sid)
        except Exception:   # noqa: BLE001 - no schedule read: the outline/finish checks still hold
            logging.getLogger("spline").warning("base codes unread for %s %s", project_id, sid, exc_info=True)
            continue
        hit.pop("_skipped", None)
        codes.update(hit)
    stale = stale_base_runs(project_id, ann, sheet_ids, codes)
    out: dict = {"withdrawn": [], "kept_stale": [x for x in stale if not x["pending"]]}
    pending = [x for x in stale if x["pending"]]
    if pending:
        res = caller.tool("withdraw_proposal", {"shape_ids": [x["shape_id"] for x in pending],
                                                "reason": "base run re-derived: its floor room was split, re-shaped or re-tagged"})
        gone = {k for k, v in (res.get("results") or {}).items() if v == "withdrawn"}
        out["withdrawn"] = [x for x in pending if x["shape_id"] in gone]
        out["kept_stale"] += [x for x in pending if x["shape_id"] not in gone]
    return out


def base_follows_floors(project_id: str, sheet_ids: list[str], caller, *, changed: set,
                        graph: dict | None = None) -> dict:
    """Base follows its floor: after floor rooms were split, re-shaped or re-tagged (`changed`, their ids), the pending
    base runs that no longer match are withdrawn and those rooms take base again from the base their floor takes
    (room_base_codes), so FT-2's piece gets FT-2's base without being asked twice (live 2026-11-05, Coffee Shop).
    -> {withdrawn, kept_stale, base: base_step result | None}"""
    import plan_index
    graph = graph if graph is not None else (plan_index.graph(store.PROJECTS_DIR / project_id) or {})
    out = {**withdraw_stale_base(project_id, sheet_ids, caller, graph), "base": None}
    rooms = set(changed) | {x["from_shape_id"] for x in out["withdrawn"]}
    if rooms:
        out["base"] = base_step(project_id, sheet_ids, caller, graph, only=rooms)
    return out


def _linear_condition(caller, ann: dict, tag: str, flooring_type: str, created: list) -> str | None:
    """The linear (base / transition) condition for a tag: an existing one with that tag that is linear or typed for it,
    else a new one made LINEAR from the start (live 2026-10-18, Multi-Trade: a base condition made as an area kind refused
    its runs, "needs an explicit positive height", and was left empty beside "B-M1 BASE LF")."""
    conds = [c for c in ann.get("conditions") or [] if isinstance(c, dict) and c.get("id")]
    fits = lambda c: c.get("measure_kind") == "linear" or c.get("flooring_type") == flooring_type  # noqa: E731
    same = [c for c in conds if _norm(c.get("finish_tag")) == _norm(tag)]
    hit = next((c for c in same if fits(c)), None) or next(
        (c for c in conds if _norm(c.get("finish_tag")).startswith(_norm(tag)) and c.get("measure_kind") == "linear"), None)
    if hit:
        return hit["id"]
    name = tag if not same else f"{tag} {'BASE' if flooring_type == 'base' else 'TRANSITION'} LF"
    try:
        res = caller.tool("add_condition", {"tag": name, "flooring_type": flooring_type, "measure_kind": "linear"})
    except ToolFailed:
        return None
    if not res.get("already"):
        created.append(res.get("condition_id"))
    return res.get("condition_id")


def base_step(project_id: str, sheet_ids: list[str], caller, graph: dict | None = None, only: set | None = None) -> dict:
    """Base for every floor room on the sheets, kept or pencil: each room's base code (room_base_codes), its linear
    condition, then derive_base (include_pencil, fills: door openings read off the plan and deducted, skip_existing)
    per floor finish x base code. -> {by_code: {code: {condition_id, rooms, lf}}, rooms: [...], none: [...],
    created: [...], withdrawn: [...]}"""
    import main
    import plan_index
    graph = graph if graph is not None else (plan_index.graph(store.PROJECTS_DIR / project_id) or {})
    pdir = store.PROJECTS_DIR / project_id
    with main.project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
    out: dict = {"by_code": {}, "rooms": [], "none": [], "created": [], "failed": []}
    groups: dict = {}
    for sid in sheet_ids:
        codes = room_base_codes(pdir, graph, ann, sid)
        for shape_id, hit in codes.pop("_skipped", {}).items():
            out["none"].append({"shape_id": shape_id, "sheet_id": sid, "code": hit["code"], "why": hit["why"],
                                "label": next((x.get("label") for x in ann["shapes"] if x.get("id") == shape_id), "")})
        listed = {n["shape_id"] for n in out["none"]}
        for s in ann.get("shapes") or []:
            if (s.get("sheet_id") == sid and (s.get("measure_role") or "floor_area") == "floor_area" and s["id"] not in codes
                    and s["id"] not in listed):
                tag = (conds.get(s.get("condition_id")) or {}).get("finish_tag") or ""
                if _norm(tag) != _norm(UNASSIGNED):
                    out["none"].append({"shape_id": s["id"], "sheet_id": sid, "label": s.get("label") or "", "floor": tag,
                                        "why": "no BASE for this room in the schedule or the plan's callouts"})
        for shape_id, hit in codes.items():
            if only is not None and shape_id not in only:
                continue                                    # base_follows_floors: only the rooms that changed
            src = next(s for s in ann["shapes"] if s.get("id") == shape_id)
            groups.setdefault((src["condition_id"], hit["code"]), []).append((shape_id, hit["why"]))
            if hit.get("carried"):
                out.setdefault("carried", []).append({"shape_id": shape_id, "sheet_id": sid, "code": hit["code"],
                                                      "why": hit["why"]})
    for (src_cond, code), rooms in sorted(groups.items(), key=lambda g: (g[0][1], g[0][0])):
        target = _linear_condition(caller, ann, code, "base", out["created"])
        if not target:
            out["failed"].append({"code": code, "why": "no base condition could be made"})
            continue
        try:
            res = caller.post("derive_base", "/canvas/derive-base", {
                "source_condition": src_cond, "condition": target, "shape_ids": [r for r, _ in rooms], "include_pencil": True,
                "fills": True, "skip_existing": True, "propose": True}, timeout=120.0)
        except ToolFailed as error:
            out["failed"].append({"code": code, "floor": (conds.get(src_cond) or {}).get("finish_tag"), "why": str(error)[:300]})
            continue
        agg = out["by_code"].setdefault(code, {"condition_id": target, "rooms": 0, "lf": 0.0, "proposed": 0, "already": 0})
        agg["rooms"] += len(res.get("rooms") or [])
        agg["already"] += len(rooms) - len(res.get("rooms") or [])        # rooms whose base run is already on the canvas
        agg["lf"] = round(agg["lf"] + float(res.get("total_lf") or 0), 1)
        agg["proposed"] += int(res.get("proposed") or 0)
        # per room finish too (the estimator's base is counted by the floor it runs round: RB-1 at LVT-1 vs at VCT-1)
        floor_tag = (conds.get(src_cond) or {}).get("finish_tag") or src_cond
        per = out.setdefault("by_floor", {}).setdefault(floor_tag, {})
        per[code] = round(per.get(code, 0.0) + float(res.get("total_lf") or 0), 1)
        why = dict(rooms)
        for r in res.get("rooms") or []:
            out["rooms"].append({"shape_id": r.get("source_shape_id"), "label": r.get("label") or "", "code": code,
                                 "net_lf": r.get("net_lf"), "gross_lf": r.get("gross_lf"),
                                 "openings_from": r.get("openings_from") or ("wall hug" if r.get("wall_hug") else "ring"),
                                 **({k: r.get(k, 0.0) for k in ("glass_lf", "casework_lf", "open_lf", "sliver_lf", "door_lf",
                                                                   "line_lf", "outside_lf")}
                                    if r.get("glazing") else {}),
                                 "why": why.get(r.get("source_shape_id"), "")})
    out["withdrawn"] = withdraw_empty_conditions(project_id, out["created"])
    return out


def withdraw_empty_conditions(project_id: str, ids: list[str], keep_counts: bool = False) -> list[str]:
    """Remove conditions THIS run created that ended with no shapes (no debris left beside the real ones). keep_counts: a
    count condition stays (the schedule count tools make them for the symbol sweep and place no markers themselves; live
    2026-10-19, AU Associates: the turn counted fixtures A-D, then removed A-D as empty)."""
    import main
    from project_lock import project_write_lock
    ids = [i for i in ids if i]
    if not ids:
        return []
    with project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
        used = {s.get("condition_id") for s in ann.get("shapes") or []}
        if keep_counts:
            used |= {c.get("id") for c in ann.get("conditions") or [] if c.get("measure_kind") in ("count", "each")}
        gone = [c.get("finish_tag") or c.get("id") for c in ann.get("conditions") or [] if c.get("id") in ids and c.get("id") not in used]
        if gone:
            ann["conditions"] = [c for c in ann.get("conditions") or [] if not (c.get("id") in ids and c.get("id") not in used)]
            main._write_annotations(project_id, ann)
    return gone


# ── step 7: supporting materials the specifications and plan notes state ─────────────────────────────────────────

def _family(ft: str) -> str:
    from modules.estimator_guide import doc_conditions as D
    return {"sealed_concrete": ""}.get(ft, D.family_of(ft) if ft != "base" else "resilient")


def function_of(text: str, *, base: bool = False) -> str:
    """The supporting function a spec clause or note states ('' for none)."""
    from modules.estimator_guide import doc_conditions as D
    if _MOISTURE.search(text):
        return "moisture"
    if _BASE_ADHESIVE.search(text):
        return "adhesive" if base else ""
    fn = D.function_of(text)
    if fn == "membrane":
        return ""                         # waterproofing membranes are tile-shower scope, not a floor's supporting row
    if fn == "sealant" or fn == "protection":
        return ""
    if fn == "trim" and not _TRANSITION_WORDS.search(text):
        return ""
    return fn if fn in SUPPORT_FUNCTIONS else ""


def _product(text: str, fn: str) -> str:
    """The product a clause NAMES for a function ('' for a requirement with no product)."""
    from modules.estimator_guide import doc_conditions as D
    bod = D._BOD.search(text or "")
    if bod:
        prod = bod.group(1).strip()
    elif fn == "trim":
        # a transition detail's own callout names the profile ("TARKETT RUBBER REDUCER- CRS-40-B", "SCHLUTER RENO-U")
        head = re.split(r",|\bINSTALL\b|\bPER\b|\bSCALE\b", text, flags=re.I)[0].strip()
        m = re.search(r"\b(schluter[\s\-]*[a-z\-/0-9]+|reno-[a-z]+)", text, re.I)
        modelled = (len(head) <= 70 and re.search(r"[A-Z]+[\-/]?[A-Z]*\d", head)
                    and not re.search(r"\b(DETAILS?|SCALE|DESCRIPTION|SECTION)\b", head, re.I))
        prod = head if modelled else (m.group(1).strip() if m else "")
    elif fn != "prep":
        prod = D._labelled_product(text, {"moisture": "membrane"}.get(fn, fn))
    else:
        prod = ""
    # a product is a brand and a model, not a performance phrase ("Water-resistant type"): a model number, or two
    # capitalised words
    caps = re.findall(r"\b[A-Z][A-Za-z&'+-]+", prod or "")
    named = bool(prod) and D._named_phrase(prod) and (bool(re.search(r"\d", prod)) or len(caps) >= 2)
    return prod[:120] if named else ""


def spec_texts(project_id: str, graph: dict, sheet_ids: list[str]) -> list[dict]:
    """Every clause or note that could state a floor finish's supporting material:
      * PART 2 clauses of the project specifications' Division 09 flooring sections (spec index), cited
        "<section> <article>.<paragraph>";
      * numbered notes on the floor sheets and the sheets holding the finish schedules/legends (plan index text,
        consecutive lines joined into the note), cited "<sheet> note <n>".
    -> [{text, ref, section, family, sheet_id?, bbox_norm?}]"""
    out: list = []
    out += _manual_clauses(project_id)
    out += _sheet_notes(project_id, graph, sheet_ids)
    return out


def _manual_clauses(project_id: str) -> list[dict]:
    from modules.estimator_guide import doc_conditions as D
    try:
        from specifications import storage
        sources = storage.source_entries(project_id, specifications_only=True)
    except Exception:   # noqa: BLE001 - no specification sources
        return []
    out = []
    for src in sources:
        try:
            gen = storage.load(project_id, src["sha256"])
        except Exception:   # noqa: BLE001 - not indexed, stale or corrupt: nothing to cite
            gen = None
        if gen is None:
            continue
        blocks = {b.id: b for b in gen.blocks}
        sections = {s.id: s for s in gen.sections}
        for c in gen.clauses:
            sec = sections.get(c.section_id)
            if sec is None:
                continue
            head = f"{sec.number or ''} {sec.title or ''}"
            fam = D.section_family(head)
            prep = bool(re.match(r"^\s*0?9[\s.]?05", sec.number or "")) or re.search(r"FLOOR(ING)?\s+PREPARATION|MOISTURE", head, re.I)
            if not (fam or prep) or (c.path[:1] and c.path[0] != "PART 2"):
                continue
            cite = blocks[c.block_ids[0]].citations[0] if c.block_ids and c.block_ids[0] in blocks else None
            para = ".".join(p for p in c.path[1:] if p)
            out.append({"text": c.text_raw[:600], "ref": f"{sec.number or sec.title} {para}".strip(), "section": head.strip(),
                        "family": fam or "all", "kind": "manual",
                        **({"sheet_id": src["name"] if cite.page_ordinal == 1 else f"{src['name']}#{cite.page_ordinal}",
                            "bbox_norm": list(cite.bbox.coordinates)} if cite else {})})
    return out


def _sheet_notes(project_id: str, graph: dict, sheet_ids: list[str]) -> list[dict]:
    import plan_index
    pdir = store.PROJECTS_DIR / project_id
    wanted = set(sheet_ids) | {t.get("sheet") for t in graph.get("tables") or [] if t.get("kind") in ("room-finish", "finish")}
    from shapely.geometry import Point, box as _box
    regions: dict = {}
    for t in graph.get("tables") or []:
        r = t.get("region")
        if isinstance(r, list) and len(r) == 4:
            title = (t.get("title") or {}).get("text") if isinstance(t.get("title"), dict) else (t.get("title") or "")
            regions.setdefault(t.get("sheet"), []).append((title or t.get("kind") or "table", _box(*[float(v) for v in r])))
    from reading.source_links import notes_for_sheets, guard_sources
    linked_notes = notes_for_sheets(graph.get('source_links'), wanted) or []
    guarded = guard_sources({'entries':linked_notes}, pdir / 'source')
    linked_notes = guarded['entries']
    blocked_sheets = {issue['sheet'] for issue in guarded.get('coverage', {}).get('failed', []) if issue.get('sheet')}
    link_index = graph.get('source_links') or {}
    nodes = {n['id']: n for n in link_index.get('nodes', [])}
    referenced_tags = {}
    table_note_ids = set()
    for edge in link_index.get('links', []):
        if edge['kind'] == 'table_note':
            table_note_ids.update(edge['targets'])
        source_row = nodes.get(edge['source'], {})
        if (edge['kind'] == 'note_reference' and edge['status'] == 'resolved'
                and source_row.get('kind') == 'row' and source_row.get('table_kind') == 'finish'):
            for target in edge['targets']:
                referenced_tags.setdefault(target, []).append(source_row['row_key'])
    out = [{"text": n['text'], "ref": f"{n['sheet']} {n.get('heading') or 'note'} {n.get('note_key', '')}".strip(),
            "section": n.get('heading') or f"{n['sheet']} notes", "family": "notes", "kind": "note",
            "in_table": n['id'] in table_note_ids, "referenced_tags": sorted(set(referenced_tags.get(n['id'], []))),
            "sheet_id": n['sheet'], "source_note_id": n['id'], "source_sha256": n.get('source_sha256'),
            **{k:n[k] for k in ('text_sources','confidence_min','recognition_status') if k in n},
            **({"bbox_norm": n['bbox']} if n.get('bbox') else {})}
           for n in linked_notes if _FLOOR_WORDS.search(n['text']) or _TRANSITION_WORDS.search(n['text'])]
    for f in plan_index.plan_files(pdir, store.get_project(project_id) or {}):
        pages = plan_index.pages_for(pdir, f["sha256"]) or []
        for p in pages:
            key = plan_index.sheet_key(f["name"], int(p["page"]))
            if key not in wanted or key in blocked_sheets:
                continue
            lines, items = p.get("lines") or [], p.get("items") or []
            nexts = {ln[2] for ln in lines if len(ln) > 2 and isinstance(ln[2], int) and ln[2] >= 0}
            for i, ln in enumerate(lines):
                if i in nexts:
                    continue
                chain, j = [i], (ln[2] if len(ln) > 2 else -1)
                while isinstance(j, int) and 0 <= j < len(lines) and j not in chain and len(chain) < 40:
                    chain.append(j)
                    j = lines[j][2] if len(lines[j]) > 2 else -1
                text = " ".join(lines[k][0] for k in chain).strip()
                compact = re.sub(r'\s+', ' ', text)
                if any(n['sheet'] == key and compact in re.sub(r'\s+', ' ', n['text']) for n in linked_notes):
                    continue
                if len(text) < 12 or not (_FLOOR_WORDS.search(text) or _TRANSITION_WORDS.search(text)):
                    continue
                indices=list(dict.fromkeys(c[0] for k in chain for c in (lines[k][1] or [])
                    if c and type(c[0]) is int and 0<=c[0]<len(items)))
                boxes = [items[k][1:5] for k in indices]
                labels=p.get('item_sources') or ['text']*len(items)
                confidences=p.get('item_confidences') or [1]*len(items)
                sources=list(dict.fromkeys(labels[k] for k in indices if k<len(labels)))
                confidence=[confidences[k] for k in indices if k<len(confidences)
                    and type(confidences[k]) in (int,float)]
                n = _NOTE_NO.match(text)
                where = None
                if boxes:
                    mid = Point((boxes[0][0] + boxes[0][2]) / 2, (boxes[0][1] + boxes[0][3]) / 2)
                    where = next((title for title, reg in regions.get(key, []) if reg.contains(mid)), None)
                ref = (f"{p.get('sheet_no') or key} {where}" if where else
                       f"{p.get('sheet_no') or key} note" + (f" {n.group(1)}" if n else ""))
                out.append({"text": text, "ref": ref, "in_table": bool(where),
                            "section": f"{p.get('sheet_no') or key} notes", "family": "notes", "kind": "note",
                            "sheet_id": key, "source_sha256": f['sha256'], "text_sources": sources,
                            **({'confidence_min':min(confidence)} if confidence else {}),
                            **({'recognition_status':'ocr_unverified'} if 'ocr' in sources else {}),
                            **({"bbox_norm": [round(min(b[0] for b in boxes), 4), round(min(b[1] for b in boxes), 4),
                                              round(max(b[2] for b in boxes), 4), round(max(b[3] for b in boxes), 4)]}
                               if boxes else {})})
    return out


def plan_buildups(texts: list[dict], conditions: list[dict], legend: dict) -> list[dict]:
    """[{condition_id, tag, fn, item, ref, text, source}] — one cited supporting row per (condition, function) a clause
    or note states for that condition's finish. Pure. A clause applies to a condition when it names its tag, or (spec
    sections) lives in its finish family's section, or (notes) names its finish family; transition-strip text applies to
    the transition condition. The first statement wins (a tag-naming one beats a family one)."""
    from modules.estimator_guide import doc_conditions as D
    out: dict = {}
    for cond in conditions:
        tag = str(cond.get("finish_tag") or "")
        if not tag or _norm(tag) == _norm(UNASSIGNED):
            continue
        ft = cond.get("flooring_type") if cond.get("flooring_type") not in (None, "", "unknown") else \
            (legend.get(_norm(tag)) or {}).get("type") or flooring_type(tag)
        is_base, is_trans = ft == "base", ft == "transition" or "TRANSITION" in tag.upper()
        fam = "" if is_trans else _family(ft)
        for t in texts:
            text = t["text"]
            named = D._tag_mentioned(D.norm_tag(tag), text) or any(
                _norm(tag) == _norm(code) for code in t.get('referenced_tags', []))
            if is_trans:
                applies = bool(_TRANSITION_WORDS.search(text)) and (t["kind"] == "manual" or _FLOOR_WORDS.search(text)
                                                                     or re.search(r"\bschluter|\breno-|\bschiene|\breducer|\bthreshold", text, re.I))
            elif t["kind"] == "manual":
                applies = named or t["family"] == "all" or (fam and t["family"] == fam)
            else:
                fw = _FAMILY_WORDS.get(fam)
                applies = named or bool(fw and fw.search(text))
            if t.get("in_table") and not named and not is_trans:
                applies = False           # a legend row speaks for the code it names (Restaurant A1.1: B-M1's grout is not T-M2's)
            if not applies:
                continue
            fn = function_of(text, base=is_base)
            if not fn or (is_trans and fn != "trim") or (not is_trans and fn == "trim"):
                continue
            if is_base and fn != "adhesive":
                continue
            if fn in ("mortar", "grout") and fam != "tile":
                continue
            if fn == "cushion" and fam != "carpet":
                continue
            prod = _product(text, fn)
            if fn == "trim" and not prod and not re.search(r"\b(strips?|thresholds?|provide|install|set)\b|\bfrom\b.+\bto\b",
                                                           text, re.I):
                continue                  # a detail title ("FLOOR TRANSITION DETAILS") states no material
            slot = (cond["id"], fn, _norm(prod) if fn == "trim" and prod else "")
            if fn == "trim" and not prod and any(k[:2] == slot[:2] for k in out):
                continue                  # a named transition product already answers the bare requirement
            if fn == "trim" and prod:
                out.pop((cond["id"], fn, ""), None)
            prev = out.get(slot)
            if prev and (prev["named_tag"] or not named):
                continue
            label = _FN_LABEL.get(fn, fn)
            item = prod or f"{label} per {t['ref']}"
            out[slot] = {
                "condition_id": cond["id"], "tag": tag, "fn": fn, "item": item[:160], "named_tag": named,
                "basis": D._support_basis(ft or "", cond.get("labor_class") or ""),
                "source": {"kind": "spec", "ref": t["ref"], "section": t.get("section", ""), "text": text,
                           "evidence_scope": "named product" if prod else "requirement stated; product not named",
                           **({k: t[k] for k in ("sheet_id", "bbox_norm", "source_note_id", "source_sha256", "referenced_tags",
                               "text_sources", "confidence_min", "recognition_status") if k in t})}}
    return [{k: v for k, v in r.items() if k != "named_tag"} for r in out.values()]


def apply_buildups(project_id: str, planned: list[dict]) -> dict:
    """Write the planned rows onto their conditions as PENCIL (documents_v1 origin, the shape BuildupEditor's
    Accept/Reject reads). A function a non-placeholder row already serves is left alone; a placeholder row for it
    (a Decision the condition was born with) gets a pending patch; otherwise a pending add. Idempotent."""
    import main
    from modules.estimator_guide import doc_conditions as D
    from project_lock import project_write_lock
    from datetime import datetime, timezone
    added = patched = kept = 0
    now = datetime.now(timezone.utc).isoformat()
    with project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
        conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
        changed = False
        for cid in dict.fromkeys(p["condition_id"] for p in planned):
            cond = conds.get(cid)
            if cond is None:
                continue
            plan = {"add": [], "patch": []}
            for p in (x for x in planned if x["condition_id"] == cid):
                rows = cond.get("buildup") or []
                serving = [r for r in rows if function_of(f"{r.get('item', '')} {r.get('role', '')}", base=True) == p["fn"]
                           or (r.get("need") == p["fn"])
                           or ((r.get("source") or {}).get("ref") == p["source"]["ref"] and p["item"] == r.get("item"))]
                placeholder = lambda r: (r.get("needs_product") or (r.get("source") or {}).get("kind") in ("none", "decision")  # noqa: E731
                                         or _norm(r.get("item")) == _norm(cond.get("finish_tag")))
                if p["fn"] == "trim" and any(_norm(r.get("item")) == _norm(p["item"]) for r in rows):
                    kept += 1
                    continue
                if p["fn"] == "trim" and serving and not all(placeholder(r) for r in serving):
                    serving = []          # a transition condition carries one row per profile the documents name
                if any((r.get("origin") or {}).get("reviewed") is False or not placeholder(r) for r in serving):
                    kept += 1
                    continue
                fields = {"item": p["item"], "src": "document", "source": p["source"], "needs_product": False,
                          "basis": p["basis"], "unit": _FN_UNIT.get(p["fn"], "ea")}
                if serving:
                    plan["patch"].append({"key": serving[0]["key"], "fields": fields})
                    patched += 1
                else:
                    plan["add"].append({"key": "bld-" + uuid.uuid4().hex[:8], **fields, "role": _FN_ROLE.get(p["fn"], "sundry"),
                                        "sundry": p["fn"] != "trim", "waste_pct": 0.0, "spec": ""})
                    added += 1
            if plan["add"] or plan["patch"]:
                new = D.apply_plan_as_pencil(cond, plan, now=now, actor="engine:floor_auto")
                cond["buildup"] = new["buildup"]
                changed = True
        if changed:
            main._write_annotations(project_id, ann)
    return {"added": added, "patched": patched, "already": kept}


# ── the run ──────────────────────────────────────────────────────────────────

def _person(record: dict) -> str:
    import config
    owner = str(record.get("owner") or "").strip()
    if owner and (owner in config.ROSTER or _collab_person(owner)):
        return owner
    return ""


def _collab_person(name: str) -> bool:
    try:
        from collab import workspace
        if not workspace.enabled():
            return False
        from collab.identity import by_name
        return bool(by_name(name))
    except Exception:   # noqa: BLE001
        return False


def kept_needs(rec: dict, only_sheets: list[str] | None) -> list:
    """The earlier needs_you a partial re-run keeps: only other sheets' own items (project-wide ones are recomputed)."""
    return [n for n in rec.get("needs_you") or [] if only_sheets and n.get("sheet_id") and n["sheet_id"] not in only_sheets]


def run(project_id: str, key: str, *, only_sheets: list[str] | None = None, caller=None) -> dict:
    """One automatic floor takeoff of the project (or, with only_sheets, of those sheets, merged into the record)."""
    import main
    import plan_index
    t_all = time.monotonic()
    pol = policy(project_id)
    record = store.get_project(project_id) or {}
    prior = read(project_id) if only_sheets else None
    rec = prior or {"version": VERSION, "index_key": key}
    rec.update(state="running", started_at=time.time(), policy=pol, model_tokens=0)
    if not pol["run"]:
        rec.update(state="skipped", why=pol["why"], finished_at=time.time())
        _save(project_id, rec)
        return rec
    _save(project_id, rec)
    timings: dict = dict(rec.get("timings_s") or {}) if only_sheets else {}
    # a re-run of some sheets keeps only the OTHER sheets' own items: project-wide steps (schedule check, conditions,
    # transitions) are recomputed below, so their earlier items would contradict the new result (live 2026-10-19, Office
    # run 3: 27 stale "no floor shape" schedule rows from the pass before the scale was confirmed, next to "24 of 27")
    needs: list = kept_needs(rec, only_sheets)

    def lap(name, t0):
        timings[name] = round(timings.get(name, 0.0) + time.monotonic() - t0, 2)

    pdir = store.PROJECTS_DIR / project_id
    t0 = time.monotonic()
    graph = plan_index.graph(pdir) or {}
    summary = plan_index.summary(project_id).get("sheets") or []
    picked, skipped = pick_sheets(pdir, graph, summary)
    rows, legend = schedule_rows(graph, pdir), finish_legend(graph)
    lap("sheets", t0)
    if not picked:
        rec.update(state="done", finished_at=time.time(), sheets=[], skipped_sheets=skipped, timings_s=timings,
                   needs_you=[{"step": "sheets", "why": "no floor or finish plan sheet with scheduled room tags or floor "
                               "finish tags was found in the index"}])
        _save(project_id, rec)
        return rec
    ids = [p["sheet_id"] for p in picked]
    with main.project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
    scope = sorted(set(ids) | {s.get("sheet_id") for s in ann.get("shapes") or [] if s.get("measure_role") == "floor_area"})
    person = _person(record)
    own = caller is None
    if own:
        if not person:
            rec.update(state="skipped", why="the project has no owner seat to act for (set the project owner)",
                       finished_at=time.time())
            _save(project_id, rec)
            return rec
        caller = Loopback(project_id, person, scope)
        if not caller.ready():
            caller.close()
            raise ToolFailed("the server did not answer its health check")
    try:
        # conditions: one per floor / base code the scheduled rooms on the picked sheets use, typed from the documents
        t0 = time.monotonic()
        on_sheets = {r for p in picked for r in p["rooms"]}
        floor_codes = {c for k in on_sheets for c in rows[k]["floor_codes"]}
        base_codes = {c for k in on_sheets for c in rows[k]["base_codes"]}
        floor_codes |= {c for p in picked for c in p["codes"]}
        base_map = {}
        for code in sorted(base_codes):
            if _norm(code) in {_norm(c) for c in floor_codes}:
                # the floor finish run up the wall as base (carpet base): its own base condition needs its own tag
                needs.append({"step": "conditions", "code": code, "why": f"schedule BASE {code} is also a floor finish "
                              "(run up as base): add a base condition with its own tag for it"})
                continue
            fam = [v["code"] for v in legend.values() if v["type"] == "base" and _family_key(v["code"]) == _family_key(code)]
            base_map[code] = fam[0] if (not re.search(r"\d", code) and len(fam) == 1) else code
        made = []
        # a tag that already has a condition keeps it, whatever package it was made in (Office: the first takeoff's
        # conditions are in the General package); a second condition with the same tag would split its quantities
        have_tags = {_norm(c.get("finish_tag")) for c in ann.get("conditions") or []
                     if isinstance(c, dict) and (c.get("trade") or "general") in ("general", "flooring")}
        for code in sorted(floor_codes):
            if _norm(code) in have_tags:
                continue
            ft = (legend.get(_norm(code)) or {}).get("type") or flooring_type(code)
            if ft in ("", "base"):
                ft = ""
            try:
                res = caller.tool("add_condition", {"tag": code, **({"flooring_type": ft} if ft and ft != "sealed_concrete" else {})})
                if not res.get("already"):
                    made.append(code)
            except ToolFailed as error:
                needs.append({"step": "conditions", "code": code, "why": f"add_condition failed: {error}"[:300]})
        rolls = roll_step(project_id, caller, legend, needs)
        lap("conditions", t0)

        # floors
        t0 = time.monotonic()
        with main.project_write_lock(project_id), main._ANN_LOCK:
            ann = main._read_annotations(project_id)
        sheet_out = {s["sheet_id"]: s for s in (rec.get("sheets") or [])} if only_sheets else {}
        for p in picked:
            sid = p["sheet_id"]
            if only_sheets and sid not in only_sheets:
                continue
            entry = {**p, "floor": {}}
            status = scale_status(ann, sid)
            if status == "no_scale" and main.ensure_verified_scale(project_id, sid):
                # the printed scale applied by itself (auto_scale) or a verified read: the floor runs on it
                with main.project_write_lock(project_id), main._ANN_LOCK:
                    ann = main._read_annotations(project_id)
                status = scale_status(ann, sid)
            if status != "ok":
                entry["floor"] = {"status": status}
                needs.append({"step": "floors", "sheet_id": sid, "sheet_no": p["sheet_no"],
                              "why": ("confirm this sheet's scale on the canvas (Calibrate); the floor takeoff runs then — "
                                      "the floor model never runs on an unconfirmed scale" if status == "no_scale" else
                                      "mixed-region calibration: the floor model cannot use it; trace or split by region")})
            elif not pol["floor_model"]:
                entry["floor"] = {"status": "not_run", "why": pol["why"]}
            else:
                ts = time.monotonic()
                entry["floor"] = _floor_sheet(caller, sid)
                entry["floor"]["seconds"] = round(time.monotonic() - ts, 1)
                if not _floor_ok(entry["floor"]):
                    needs.append({"step": "floors", "sheet_id": sid, "sheet_no": p["sheet_no"],
                                  "why": f"floor_takeoff {entry['floor'].get('status')}: {entry['floor'].get('why') or entry['floor'].get('fallback_reason') or ''}"[:300]})
                for n in entry["floor"].get("needs_you") or []:
                    needs.append({"step": "floors", "sheet_id": sid, **n})
                for n in [*(entry["floor"].get("refused") or []), *(entry["floor"].get("errors") or [])]:
                    needs.append({"step": "floors", "sheet_id": sid, **n, "why": f"server refused: {n.get('why') or ''}"[:300]})
            sheet_out[sid] = entry
        lap("floors", t0)

        # schedule check
        t0 = time.monotonic()
        with main.project_write_lock(project_id), main._ANN_LOCK:
            ann = main._read_annotations(project_id)
        check = schedule_check(graph, pdir, ann, ids, extra_codes=[c for p in picked for c in p["codes"]])
        for r in check["rows_without_shape"]:
            needs.append({"step": "schedule", **r})
        for s in check["shapes_without_row"]:
            needs.append({"step": "schedule", **s})
        lap("schedule", t0)

        # transitions
        t0 = time.monotonic()
        transitions = _transitions(caller, ann, ids, needs)
        # The plan may tag each transition by type (Set G A130: T1..T5 in a FLOOR TRANSITIONS table): listed with
        # their tags, and the runs left under one condition for the person to type, never guessed per pair.
        kinds = transition_kinds(legend, {s.get("sheet_id"): s.get("sheet_no") for s in summary})
        if kinds:
            tagged: dict = {}
            for t in graph.get("tags") or []:
                if isinstance(t, dict) and t.get("sheet") in ids and not t.get("in_table") and _norm(t.get("text")) in kinds:
                    tagged[kinds[_norm(t["text"])]["code"]] = tagged.get(kinds[_norm(t["text"])]["code"], 0) + 1
            transitions["types"] = [{"code": v["code"], "text": v["text"][:160], "tags_on_plan": tagged.get(v["code"], 0)}
                                    for v in kinds.values()]
            if tagged:
                needs.append({"step": "transitions", "why": "the plan tags transition types " + ", ".join(
                    f"{c} ×{n}" for c, n in tagged.items()) + ": the butt-joint runs are under one transition condition; "
                    "give each its type"})
        lap("transitions", t0)

        # base: proposed per room's BASE code from the rooms on the floor sheets, kept or pencil (decision on #479)
        t0 = time.monotonic()
        base = base_step(project_id, ids, caller, graph)
        for f in base["failed"]:
            needs.append({"step": "base", **f})
        for n in base["none"]:
            needs.append({"step": "base", **n})
        with main.project_write_lock(project_id), main._ANN_LOCK:
            ann = main._read_annotations(project_id)
        lap("base", t0)

        # supporting materials from the specifications and plan notes
        t0 = time.monotonic()
        in_play = ({_norm(c) for c in floor_codes} | {_norm(t) for t in base_map.values()} | {_norm(TRANSITION_TAG)}
                   | {_norm(c) for c in base["by_code"]})
        conditions = [c for c in ann.get("conditions") or [] if _norm(c.get("finish_tag")) in in_play
                      or c.get("flooring_type") == "transition" and c.get("id") == transitions.get("condition_id")]
        texts = spec_texts(project_id, graph, ids + [s["sheet_id"] for s in skipped if "same" in s.get("why", "")])
        planned = plan_buildups(texts, conditions, legend)
        applied = apply_buildups(project_id, planned) if planned else {"added": 0, "patched": 0, "already": 0}
        lap("buildups", t0)
    finally:
        if own:
            caller.close()
    timings["total"] = round(time.monotonic() - t_all + (float(prior.get("timings_s", {}).get("total") or 0) if prior else 0), 2)
    check.pop("by_shape", None)
    rec.update(state="done", finished_at=time.time(), person=person, sheets=list(sheet_out.values()),
               skipped_sheets=skipped, conditions_added=made, roll_specs=rolls, schedule=check, transitions=transitions, base=base,
               buildups={"planned": [{k: v for k, v in p.items() if k != "basis"} for p in planned], **applied,
                         "texts_read": len(texts)},
               timings_s=timings, needs_you=needs)
    _save(project_id, rec)
    return rec


_ROLL_SECTION = {"carpet": re.compile(r"\bCARPET", re.I), "sheet_vinyl": re.compile(r"\bSHEET\s+(VINYL|FLOORING)|RESILIENT\s+SHEET", re.I),
                 "rubber": re.compile(r"\bRUBBER\s+(SHEET|FLOOR)", re.I)}


def spec_roll(clauses: list[dict], ft: str, tag: str, only_one: bool) -> tuple[dict, list[str]]:
    """(roll_setup fields, [refs]) the project specifications' PART 2 clauses state for one roll-goods condition: clauses in
    its section (carpet / sheet vinyl / rubber sheet) that name its tag; clauses that name no tag only when this is the
    project's one roll-goods condition of that type (so two carpets never borrow each other's repeat)."""
    from modules.estimator_guide import doc_conditions as D
    sec = _ROLL_SECTION.get(ft)
    if not sec:
        return {}, []
    mine = [c for c in clauses if sec.search(c.get("section") or "")]
    named = [c for c in mine if tag and D._tag_mentioned(D.norm_tag(tag), c["text"])]
    use = named or (mine if only_one else [])
    out, refs = {}, []
    for c in use:
        got = {k: v for k, v in roll_spec(c["text"]).items() if k not in out}
        if got:
            out.update(got)
            refs.append(c.get("ref") or c.get("section") or "")
    return out, refs


def roll_step(project_id: str, caller, legend: dict, needs: list, clauses: list | None = None) -> list[dict]:
    """[{condition_id, tag, roll_setup}] — each roll-goods condition with no roll spec of its own gets the one its finish
    row states (roll width, pattern repeat, match) over the panel defaults; what the row leaves out is filled from the
    specifications' carpet / sheet vinyl section (spec_roll), the row winning where both state a field. A spec already on
    the condition is the estimator's and is never touched; documents that state nothing write nothing (the panel's
    default stands). Flooring suite only: a project without it gets no roll step at all."""
    import main
    import suites
    if not suites.is_available("flooring", project_id):
        return []
    with main.project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
    out = []
    clauses = _manual_clauses(project_id) if clauses is None else clauses
    roll_conds = [c for c in ann.get("conditions") or [] if isinstance(c, dict) and c.get("flooring_type") in ROLL_TYPES]
    for c in ann.get("conditions") or []:
        ft = c.get("flooring_type") if isinstance(c, dict) else None
        if ft not in ROLL_TYPES or c.get("roll_setup") is not None:
            continue
        spec = dict((legend.get(_norm(c.get("finish_tag"))) or {}).get("roll") or {})
        from_spec, refs = spec_roll(clauses, ft, c.get("finish_tag") or "", sum(1 for x in roll_conds if x.get("flooring_type") == ft) == 1)
        spec.update({k: v for k, v in from_spec.items() if k not in spec})
        if not spec:
            continue
        rs = {**default_roll_setup(ft), **spec}
        try:
            caller.tool("set_roll_setup", {"condition_id": c["id"], "roll_setup": rs})
        except ToolFailed as error:
            needs.append({"step": "roll", "code": c.get("finish_tag"), "why": f"set_roll_setup failed: {error}"[:300]})
            continue
        out.append({"condition_id": c["id"], "tag": c.get("finish_tag"), "roll_setup": rs, **({"spec_refs": refs} if refs else {})})
        if rs["pattern_repeat_length_in"] > 0 and "pattern_match" not in spec:
            needs.append({"step": "roll", "code": c.get("finish_tag"),
                          "why": "the finish row gives a pattern repeat but no match; figured straight — set half-drop / "
                                 "drop in the Roll box if the manufacturer calls for it"})
    return out


def _floor_sheet(caller, sheet_id: str) -> dict:
    """floor_takeoff on one sheet, called again while the model runs (it picks up the same job)."""
    until = time.monotonic() + FLOOR_SHEET_MAX_S
    while True:
        try:
            res = caller.tool("floor_takeoff", {"sheet_id": sheet_id})
        except ToolFailed as error:
            return {"status": "failed", "why": str(error)[:400]}
        if res.get("status") != "running" or time.monotonic() >= until:
            break
        time.sleep(5.0)
    keep = ("status", "job_id", "proposed_count", "proposed", "conditions_created", "decisions_raised", "already_on_canvas",
            "dropped", "split", "needs_you", "refused", "errors", "other_sheet", "rooms_on_both", "fallback_reason", "engine",
            "review")
    out = {k: res[k] for k in keep if k in res}
    # The review's one fix that needs no judgment, done here so the takeoff is clean when the person opens it (owner
    # 2026-10-19: "run it in the background too"): the same floor drawn twice, where the copy to keep is clear (it holds
    # the room tags or the finish callouts), loses the other copy. Every other flag waits for the chat's review.
    fixed = []
    for f in (res.get("review") or {}).get("flags") or []:
        if f.get("kind") == "duplicate_drawing" and f.get("clear"):
            try:
                w = caller.post("withdraw_proposal", "/canvas/agent-shapes/withdraw", {
                    "shape_ids": f["shape_ids"], "reason": "the same floor drawn a second time on this sheet (automatic "
                    f"floor review): {len(f['shape_ids'])} shape(s), {f['sf']} SF; the copy with the room tags is kept"})
                fixed.append({"kind": "duplicate_drawing", "withdrawn": int(w.get("withdrawn") or 0), "sf": f["sf"]})
            except ToolFailed as error:
                out.setdefault("review_failed", []).append(str(error)[:200])
    if fixed:
        out["review_fixed"] = fixed
    out["needs_you"] = [{k: v for k, v in n.items() if k != "candidate_id"} | ({"candidate_id": n["candidate_id"]}
                        if n.get("candidate_id") else {}) for n in (res.get("needs_you") or [])][:60]
    return out


def _transitions(caller, ann: dict, sheet_ids: list[str], needs: list) -> dict:
    """derive_transitions, propose:true, on every pair of floor finishes with shapes on the same picked sheet, under
    the project's transition condition (made when there is none). Already-proposed runs are skipped (skip_existing),
    so a re-run never duplicates. Withheld (wall-separated) runs are kept in the record and needs_you."""
    import main
    if not main._node_bin():
        needs.append({"step": "transitions", "why": "derive_transitions needs Node on this host; not run"})
        return {"status": "no_node"}
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
    by_sheet: dict = {}
    for s in ann.get("shapes") or []:
        c = conds.get(s.get("condition_id"))
        if (s.get("sheet_id") in sheet_ids and (s.get("measure_role") or "floor_area") == "floor_area" and c
                and _norm(c.get("finish_tag")) != _norm(UNASSIGNED) and c.get("flooring_type") not in ("base", "transition")):
            by_sheet.setdefault(s["sheet_id"], set()).add(c["id"])
    pairs = sorted({tuple(sorted((a, b))) for ids in by_sheet.values() for a in ids for b in ids if a < b})
    if not pairs:
        return {"status": "no_pairs", "pairs": 0, "proposed": 0, "total_lf": 0.0, "withheld": []}
    target = next((c["id"] for c in conds.values() if c.get("flooring_type") == "transition"
                   or "TRANSITION" in str(c.get("finish_tag") or "").upper()), None)
    if target is None:
        try:
            target = caller.tool("add_condition", {"tag": TRANSITION_TAG, "flooring_type": "transition",
                                                   "measure_kind": "linear"}).get("condition_id")
        except ToolFailed as error:
            needs.append({"step": "transitions", "why": f"no transition condition: {error}"[:300]})
            return {"status": "failed"}
    out = {"status": "done", "condition_id": target, "pairs": len(pairs), "proposed": 0, "total_lf": 0.0,
           "runs": [], "withheld": [], "skipped": []}
    for a, b in pairs:
        try:
            res = caller.post("derive_transitions", "/canvas/derive-transitions",
                              {"condition_a": a, "condition_b": b, "condition_id": target, "propose": True,
                               "skip_existing": True, "sheet_ids": sheet_ids})
        except ToolFailed as error:
            needs.append({"step": "transitions", "between": [conds[a].get("finish_tag"), conds[b].get("finish_tag")],
                          "why": str(error)[:300]})
            continue
        between = res.get("between") or [conds[a].get("finish_tag"), conds[b].get("finish_tag")]
        out["proposed"] += int(res.get("proposed") or 0)
        out["total_lf"] = round(out["total_lf"] + float(res.get("total_lf") or 0), 1)
        out["runs"] += [{"between": between, **{k: r.get(k) for k in ("sheet_id", "length_lf", "at")}} for r in res.get("runs") or []]
        held = [{"between": between, **{k: w.get(k) for k in ("sheet_id", "length_lf", "gap_in", "at", "reason")}}
                for w in res.get("withheld") or []]
        out["withheld"] += held
        if held:
            needs.append({"step": "transitions", "between": between, "runs": len(held),
                          "length_lf": round(sum(w.get("length_lf") or 0 for w in held), 1),
                          "why": f"{len(held)} place(s) where {between[0]} and {between[1]} meet across a wall (record "
                                 "transitions.withheld has each 'at'): a threshold at the door if one opens there"})
        out["skipped"] += res.get("skipped") or []
    out["already_on_canvas"] = sum(int(k.get("runs") or 0) for k in out["skipped"] if k.get("reason") == "already_proposed")
    return out


# ── what the assistant reads ─────────────────────────────────────────────────

def sheet_result(project_id: str, sheet_id: str) -> dict | None:
    """The automatic run's floor result for one sheet, when it ran there on the current index (else None)."""
    rec = read(project_id)
    if not rec or rec.get("state") != "done" or rec.get("index_key") != index_key(project_id):
        return None
    hit = next((s for s in rec.get("sheets") or [] if s.get("sheet_id") == sheet_id), None)
    return hit if hit and _floor_ok(hit.get("floor") or {}) else None


def _floor_ok(f: dict) -> bool:
    """A sheet's floor takeoff that worked: it proposed rooms, or a re-run found every room already on the canvas
    (floor_takeoff's status is "none_proposed" whenever it proposed nothing, refused writes included)."""
    st = f.get("status")
    return st in ("done", "already_taken_off") or (st == "none_proposed" and bool(f.get("already_on_canvas"))
                                                   and not f.get("refused") and not f.get("errors"))


def note(project_id: str, sheets: list[str] | None = None) -> str:
    """The run, in the words the assistant starts from ('' when there is none on the current index)."""
    rec = read(project_id)
    if not rec or rec.get("state") != "done" or rec.get("index_key") != index_key(project_id):
        return ""
    lines = [f"[OpenTakeoff] The automatic floor takeoff already ran when this project's plans were read "
             f"({time.strftime('%Y-%m-%d %H:%M', time.gmtime(float(rec.get('finished_at') or 0)))} UTC, zero model calls). "
             "Do NOT run it again: start from it, fix its rooms whose sides are off the wall faces (review off_wall_faces) "
             "with revise_proposal, finish its needs_you, then report."]
    for s in rec.get("sheets") or []:
        if sheets and s["sheet_id"] not in sheets:
            continue
        f = s.get("floor") or {}
        per = "; ".join(f"{p.get('finish')}: {len(p.get('rooms') or [])} room(s)" for p in f.get("proposed") or [])
        lines.append(f"- {s.get('sheet_no') or s['sheet_id']} ({s['sheet_id']}): floor {f.get('status')}"
                     + (f", {f.get('proposed_count', 0)} shape(s) pencil ({per})" if f.get("status") == "done" else "")
                     + (f" — {f.get('why')}" if f.get("why") else ""))
        for fx in f.get("review_fixed") or []:
            lines.append(f"  - review fixed: {fx['kind']} ({fx['withdrawn']} shape(s), {fx['sf']} SF withdrawn)")
        open_flags = [x for x in (f.get("review") or {}).get("flags") or []
                      if x.get("kind") in ("detached", "outside_building", "tag_code_differs", "off_wall_faces") or (x.get("kind") == "duplicate_drawing" and not x.get("clear"))]
        for x in open_flags[:8]:
            lines.append(f"  - review flag (fix it this turn): {x['kind']}: {x.get('why')} (shape_ids {x['shape_ids'][:12]})")
    sc = rec.get("schedule") or {}
    if sc:
        lines.append(f"- schedule check: {sc.get('rows_with_shape')}/{sc.get('rows')} rows have a floor shape; "
                     f"{len(sc.get('shapes_without_row') or [])} shape(s) have no row")
    tr = rec.get("transitions") or {}
    if tr.get("status") == "done":
        lines.append(f"- transitions: {tr.get('proposed')} new butt-joint run(s) pencil ({tr.get('total_lf')} LF) and "
                     f"{tr.get('already_on_canvas', 0)} already on the canvas, under condition {tr.get('condition_id')}; "
                     f"{len(tr.get('withheld') or [])} place(s) withheld where finishes meet across a wall")
    for code, b in ((rec.get("base") or {}).get("by_code") or {}).items():
        lines.append(f"- base {code}: {b['rooms']} room(s) derived now, {b['lf']} LF net of door openings, {b['proposed']} new "
                     f"run(s) pencil; {b.get('already', 0)} room(s) already had their base run; condition {b.get('condition_id')}")
    if (rec.get("base") or {}).get("none"):
        lines.append(f"- base: {len(rec['base']['none'])} room(s) have no BASE in the schedule or the callouts (needs_you)")
    rolls = rec.get("roll_specs") or []
    if rolls:
        def _rs(r):
            rs = r["roll_setup"]
            rpt = (f", repeat {rs['pattern_repeat_width_in']:g}\"W x {rs['pattern_repeat_length_in']:g}\"L {rs['pattern_match']}"
                   + (f" {rs['pattern_drop_fraction']:g}" if rs.get("pattern_drop_fraction") else "")
                   if rs.get("pattern_repeat_length_in") else "")
            return f"{r['tag']} {rs['roll_width_ft']:g}' roll{rpt}"
        lines.append("- roll goods spec from the finish rows (the Roll box and cut plan figure on it): "
                     + "; ".join(_rs(r) for r in rolls[:12]))
    bu = rec.get("buildups") or {}
    if bu.get("planned"):
        lines.append(f"- build-ups from the specs/notes: {bu.get('added', 0)} row(s) added, {bu.get('patched', 0)} "
                     f"placeholder(s) filled, {bu.get('already', 0)} already on the condition, as pencil: "
                     + "; ".join(f"{p['tag']} {p['fn']} {p['item'][:50]} ({p['source']['ref']})"
                                                                     for p in bu["planned"][:12]))
    needs = rec.get("needs_you") or []
    if needs:
        lines.append(f"- needs_you ({len(needs)}): " + " | ".join(
            f"{n.get('step')}: {n.get('room') or n.get('code') or n.get('sheet_no') or n.get('label') or ''} {n.get('why', '')}".strip()
            for n in needs[:15]))
    try:        # what the run read (schedule, room-to-row matches), so the model does not re-search or re-read it
        import takeoff_read
        for s in (rec.get("sheets") or [])[:3]:
            if (sheets and s["sheet_id"] not in sheets) or (s.get("floor") or {}).get("status") != "done":
                continue
            line = takeoff_read.line(store.PROJECTS_DIR / project_id, s["sheet_id"], len(needs))
            if line:
                lines.append(line)
    except Exception:  # noqa: BLE001 - advisory
        log.warning("floor_auto read note failed", exc_info=True)
    return "\n".join(lines)
