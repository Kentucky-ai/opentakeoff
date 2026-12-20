"""Step 4, the only step that reads drawings: each adapter runs a trade's existing server tool (or model) and returns
the measured items in one shape, whatever tool made them.

Item {id, sheet_id, kind: area | linear | count, verts (page fractions), qty {sf | lf | ea | cy}, shape_id?,
      condition_id?, condition_tag?, label?, candidate_id?, system?, size?, code?, new (landed this run), via}

A tool that answers "running" (a first read of a large set, the floor model still working) is collected again with
the same arguments inside the run's wait cap, Stop honoured between calls; past the cap the step says still_running."""
from __future__ import annotations

import logging
import re
import time

from project_record.schema import canonical

from .platform import ToolFailed

log = logging.getLogger("spline.procedures")

WAIT_S = 120.0
POLL_S = 15.0
MAX_MARKS = 60

_AREA_ROLES = {"floor_area", "area", "surface_area", "ceiling_area", "wall_area"}
_LINE_ROLES = {"linear", "length", "base", "transition", "line", "perimeter"}


class StillRunning(Exception):
    def __init__(self, tool, result):
        super().__init__(tool)
        self.tool, self.result = tool, result


def kind_of(shape: dict) -> str:
    role = str(shape.get("measure_role") or "")
    if role == "count" or len(shape.get("verts_norm") or []) == 1:
        return "count"
    if role in _LINE_ROLES:
        return "linear"
    if role in _AREA_ROLES:
        return "area"
    return "linear" if len(shape.get("verts_norm") or []) == 2 else "area"


def qty_of(shape: dict, kind: str) -> dict:
    c = shape.get("computed") or {}
    if kind == "count":
        return {"ea": float(c.get("count") or 1)}
    if kind == "linear":
        v = c.get("length_lf") or c.get("lf") or c.get("net_lf") or c.get("perimeter_lf")
        out = {"lf": float(v)} if isinstance(v, (int, float)) else {}
        if isinstance(c.get("area_sf"), (int, float)):
            out["sf"] = float(c["area_sf"])     # a wall surface run: LF x height
        return out
    v = c.get("area_sf") or c.get("sf")
    out = {"sf": float(v)} if isinstance(v, (int, float)) else {}
    if isinstance(c.get("perimeter_lf"), (int, float)):
        out["perimeter_lf"] = float(c["perimeter_lf"])
    return out


def items_from_shapes(ann: dict, shapes: list, before: set, via: str) -> list[dict]:
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
    out = []
    for s in shapes:
        k = kind_of(s)
        c = conds.get(s.get("condition_id")) or {}
        out.append({"id": s.get("id"), "sheet_id": s.get("sheet_id"), "kind": k, "verts": s.get("verts_norm") or [],
                    "qty": qty_of(s, k), "shape_id": s.get("id"), "condition_id": s.get("condition_id"),
                    "condition_tag": c.get("finish_tag") or c.get("tag") or c.get("name") or "",
                    "condition_trade": str(c.get("trade") or ""), "label": s.get("label") or "",
                    "height_ft": s.get("height_ft"), "deduct": s.get("measure_role") == "deduct",
                    "condition_depth_ft": (c.get("params") or {}).get("depth_ft") if isinstance(c.get("params"), dict) else None,
                    "reviewed": (s.get("origin") or {}).get("reviewed", True),
                    "meta": {k2: s.get(k2) for k2 in ("derived", "sweep") if s.get(k2)},
                    "new": s.get("id") not in before, "via": via})
    return out


def _keys(sheet):
    return {sheet, sheet.removesuffix("#1"), sheet if sheet.endswith("#1") else sheet + "#1"}


def shape_ids(ann: dict) -> set:
    return {s.get("id") for s in ann.get("shapes") or [] if isinstance(s, dict)}


def trade_shapes(run, ann: dict, sheets: list, before: set) -> list:
    """The shapes this run landed (any sheet: job-wide tools land where the tags are) plus the trade's shapes already on
    the selected sheets (already_on_canvas)."""
    trade_conds = {c.get("id") for c in ann.get("conditions") or [] if isinstance(c, dict) and run.condition_is_trade(c)}
    keys = set().union(*(_keys(s) for s in sheets)) if sheets else set()
    out = []
    for s in ann.get("shapes") or []:
        if not isinstance(s, dict):
            continue
        if s.get("id") not in before or (s.get("sheet_id") in keys and s.get("condition_id") in trade_conds):
            out.append(s)
    return out


def poll(run, name: str, args: dict) -> dict:
    """The tool's result, collected again while it says running / queued, inside the run's wait cap."""
    started = time.monotonic()
    res = run.platform.tool(name, args)
    while isinstance(res, dict) and res.get("status") in ("running", "queued"):
        waited = time.monotonic() - started
        if waited + run.poll_s > run.wait_s or run.stopped():
            raise StillRunning(name, res)
        run.progress("measure", state="running", tool=name, waited_s=round(waited))
        run.platform.sleep(run.poll_s)
        res = run.platform.tool(name, args)
    return res if isinstance(res, dict) else {"value": res}


def _note(run, name, args, res):
    keep = {k: res.get(k) for k in ("status", "proposed_count", "next") if res.get(k) is not None}
    run.tool_results.append({"tool": name, "args": args, **keep})
    for key in ("refused", "errors"):
        for row in res.get(key) or []:
            getattr(run, key).append(row if isinstance(row, dict) else {"why": str(row)})
    for row in res.get("needs_you") or []:
        run.tool_needs.append(row if isinstance(row, dict) else {"why": str(row)})


def _call(run, name, args):
    try:
        res = poll(run, name, args)
    except ToolFailed as error:
        run.errors.append({"step": "measure", "tool": name, "why": str(error)[:400]})
        return None
    _note(run, name, args, res)
    return res


# ── adapters ────────────────────────────────────────────────────────────────

def m_floor_takeoff(run, args):
    before = shape_ids(run.platform.canvas())
    for sheet in run.sheets:
        if run.stopped():
            return []
        _call(run, "floor_takeoff", {"sheet_id": sheet})
    ann = run.platform.canvas()
    keys = set().union(*(_keys(s) for s in run.sheets)) if run.sheets else set()
    shapes = [s for s in ann.get("shapes") or [] if isinstance(s, dict) and s.get("sheet_id") in keys
              and s.get("measure_role") == "floor_area"]
    return items_from_shapes(ann, shapes, before, "floor_takeoff")


def _has_rooms(ann: dict, sheet: str) -> bool:
    keys = _keys(sheet)
    return any(isinstance(s, dict) and s.get("sheet_id") in keys and s.get("measure_role") == "floor_area"
               for s in ann.get("shapes") or [])


def m_tool_sheet(run, args):
    before = shape_ids(run.platform.canvas())
    for sheet in run.sheets:
        if run.stopped():
            return []
        if args.get("rooms_first") and not _has_rooms(run.platform.canvas(), sheet):
            # the tool works from the rooms on the plan: the floors come first, as pencil, and say so
            run.measure_notes.append(f"{run.record.sheet_label(sheet)} had no rooms yet: the floors came first, as pencil")
            _call(run, "floor_takeoff", {"sheet_id": sheet})
        _call(run, args["tool"], {"sheet_id": sheet, **(args.get("args") or {})})
    ann = run.platform.canvas()
    return items_from_shapes(ann, trade_shapes(run, ann, run.sheets, before), before, args["tool"])


def m_tool_job(run, args):
    before = shape_ids(run.platform.canvas())
    call = dict(args.get("args") or {})
    obj = str(run.options.get("object") or "")
    if args["tool"] == "doors_windows_takeoff" and obj in ("doors", "windows"):
        call.update(only=obj, sheet_id=model_sheets(run)[0] if run.sheets else "")   # takeoff(object): one object, one sheet
    res = _call(run, args["tool"], call)
    ann = run.platform.canvas()
    items = items_from_shapes(ann, trade_shapes(run, ann, run.sheets, before), before, args["tool"])
    if res is not None:
        run.measured_without_shapes.update(_unplaced_totals(res))
        run.schedule_matched_marks = set(getattr(run, "schedule_matched_marks", set())) | schedule_matched_marks(res)
        if res.get("door_model_line"):
            run.door_model_line = str(res["door_model_line"])
        if isinstance(res.get("door_sources"), dict):
            run.door_sources = dict(res["door_sources"])
    return items


def schedule_matched_marks(res: dict) -> set:
    """The door marks the doors tool matched to a door schedule row (a group whose refs cite one). Live 2026-12-03:
    marks 2 and 3 matched their schedule rows, yet the reply said none of the counts matched a schedule row, because
    the tool books its doors to its own conditions (no record code), which reconcile read as "no row defines it"."""
    out: set = set()
    groups = ((res.get("doors") or {}).get("groups") or []) if isinstance(res.get("doors"), dict) else []
    for g in groups:
        if isinstance(g, dict) and any("schedule row" in str(r) for r in g.get("refs") or []):
            out.update(str(m) for m in g.get("marks") or [] if str(m).strip())
    return out


def _unplaced_totals(res: dict) -> dict:
    """Quantities a tool measured without drawing (ceilings by type with no aligned RCP)."""
    out = {}
    for kind, row in (res.get("ceilings_by_type") or {}).items():
        if isinstance(row, dict) and row.get("sf"):
            out[str(kind)] = {"sf": float(row["sf"]), "rooms": row.get("rooms")}
    return out


def m_trade_takeoff(run, args):
    before = shape_ids(run.platform.canvas())
    res = _call(run, "trade_takeoff", {"trade": args.get("trade") or run.spec.condition_trade})
    if res is not None and res.get("status") == "no_schedule":
        return m_count_marks(run, {})        # the count fallback in code: the record's marks, every plan sheet
    ann = run.platform.canvas()
    return items_from_shapes(ann, trade_shapes(run, ann, run.sheets, before), before, "trade_takeoff")


def marks(run) -> list[dict]:
    out = []
    for c in run.scope_codes():
        if not c.get("rows") and not c.get("legends"):
            continue
        out.append({"mark": c["label"], "description": (c.get("description") or "")[:160]})
    return out[:MAX_MARKS]


def m_count_marks(run, args):
    want = marks(run)
    before = shape_ids(run.platform.canvas())
    if not want:
        run.measure_notes.append("no scheduled marks of this trade in the record to count")
        return []
    for sheet in run.sheets:
        if run.stopped():
            return []
        try:
            run.platform.tool("open_sheet", {"sheet_id": sheet})
        except ToolFailed:
            pass
        _call(run, "count_takeoff", {"sheet_id": sheet, "trade": run.spec.condition_trade or run.spec.name,
                                     "marks": want})
    ann = run.platform.canvas()
    return items_from_shapes(ann, trade_shapes(run, ann, run.sheets, before), before, "count_takeoff")


def m_legend_symbols(run, args):
    """Each legend symbol of the trade, counted on the selected plans from its own legend drawing (the symbol sweep's
    seed is the legend swatch itself). Read-only: the matches come back as items, proposed in step 8."""
    items = []
    for lg in run.scope_legends(("symbol",)):
        if run.stopped():
            break
        box = ((lg.get("facts") or {}).get("swatch") or {}).get("bbox_norm")
        if not box or not lg.get("sheet_ids"):
            continue
        args_ = {"sheet_id": lg["sheet_ids"][0], "seed": {"rect": box}, "sheet_ids": list(run.sheets) or None}
        args_ = {k: v for k, v in args_.items() if v}
        res = _call(run, "symbol_sweep", args_)
        if not res:
            continue
        code = (lg.get("facts") or {}).get("code") or ""
        for row in res.get("sheets") or []:
            for i, m in enumerate(row.get("matches") or []):
                items.append({"id": f"sym:{lg['id']}:{row.get('sheet_id')}:{i}", "sheet_id": row.get("sheet_id"),
                              "kind": "count", "verts": [m.get("at_norm")], "qty": {"ea": 1.0}, "code": code,
                              "legend_id": lg["id"], "label": (lg.get("facts") or {}).get("description") or code,
                              "score": m.get("score"), "new": True, "via": "symbol_sweep"})
            for w in row.get("withheld") or []:
                run.withheld.append({"sheet_id": row.get("sheet_id"), "code": code, "at": w.get("at_norm"),
                                     "why": w.get("reason") or "near-match, not counted"})
    return items


# the piping systems a plumbing sheet names by abbreviation, read off the network reader's hint -> the condition's name
PIPE_SYSTEMS = {"SS": "SANITARY WASTE", "SAN": "SANITARY WASTE", "W": "SANITARY WASTE", "WASTE": "SANITARY WASTE",
                "V": "VENT", "VENT": "VENT", "CW": "DOMESTIC COLD WATER", "HW": "DOMESTIC HOT WATER",
                "HWR": "HOT WATER RETURN", "HWC": "HOT WATER CIRCULATION", "GAS": "GAS", "G": "GAS",
                "CD": "CONDENSATE DRAIN", "ST": "STORM", "SD": "STORM", "IW": "INDIRECT WASTE", "GW": "GREASE WASTE"}
PIPE_NAMES = {canonical(v) for v in PIPE_SYSTEMS.values()}


def _pipe_system(name) -> str:
    """'HW' or 'DOMESTIC HOT WATER' -> 'DOMESTIC HOT WATER'; '' for anything else."""
    k = canonical(str(name or ""))
    if k in PIPE_NAMES:
        return str(name).upper()
    return PIPE_SYSTEMS.get(k, "")


# a size callout whose fraction bar the text layer dropped: 1/2"HW reads "12", 1-1/4"GAS "114" (Pizza Hut P2.0)
_LOST_FRACTION = {"12": '1/2"', "34": '3/4"', "38": '3/8"', "14": '1/4"', "114": '1-1/4"', "112": '1-1/2"',
                  "212": '2-1/2"', "312": '3-1/2"'}


def pipe_size(size) -> str:
    """'pipe:2' -> '2"', 'pipe:0.75' -> '3/4"', 'pipe:12' (a lost fraction bar) -> '1/2"', '' when unsized."""
    v = str(size or "").strip().lower().replace("pipe:", "").rstrip('"')
    if not v or v == "unsized":
        return ""
    if v in _LOST_FRACTION:
        return _LOST_FRACTION[v]
    try:
        x = float(v)
    except ValueError:
        return v.upper() + ('"' if v[-1:].isdigit() else "")
    whole, frac = int(x), round(x - int(x), 3)
    fr = {0.25: "1/4", 0.375: "3/8", 0.5: "1/2", 0.75: "3/4"}.get(frac)
    if frac == 0:
        return f'{whole}"'
    if fr:
        return f'{whole}-{fr}"' if whole else f'{fr}"'
    return f'{x}"'


_MARK_LABEL = re.compile(r"([A-Z]{1,5})-\d{1,3}[A-Z]?")


def _network_system(net: dict) -> str:
    return str(net.get("system") or net.get("system_hint") or "").strip()


def m_systems(run, args):
    """Drawn networks of each selected sheet, each mapped to a scope code by its system (the legend's linetype the
    network reader already matched, else the tags beside it), measured whole; candidates proposed in step 8."""
    if run.spec.params.get("circuits"):
        return m_circuits(run, args)
    keys = {canonical(c["label"]): c for c in run.scope_codes()}
    # a word of a code's label stands for it only when it could name a system (two letters or more, not a number):
    # "C" of a conduit callout matched equipment tag C-951 (live 2026-12-04, Pizza Hut E2.0)
    # ...and never a scheduled mark's letters: 'HWC' of water closet HWC-1 is not a system (live 2026-12-04, P2.0)
    words = {canonical(w): c for c in run.scope_codes() if not _MARK_LABEL.fullmatch((c.get("label") or "").strip().upper())
             for w in re.findall(r"[A-Z0-9]{1,6}", (c.get("label") or "").upper())
             if len(w) >= 2 and not w.isdigit()}
    mark_letters = {canonical(m.group(1)) for c in run.scope_codes()
                    for m in [_MARK_LABEL.fullmatch((c.get("label") or "").strip().upper())] if m}
    items = []
    for sheet in run.sheets:
        if run.stopped():
            break
        # every run, not the longest 60: a plumbing plan's branches are short (P2.0: 94 runs, the drops 5-8 ft)
        listed = _call(run, "list_systems", {"sheet_id": sheet, "limit": 200, "min_ft": 1.0})
        if not listed:
            continue
        picks, unknown, own_ids = [], [], {}
        for net in listed.get("networks") or []:
            if net.get("not_trade"):
                continue            # the grey plan under the piping, the title block, a tag's box: never a run
            sys_ = canonical(_network_system(net))
            code = keys.get(sys_) or words.get(sys_)
            own = PIPE_SYSTEMS.get(sys_) if run.spec.params.get("pipe_systems") else None
            if own and sys_ in mark_letters and net.get("system_source") != "sheet legend":
                # the letters of a scheduled mark (HWC of HWC-1) name a system only where the legend draws that
                # line type as one; a tag on or beside a run is the fixture's mark
                own = None
            if code is not None:
                picks.append({"id": int(net["id"]), "system": code["label"]})
            elif own:
                # a piping system the sheet names (2"V, 3/4"CW, GAS) with no legend code: its own condition per
                # system + size, never a question (owner 2026-12-04, Pizza Hut P2.0: vents, water and gas not taken)
                # ...named by the reader per run, not per pick: a network joining the cold and hot water mains at a
                # crossing carries both, and a pick's system would book every run of it to one (P2.0: CW as HW)
                picks.append({"id": int(net["id"])})
                own_ids[int(net["id"])] = own
            elif float(net.get("length_ft") or 0) >= float(run.spec.params.get("min_unknown_ft", 20.0)):
                unknown.append(net)
        for net in unknown[:10]:
            run.unassigned_networks.append({"sheet_id": sheet, "network": net.get("id"), "length_ft": net.get("length_ft"),
                                            "hint": _network_system(net), "bbox": net.get("bbox_norm")})
        # Never refuse to measure a trade's own plan sheet just because no legend entry matched its linetype:
        # carry the discovered networks under an unspecified fallback condition while keeping the question open.
        if not picks and unknown:
            fallback_sys = f"{(getattr(run.spec, 'label', None) or getattr(run.spec, 'name', None) or 'SYSTEM').upper()} (UNSPECIFIED)"
            for net in unknown[:10]:
                nid = int(net["id"])
                picks.append({"id": nid, "system": fallback_sys})
                own_ids[nid] = fallback_sys
        if not picks:
            continue
        # measure_systems takes 60 picks a call: the rest in further calls, never dropped
        got_runs, cands = [], {}
        for at in range(0, min(len(picks), 180), 60):
            measured = _call(run, "measure_systems", {"sheet_id": sheet, "picks": picks[at:at + 60]})
            cands.update({str(c.get("network")): c.get("candidate_id") for c in (measured or {}).get("candidates") or []})
            got_runs += (measured or {}).get("runs") or []
        for i, r in enumerate(got_runs):
            psys = ((_pipe_system(r.get("system")) or own_ids[int(r["network"])])
                    if r.get("network") is not None and int(r["network"]) in own_ids else "")
            if psys:
                size = pipe_size(r.get("size"))
                r = {**r, "system": psys}
                items.append({"id": f"run:{sheet}:{i}", "sheet_id": sheet, "kind": "linear", "verts": r.get("points_norm") or [],
                              "qty": {"lf": float(r.get("length_ft") or 0)}, "system": "", "size": size,
                              "pipe_system": r.get("system"), "label": f"{size} {r.get('system')}".strip(),
                              # measure_systems hands back candidate IDs, not points: the run lands by its ID
                              # (live 2026-12-04: no points, so none of the 90 pipe runs was ever proposed)
                              "candidate_id": r.get("candidate_id") or cands.get(str(r.get("network"))),
                              "network": r.get("network"), "new": True, "via": "measure_systems"})
                continue
            items.append({"id": f"run:{sheet}:{i}", "sheet_id": sheet, "kind": "linear", "verts": r.get("points_norm") or [],
                          "qty": {"lf": float(r.get("length_ft") or 0)}, "system": r.get("system") or "",
                          "size": r.get("size") or "", "candidate_id": r.get("candidate_id") or cands.get(str(r.get("network"))),
                          "network": r.get("network"), "new": True, "via": "measure_systems"})
    return items


def m_circuits(run, args):
    """Electrical branch wiring by circuit: one home run per circuit tag printed on the plan (A-12, B-27; never an
    equipment tag or a scheduled mark), booked under the wiring condition of the conductor / conduit callout the sheet
    prints ('2#12, 1#12G; 3/4"C'), counted EA at its tag. Never a question (live 2026-12-04, E2.0: 100 casework / wall
    networks matched to equipment tag C-951 as "wire", and 12 junk Decisions). Home-run length is not drawn on such a
    sheet: a note says so instead of inventing LF."""
    from . import circuits as C
    is_mark = (lambda t: run.record.code_for_key(t) is not None) if getattr(run, "record", None) is not None else None
    items = []
    for sheet in run.sheets:
        if run.stopped():
            break
        lines = C.sheet_lines(run.project_id, sheet)
        callouts = C.wiring_callouts(lines)
        runs = C.homeruns(lines, is_mark, callouts)
        if not runs:
            run.measure_notes.append(f"{sheet}: no circuit tags (A-12 style) on the plan; branch wiring not taken off")
            continue
        for k, h in enumerate(runs):
            items.append({"id": f"hr:{sheet}:{k}", "sheet_id": sheet, "kind": "count", "verts": [h["at"]],
                          "qty": {"ea": 1.0}, "circuit": h["circuit"], "wiring": "HOMERUN " + (h["spec"] or "(no callout)"),
                          "label": f"Circuit {h['circuit']}" + (f" ({h['spec']})" if h["spec"] else ""),
                          "new": True, "via": "circuit_tags"})
        run.measure_notes.append(f"{sheet}: {len(runs)} home runs by circuit ({', '.join(h['circuit'] for h in runs)}); "
                                 "run length is not drawn on this sheet: price home runs per circuit or measure panel-to-"
                                 "device by hand")
    return items


def m_canvas(run, args):
    """The trade's shapes already on the selected sheets (drawn by a person or another tool): the generic area / linear
    / volume measure for a trade with no detector (roof facets, slabs, paving)."""
    ann = run.platform.canvas()
    items = items_from_shapes(ann, trade_shapes(run, ann, run.sheets, shape_ids(ann)), shape_ids(ann), "canvas")
    if not items:
        run.measure_notes.append(f"no {run.spec.label} shapes on the selected sheets yet: there is no detector for this "
                                 "trade; draw the areas or runs on the canvas under its conditions, then run it again")
    return items


_POUR_ORDER = (("footing_strip", r"STRIP|CONT\w*\s*(FTG|FOOT)|WALL\s*(FTG|FOOT)|PERIM"), ("pad", r"\bPAD|PIER|ISOLATED|SPREAD|COLUMN\s*(FTG|FOOT|PAD)"),
               ("wall", r"WALL|CORE|SHEAR|STEM"), ("footing", r"FOOT|FTG|FOUND"), ("slab", r"SLAB|SOG|DECK|FLOOR|PAV|WALK|APRON"))


def m_pours(run, args):
    """Concrete: the slab / footing / pad / wall outlines of the selected sheets from their vectors (detect_pours), landed
    as pencil under the run's concrete conditions by what each condition is called (a slab condition takes slabs, a footing one
    footings and strips...); a kind with no condition of its own goes to the run's only concrete condition, else it is named
    in the measure notes. Then the generic shapes of the trade, so drawn pours are counted too."""
    ann = run.platform.canvas()
    before = shape_ids(ann)
    conds = [c for c in ann.get("conditions") or [] if isinstance(c, dict) and run.condition_is_trade(c)]
    assign, default = [], (conds[0]["id"] if len(conds) == 1 else None)
    for kind, rx in _POUR_ORDER:
        for c in conds:
            label = " ".join(str(c.get(k) or "") for k in ("finish_tag", "tag", "name"))
            if re.search(rx, label, re.I) and not any(a["condition_id"] == c["id"] for a in assign):
                assign.append({"kind": kind, "condition_id": c["id"]})
                break
    have = {a["kind"] for a in assign}
    if "pad" in have and "footing" not in have:       # an isolated footing ring is a pad as much as a footing: one condition takes both
        assign.append({"kind": "footing", "condition_id": next(a["condition_id"] for a in assign if a["kind"] == "pad")})
    elif "footing" in have and "pad" not in have:
        assign.append({"kind": "pad", "condition_id": next(a["condition_id"] for a in assign if a["kind"] == "footing")})
    found: dict = {}
    for sheet in run.sheets:
        if run.stopped():
            return []
        a = {"sheet_id": sheet}
        if assign or default:
            a.update(propose=True, assign=assign, **({"condition_id": default} if default else {}))
        res = _call(run, "detect_pours", a)
        for k, n in ((res or {}).get("found") or {}).items():
            found[k] = found.get(k, 0) + int(n)
        for row in (res or {}).get("not_proposed") or []:
            if row.get("reason") == "no condition_id for it":
                run.measure_notes.append(f"{run.record.sheet_label(sheet)}: a {row['kind'].replace('_', ' ')} outline ({row['sf']} SF) was found "
                                         "but no concrete condition takes it: add one named for it, then run again")
    pours = {k: n for k, n in found.items() if k in ("slab", "footing", "pad", "footing_strip", "wall")}
    if not pours and not conds:
        run.measure_notes.append("no slab, footing or pad outline found on the selected sheets and no concrete condition: "
                                 "draw the pours under a concrete condition, then run it again")
    ann = run.platform.canvas()
    items = items_from_shapes(ann, trade_shapes(run, ann, run.sheets, before), before, "detect_pours")
    if not items and not run.measure_notes:
        run.measure_notes.append("nothing outlined: the selected sheets draw no closed slab, footing or pad outline the detector can read "
                                 "(a scanned sheet, or edges drawn open): draw the pours under a concrete condition")
    return items


def m_composite(run, args):
    out = []
    for name, sub in args.get("parts") or []:
        out += ADAPTERS[name](run, sub)
    seen, uniq = set(), []
    for it in out:
        if it["id"] not in seen:
            seen.add(it["id"])
            uniq.append(it)
    return uniq


ADAPTERS = {"floor_takeoff": m_floor_takeoff, "tool_sheet": m_tool_sheet, "tool_job": m_tool_job,
            "trade_takeoff": m_trade_takeoff, "count_marks": m_count_marks, "legend_symbols": m_legend_symbols,
            "systems": m_systems, "canvas": m_canvas, "pours": m_pours, "composite": m_composite}


def measure(run) -> list[dict]:
    hook = run.options.get("measure")
    if callable(hook):
        return list(hook(run) or [])
    return measure_with_models(run, lambda: ADAPTERS[run.spec.measure](run, run.spec.measure_args))


# ── the company's own models (owner 2026-12-01: "any model that's added is what should be used") ─────────────────────
# A trade whose finds one of the company's Kentucky AI plan models reads: with that model in My models the takeoff reads
# the plans with it (the same read the Walls / Windows suite panels show, plan_models.run), linked to the set's wall
# types / window schedule (project_record.model_suites), instead of tracing linework. Without it: the trade's own tool.
# which model reads a trade comes from the model registry (plan_models.kind_for_trade: each model names its trade), so a
# model added there is used by its trade's takeoff with no change here
def model_for_trade(trade: str) -> str | None:
    import plan_models
    return {"walls": "walls", "glazing": "windows"}.get(trade) or plan_models.kind_for_trade(trade)


class NeedsModelOk(Exception):
    """A paid model would read the sheets and the person has not approved its cost this turn."""

    def __init__(self, kind: str, status: dict, sheets: int):
        super().__init__(kind)
        self.kind, self.status, self.sheets = kind, status, sheets


def company_model(run) -> tuple[str, dict] | None:
    kind = model_for_trade(run.spec.name)
    # the walls trade is wall FINISHES (SF by room, wall_finish_takeoff): the wall model's runs are linear feet, so it
    # reads that trade only when linear feet were asked for (live 2026-12-03: "wall finishes" ran the wall model and its
    # 46 runs were refused by the SF conditions; main did the same)
    if run.spec.name == "walls" and "linear" not in (getattr(run.spec, "measure_kind", ""), run.options.get("measure_kind")):
        kind = None
    if not kind or run.options.get("company_models") == "off":
        return None
    try:
        import plan_models
        st = plan_models.status(kind)
    except Exception:  # noqa: BLE001 - no platform client, signed out: the trade's own tool
        return None
    return (kind, st) if st.get("available") else None


def m_plan_model(run, kind: str) -> list[dict]:
    """Run the company's plan model on each selected sheet (one call per sheet, billed by the platform; a sheet it read
    before is read again) and turn its linked finds into items: a wall run under its wall type (code = the type), a
    window under its schedule mark."""
    import plan_models
    import store
    from project_record import model_suites
    noun = plan_models.spec(kind)["noun"]
    reused: list = []
    sheets = model_sheets(run)
    for sheet in sheets:
        if run.stopped():
            return []
        try:
            res = plan_models.run(run.project_id, sheet, kind, again=bool(run.options.get("read_again")))
        except plan_models.ModelError as e:
            run.errors.append({"step": "measure", "tool": plan_models.slug(kind), "why": f"{run.record.sheet_label(sheet)}: {e}"})
            continue
        run.tool_results.append({"tool": plan_models.slug(kind), "args": {"sheet_id": sheet}, "status": res.get("status"),
                                 **({"found": res["found"]} if "found" in res else {}),
                                 **({"reused": True} if res.get("reused") else {})})
        if res.get("reused"):
            reused.append(run.record.sheet_label(sheet))
        if res.get("status") != "ok":
            run.measure_notes.append(f"{run.record.sheet_label(sheet)}: {res.get('message') or res.get('status')}")
        elif res.get("note"):
            run.measure_notes.append(f"{run.record.sheet_label(sheet)}: {res['note']}")
    if reused and len(reused) == len(sheets):
        run.measure_notes.append(f"Reused your earlier read of {', '.join(reused)} by your company's {noun}, nothing charged")
    else:
        run.measure_notes.append(f"Read with your company's {noun} (Kentucky AI, billed per sheet), not traced from linework"
                                 + (f"; reused your earlier read of {', '.join(reused)}, nothing charged for it" if reused else ""))
    paid_usd = run.options.get("approved_usd")
    if run.options.get("read_again") and len(reused) < len(sheets) and paid_usd not in (None, ""):
        run.measure_notes.append(f"Read fresh as you asked: charged ${float(paid_usd):.2f}, the price you approved")
    run.read_by_model = kind
    suite = model_suites.build(store.PROJECTS_DIR / run.project_id, kind)
    keys = set().union(*(_keys(s) for s in run.sheets)) if run.sheets else set()
    items = []
    if kind == "walls":
        try:
            page_pt = {k: tuple(v["page_pt"][:2]) for k, v in (plan_models.cached(store.PROJECTS_DIR / run.project_id, "walls") or {}).items()
                       if len(v.get("page_pt") or []) >= 2}
        except Exception:  # noqa: BLE001
            page_pt = {}
        for w in suite.get("walls") or []:
            if w["sheet"] not in keys or w.get("left_out") or not w.get("points"):
                continue
            # a wall the model reads as existing (poched, on a sheet whose legend marks existing work) is drawn under
            # "Existing to remain", never priced (owner option A 2026-12-04: the A1.0 restroom walls got nothing)
            existing = w.get("kind") == "existing_poche"
            # each branch of the wall's network its own run (a T or a row of offices is several lines on the canvas), the
            # wall's whole length split by branch; a wall read before the network keeps its one line
            import plan_models as _pm
            lines = w.get("branches") or [w["points"]]
            total = float(w.get("length_ft") or 0)
            # drawn length in page points: x and y fractions are of the page's width and height (12-04: on a landscape
            # sheet a vertical branch took ~1.5x its share, the A1.0 cooler runs read 55.8 LF for 40.6 LF of wall)
            pw, ph = (page_pt.get(w["sheet"]) or (1.0, 1.0))
            drawn = [_pm.polyline_length([[x * pw, y * ph] for x, y in b]) for b in lines]
            for bi, (line, d) in enumerate(zip(lines, drawn)):
                items.append({"id": w["id"] if len(lines) == 1 else f"{w['id']}:b{bi}", "sheet_id": w["sheet"], "kind": "linear", "verts": line,
                              "qty": {"lf": round(total * d / sum(drawn), 2) if sum(drawn) else total / len(lines)}, "code": w.get("type"),
                              "label": f"{w.get('type') or w.get('kind', 'wall').replace('_', ' ')} · {round((w.get('score') or 0) * 100)}%",
                              "new": True, "via": noun, "model_kind": w.get("kind") or "wall",
                              **({"existing": True} if existing else {}),
                              # both faces + the filled body, drawn from the model's own thickness about this centreline
                              **({"wall_band": {"kind": w.get("kind") or "interior", "thickness_in": w.get("thickness_in"),
                                                "width_norm": w["width_norm"]}} if w.get("width_norm") else {})})
    elif kind != "windows":
        # any other model: its finds by shape (a box 1 EA, a line its LF, an area its SF), coded by the model's class
        # (a catalogue model: each find by its own class's unit, an EA at its centre, an LF along its centreline)
        mk_of = {"ea": "count", "lf": "linear", "sf": "area"}
        for f in suite.get("finds") or []:
            if f["sheet"] not in keys or f.get("left_out"):
                continue
            mk = mk_of[next(iter(f["qty"]))]
            if mk == "count" and f.get("box"):
                b = f["box"]
                verts = [[(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]]
            elif mk == "linear" and (f.get("line") or f.get("points")):
                verts = f.get("line") or f["points"]
            elif f.get("points"):
                verts = f["points"]
            else:
                continue
            items.append({"id": f["id"], "sheet_id": f["sheet"], "kind": mk, "verts": verts, "qty": f["qty"],
                          "code": f.get("kind"), "label": f"{f.get('kind') or kind} · {round((f.get('score') or 0) * 100)}%",
                          "new": True, "via": noun, "model_kind": f.get("kind") or kind})
    else:
        for w in suite.get("windows") or []:
            if w["sheet"] not in keys or w.get("left_out") or not w.get("box"):
                continue
            b = w["box"]
            items.append({"id": w["id"], "sheet_id": w["sheet"], "kind": "count", "verts": [[(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]],
                          "qty": {"ea": 1}, "code": w.get("mark"),
                          "label": f"{w.get('mark') or w.get('kind', 'window')} · {round((w.get('score') or 0) * 100)}%",
                          "new": True, "via": noun, "model_kind": w.get("kind") or "window"})
    items = _drop_existing(run, items, noun, keep_existing=kind == "walls")
    if kind == "walls" and run.options.get("wall_checks", True):
        _check_walls(run, items)
    if kind == "walls" and run.options.get("liner_split", _liner_default()):
        _split_liners(run, items)
    if kind == "walls" and run.options.get("legend_hatch_types", True):
        _type_walls(run, items)
    return items


EXISTING_TAG = "Existing to remain"
CHECK_TAG = "Check: probably not a wall"
FURDOWN_TAG = "Fur-down / soffit framing"


def _check_walls(run, items: list[dict]) -> None:
    """Runs two signals agree are not a wall the GC builds (wall_checks: a walk-in / cooler panel, a counter / casework
    edge, a grab bar / accessory) are set aside, never deleted: drawn under the unpriced condition CHECK_TAG and each
    one named in the receipt with its reason (owner 2026-12-04: false walls out, no real wall lost). Existing-to-remain
    runs are checked too: a false wall never hides under EXISTING_TAG (the receipt's existing line is recounted)."""
    import wall_checks
    try:
        n = wall_checks.flag_items(run.project_id, items)
    except Exception:  # noqa: BLE001 - a check that fails sets nothing aside
        return
    if not n:
        return
    n = sum(1 for i in items if i.get("not_a_wall"))
    if any(i.get("was_existing") for i in items):
        old = [m for m in run.measure_notes if "existing-to-remain wall" in str(m)]
        for m in old:
            run.measure_notes.remove(m)
        if note := existing_note(items):
            run.measure_notes.append(note)
    fds = [i for i in items if i.get("fur_down")]
    if fds:
        run.measure_notes.append(
            f"{len(fds)} run(s), {sum(float((i.get('qty') or {}).get('lf') or 0) for i in fds):.1f} LF, booked under "
            f"'{FURDOWN_TAG}' (priced, framing, LF) from the documents: " + "; ".join(
                f"{run.record.sheet_label(i['sheet_id'])} {i['id']}: {i['fur_down']['reason']}" for i in fds))
    named = [f"{run.record.sheet_label(i['sheet_id'])} {i['id']} ({float((i.get('qty') or {}).get('lf') or 0):.1f} LF): "
             f"{i['not_a_wall']}" for i in items if i.get("not_a_wall")]
    lf = sum(float((i.get("qty") or {}).get("lf") or 0) for i in items if i.get("not_a_wall"))
    if not named:
        return
    run.measure_notes.append(f"{n} wall run(s), {lf:.1f} LF, set aside under '{CHECK_TAG}', not priced "
                             "(move one to a wall condition to put it back): " + "; ".join(named))


def _liner_default() -> bool:
    import wall_checks
    return wall_checks.LINER_ON


def _split_liners(run, items: list[dict]) -> None:
    """A stud liner drawn tight against an exterior wall the model read as one band: booked as its own run
    (wall_checks.liner_items), typed after by the legend hatch when the sheet has one; said in the receipt."""
    import wall_checks
    try:
        n = wall_checks.liner_items(run.project_id, items)
    except Exception:  # noqa: BLE001 - a liner read that fails splits nothing
        return
    if not n:
        return
    lf = sum(float((i.get("qty") or {}).get("lf") or 0) for i in items if i.get("liner_of"))
    run.measure_notes.append(f"{n} stud liner run(s), {lf:.1f} LF, drawn tight against an exterior wall (their own face "
                             "line in the documents) booked as their own runs; the exterior wall keeps its length")


def _type_walls(run, items: list[dict]) -> None:
    """Runs drawn in a WALL TYPES legend swatch's hatch take that type (wall_checks.legend_hatch_types): booked under it,
    not a "no type" question; said in the receipt."""
    import wall_checks
    try:
        n = wall_checks.legend_hatch_types(run.project_id, items)
    except Exception:  # noqa: BLE001 - a type read that fails types nothing
        return
    if not n:
        return
    by: dict = {}
    for i in items:
        if i.get("legend_type"):
            b = by.setdefault(i["legend_type"]["label"], [0, 0.0])
            b[0] += 1
            b[1] += float((i.get("qty") or {}).get("lf") or 0)
    run.measure_notes.append(f"{n} wall run(s) typed by the hatch drawn in them, matched to the sheet's WALL TYPES legend: "
                             + "; ".join(f"{k} {v[0]} run(s), {v[1]:.1f} LF" for k, v in sorted(by.items())))


def existing_note(items: list[dict]) -> str | None:
    """The receipt's line for the existing walls kept on the plan: counted by wall, not by branch."""
    n = len({str(i["id"]).split(":b")[0] for i in items if i.get("existing")})
    return f"{n} existing-to-remain wall{'s' if n != 1 else ''} shown under '{EXISTING_TAG}', not priced" if n else None


def _drop_existing(run, items: list[dict], noun: str, keep_existing: bool = False) -> list[dict]:
    """Finds in the sheet's existing / no-work area (existing_zone) are not new work: left off and said. For walls
    (keep_existing) they stay, marked existing: drawn under "Existing to remain" and kept out of the estimate."""
    import existing_zone
    keep = []
    for sheet in sorted({i["sheet_id"] for i in items}):
        mine = [i for i in items if i["sheet_id"] == sheet]
        flags = existing_zone.flags(run.project_id, sheet, [existing_zone.centre(i["verts"]) for i in mine])
        if keep_existing:
            for i, f in zip(mine, flags):
                if f:
                    i["existing"] = True
            keep += mine
        else:
            keep += [i for i, f in zip(mine, flags) if not f]
            if any(flags):
                run.measure_notes.append(f"{run.record.sheet_label(sheet)}: {sum(flags)} {noun} find(s) in the existing (E) area "
                                         "left out (not new work)")
    if keep_existing and (note := existing_note(keep)):
        run.measure_notes.append(note)
    return keep


def _window_marks(run) -> set:
    try:
        import store
        from project_record import model_suites
        return {canonical(t["mark"]) for t in model_suites.build(store.PROJECTS_DIR / run.project_id, "windows").get("types") or []}
    except Exception:  # noqa: BLE001
        return set()


def _door_model(run) -> dict | None:
    """The company's door detector when this trade's own tool runs it (doors and windows): {title, price_usd, model}."""
    if run.spec.name != "doors_windows" or run.options.get("company_models") == "off":
        return None
    try:
        import door_detect
        if not door_detect.status().get("available"):
            return None
        return door_detect.priced()
    except Exception:  # noqa: BLE001 - no platform client, signed out: no door model
        return None


def _warm(slugs) -> None:
    """Start waking the quoted models' services (kentucky_ai.warm_model); never raises, never waits."""
    import door_detect
    for slug in slugs:
        for one in str(slug or "").split(","):
            if one.strip():
                door_detect.warm(one.strip())   # any hosted model's slug: the same platform call


def model_sheets(run) -> list[str]:
    """The one sheet a model runs on: the sheet the takeoff was called on (named in the ask), else the sheet on screen, else
    the one sheet the takeoff chose first. Never every sheet of the trade (owner 2026-12-03: "ANY MODEL SHOULD ONLY RUN ON
    THE SHEET ITS CALLED ON")."""
    sheets = list(run.sheets or [])
    asked = [k for k in sheets if k in set(run.asked or [])]
    screen = str(run.options.get("screen_sheet") or "")
    return asked[:1] or ([screen] if screen else []) or sheets[:1]


def _all_reused(run, kind: str) -> bool:
    """Every sheet the model would read has a stored read of the same PDF (plan_models.reusable_read): a re-run is free."""
    try:
        import plan_models
        sheets = model_sheets(run)
        return bool(sheets) and all(plan_models.reusable_read(run.project_id, k, kind) is not None for k in sheets)
    except Exception:  # noqa: BLE001 - unsure: the quote is asked as before
        return False


def measure_with_models(run, own) -> list[dict]:
    obj = str(run.options.get("object") or "")
    cm = None if obj == "doors" else company_model(run)       # takeoff(doors): no window model
    door = None if obj == "windows" else _door_model(run)     # takeoff(windows): no door model
    if cm is None and door is None:
        return own()
    kind, st = cm if cm is not None else ("doors", {})
    # the quote names every paid model the takeoff runs: the plan model and, for doors and windows, the door detector
    # the doors tool runs too (live 2026-12-01: a windows quote of $1 ran $2 of models)
    paid = ([{"title": st.get("title") or f"{kind[:-1]} model", "price_usd": st.get("price_usd"), "model": st.get("model")}]
            if cm is not None else []) + ([door] if door else [])
    try:   # an unknown price is never auto-approved
        each = sum(float(p["price_usd"]) for p in paid) if all(p.get("price_usd") not in (None, "") for p in paid) else None
    except (TypeError, ValueError):
        each = None
    # the company's auto-approve amount is per sheet (each sheet is its own model calls): a large set never stops to ask
    # when every sheet is under it; the monthly spend limit on Kentucky AI caps the total
    auto = each is not None and each <= float(run.options.get("auto_usd") or 0)
    # a re-run on sheets the model already read (same PDF, same scale) reuses that read: nothing to approve, $0
    reused = cm is not None and door is None and not run.options.get("read_again") and _all_reused(run, kind)
    approved = run.options.get("models_ok")
    cap = run.options.get("approved_usd")
    if approved and cap not in (None, "") and each is not None and each * len(model_sheets(run)) > float(cap) + 1e-6:
        approved = False      # the price went up since the person saw it: asked again, never charged past what they OK'd
    if not (approved or auto or reused):
        _warm(p.get("model") for p in paid)   # the services boot while the person reads the quote
        raise NeedsModelOk(kind, {**st, "title": " and ".join(p["title"] for p in paid), "price_usd": each,
                                  "model": ", ".join(str(p.get("model") or "") for p in paid)}, len(model_sheets(run)))
    if cm is None:
        return own()
    if run.spec.name != "doors_windows" or obj == "windows":
        # a model's finds ARE the takeoff (walls, and any model added for another trade). takeoff(windows): the window
        # model's finds, each linked to its schedule mark, ARE the windows; the tag markers
        # beside them were the same windows twice (E2E 2026-12-03 windows-2: 13 kept against 7 tagged)
        return m_plan_model(run, kind)
    # doors and windows: the trade's own tool for the doors (with the door model where the company has it), the window
    # model for the windows; the tool's window counts give way to the model's
    items = own()
    marks = _window_marks(run)
    keep = [it for it in items if not (marks and canonical(it.get("code") or it.get("condition_tag") or "") in marks)]
    return keep + m_plan_model(run, kind)
