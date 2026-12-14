"""Model first, then check and fix (owner 2026-12-03: "it should use the models first then run fixes nothing should
ever result in a failed takeoff with models and the assistant turned on like ever ever").

After the takeoff tool returns in a takeoff turn, the loop hands the model one CHECK + FIX instruction for the trade:
compare what the model/procedure placed against the sheet's own evidence, propose what it missed (hand-traced from the
vectors, never auto-detected), withdraw clear false positives, re-check once, then report. When the takeoff saved
nothing (error, model off, not run, nothing proposed), the same turn falls back to the hand path instead of stopping.
Pure functions: no I/O, so tests need no sheet data.
"""
from __future__ import annotations

import re

TAKEOFF_TOOLS = ("takeoff", "run_takeoff", "floor_takeoff", "doors_windows_takeoff", "framing_takeoff", "roof_takeoff",
                 "count_takeoff", "trade_takeoff")

_TRADES = (
    ("walls", re.compile(r"\b(walls?|partitions?|framing|drywall|studs?)\b", re.I)),
    ("windows", re.compile(r"\b(windows?|storefronts?|glazing|curtain\s*walls?)\b", re.I)),
    ("doors", re.compile(r"\b(doors?|frames?|hardware|openings?)\b", re.I)),
    ("plumbing", re.compile(r"\b(plumbing|piping|pipe|sanitary|waste|vent|domestic water|water and gas|gas piping|"
                            r"cw|hw|hwr|lavs?|water closets?|urinals?)\b", re.I)),
    ("electrical", re.compile(r"\b(electrical|outlets?|receptacles?|devices?|switch(es)?|lights?|lighting|fixtures?|"
                              r"power|data|fire alarm|low voltage)\b", re.I)),
    ("floors", re.compile(r"\b(floors?|flooring|rooms?|carpet|lvt|vct|tile|base|cove|finish(es)?)\b", re.I)),
)

CHECK = {
    "walls": ("CHECK the wall runs against the sheet quickly: take ONE get_sheet_image overlay:true overview (and tight "
              "crops ONLY on obvious major missed walls or clear false positives like dimension lines, casework, coolers, "
              "or hatch — NEVER call get_sheet_vectors over clean walls already placed by the wall model!). FIX ONLY "
              "genuine misses/errors: propose_missed_items (linear) any major missed wall under the wall condition the "
              "takeoff used (add_condition if none) and withdraw_proposal clear false runs; if the overlay looks clean, "
              "skip vector tracing and summarize immediately. Count walls through glazing; leave out door leaves and openings."),
    "doors": ("CHECK the door counts against the sheet quickly: take ONE get_sheet_image overlay:true overview (do NOT "
              "spam find_text across every room label when the door model already ran!). Every clear door swing (leaf + "
              "arc) with no marker is a MISS; a marker on a cased opening, toilet stall, or non-door is a false positive. "
              "FIX ONLY genuine misses/errors: propose_missed_items (count) missed doors under the door condition "
              "(add_condition 'DR-CHECK' if none) and withdraw_proposal clear false positives; if the overlay looks clean, "
              "summarize immediately. Cased / frameless openings are not doors."),
    "windows": ("CHECK the windows and storefront glazing against the sheet quickly: take ONE get_sheet_image overlay:true "
                "overview (do NOT spam symbol_sweep or find_text when the window model already ran!). Every clear exterior "
                "window or interior storefront/borrowed-lite run with no marker is a MISS; a marker on stairs, hatch, or "
                "non-glazing is a false positive. FIX ONLY genuine misses/errors: propose_missed_items (count) missed "
                "windows/storefronts under the window condition and withdraw_proposal clear false positives; if the overlay "
                "looks clean, summarize immediately."),
    "floors": ("CHECK the rooms against the sheet quickly: take ONE get_sheet_image overlay:true overview (and tight crops "
               "ONLY on flagged qa_spots or obvious misses — NEVER re-trace or call get_sheet_vectors on clean CAD-snapped "
               "vf* floor-model rooms, and do NOT call schedule_facts/room_facts/spec_facts if the receipt already says no "
               "schedule/record is present!). Every labelled room with no floor shape is a MISS; a shape outside the "
               "building or badly merged across a wall is an error. FIX ONLY genuine misses/errors: get_sheet_vectors on a "
               "tight crop per missed room (in parallel), propose_floor_from_walls in one batch, or withdraw_proposal + "
               "re-propose bad rings; if all rooms look clean on the overlay, skip tracing and summarize immediately. Never "
               "flood fill, one-click or auto-detect rooms."),
    "electrical": ("CHECK the device counts against the sheet: read the symbol legend (find_text 'LEGEND' on this sheet "
                   "and the E-sheet with the legend, e.g. E0/E1) and list every device type it shows: receptacles by type "
                   "(duplex, GFI, IG, quad), switches, junction boxes, special-purpose outlets, motor switches, data. Run "
                   "symbol_sweep per legend type (seed one clear example of each), list_candidates and compare with what "
                   "the takeoff counted; get_sheet_image overlay:true. FIX, PLACING FIRST: ONE condition per device TYPE named as "
                   "the legend names it (e.g. 'DUPLEX RECEPTACLE'; reuse one already in TAKEOFF STATE / get_annotations, "
                   "never a second name for the same device, never a condition per height or per code); propose_candidates "
                   "the sure matches into it as soon as each sweep is listed; propose_missed_items (count) a device "
                   "the sweep cannot see, withdraw_proposal markers on no symbol. Resolve the sweep's withheld near-matches "
                   "by looking at them (list_candidates images): each is another legend type (count it there) or not a "
                   "device (leave it); report only the ones you could not tell. If this sheet has no electrical devices, "
                   "say which sheets do. COVER EVERY LEGEND TYPE, not only the common ones: a type with no condition yet "
                   "is a miss. Owner 2026-12-04 (Pizza Hut E2.0) the check missed kitchen-line / equipment-line "
                   "receptacles (by their +48\"/+52\" counter heights), junction boxes ('J', J-box with conduit stub) and "
                   "manual motor starting switches ('Sm'); find_text each legend abbreviation (J, Sm, IG, GFI, WP) on the "
                   "plan and count every hit that is a device. WIRING: a full electrical takeoff also carries the branch "
                   "home runs BY CIRCUIT (A-12, B-27 tags at the home-run arrows), under the conductor/conduit callout the "
                   "sheet prints (e.g. 2#12, 1#12G; 3/4\"C); never match a run to an equipment tag (C-951, U-904) and "
                   "never raise a Decision asking which system a wire run belongs to."),
    "plumbing": ("CHECK every piping system on the sheet, by size: find_text the line-type legend / abbreviations and "
                 "the size callouts (3\"SS, 2\"V, 3/4\"CW, 1/2\"HW, HWR / HWC, 1-1/4\"GAS, CD) and list_systems the plan. "
                 "Owner 2026-12-04 (Pizza Hut P2.0): sanitary was traced but the dashed vents (2\"V, 3\"V), cold, hot and "
                 "hot-water-return water and gas were not taken at all. ONE condition per system + size (e.g. '2\" VENT', "
                 "'3/4\" DOMESTIC COLD WATER'); measure_systems the runs of each into it; propose_missed_items (linear) a "
                 "run the tracer cannot follow. COUNT every fixture / connection tag on the plan, not only the schedule's "
                 "fixtures: the lettered connection tags (A-H, J, M), S-2, WH-1/2, HWC, BFP, ET, RCP, FD/FS/FCO/WCO, each a "
                 "condition named as the sheet prints it, one count per tag (find_text each, propose_missed_items count). "
                 "get_sheet_image overlay:true to confirm; report what you could not read."),
    "generic": ("CHECK what the takeoff placed against the sheet: get_sheet_image overlay:true and get_sheet_vectors / "
                "find_text / symbol_sweep as fits the trade; anything drawn with no takeoff shape is a MISS. FIX: propose "
                "the misses (areas propose_floor_from_walls, lines / counts propose_missed_items, sweep symbols propose_candidates), withdraw clear false "
                "positives."),
}

# every other trade: the check by how the trade is measured (procedures.trades TradeSpec.measure_kind)
CHECK_KIND = {
    "area": ("CHECK the areas against the sheet: get_sheet_image overlay:true and find_text the labels / hatch the legend "
             "names for this trade; every drawn region of the trade (hatch, outline, labelled area) with no area shape "
             "is a MISS, a shape outside it is bad. FIX: get_sheet_vectors on a tight crop per missed region, ring it on "
             "its own drawn edge lines (vector endpoints verbatim), propose_floor_from_walls them in one batch under the trade's "
             "condition (add_condition if none); withdraw_proposal + re-propose bad rings. Never flood fill or "
             "auto-detect."),
    "linear": ("CHECK the runs against the sheet: get_sheet_vectors on the plan area (tight crops, in parallel) and "
               "get_sheet_image overlay:true; every drawn run of the trade (its linetype / layer / labelled line) with no "
               "takeoff line over it is a MISS. FIX: propose_missed_items (linear) each missed run as a line on its drawn path (vector "
               "endpoints verbatim) under the trade's condition (add_condition if none); withdraw_proposal lines on no "
               "drawn run."),
    "count": ("CHECK the counts against the sheet: read the legend / schedule marks for this trade (find_text), run "
              "symbol_sweep per legend symbol and get_sheet_image overlay:true; every symbol or tag with no marker is a "
              "MISS. FIX: propose_candidates the sweep's matches, propose_missed_items (count) a tag the sweep cannot see (one condition per symbol / type), withdraw_proposal "
              "markers on nothing, and report the sweep's withheld near-matches as questions."),
    "volume": ("CHECK the pours against the sheet: get_sheet_image overlay:true and find_text the slab / footing callouts "
               "(thickness, sizes); every drawn slab, footing or pad with no shape is a MISS. FIX: propose it on "
               "its drawn edges (slabs propose_floor_from_walls, footings propose_missed_items linear) under a condition naming its thickness or section; "
               "carry the depth from the callout and say where it came from; withdraw shapes on nothing."),
}

# heights the documents give (owner 2026-12-03: "the tools didn't show any wall heights" left H blank)
HEIGHTS = {
    "walls": "wall height (wall-type legend, building / wall sections, RCP ceiling heights, 'to deck' / '+6\" above ceiling' notes)",
    "wall_finish": "tile / wainscot height (interior elevations, finish schedule 'to 48\" AFF')",
    "casework": "counter / backsplash / casework height (interior elevations, casework details)",
    "electrical": "device mounting heights (the E-sheet legend / general notes / specs, and the +18\"/+48\" printed at devices: set the condition to the most common height and list the devices printed at other heights in the answer; never a condition per height); set mount_height_ft on EVERY device condition, switches included",
    "plumbing": "fixture mounting heights (ADA / mounting notes, fixture schedule, rough-in details); set mount_height_ft on every fixture condition",
}
_HEIGHT_WORDS = (
    ("wall_finish", re.compile(r"\b(wall tile|wainscot|frp|wall finish|backsplash tile)\b", re.I)),
    ("casework", re.compile(r"\b(casework|counters?|backsplash|millwork|cabinets?)\b", re.I)),
    ("plumbing", re.compile(r"\b(plumbing|fixtures? (?:plumbing)|lavs?|lavator(?:y|ies)|water closets?|urinals?|sinks?)\b", re.I)),
)
HEIGHT_STEP = (" HEIGHTS: read the {what} from the documents (sheet_facts / search_record / spec_facts / schedule_facts / "
               "room_facts / find_text, and the RCP / section / elevation sheets) and set it on every condition with "
               "set_condition_height (source = sheet and note). Not in the documents: set the typical figure with "
               "assumed: true and list it as a question. Never leave a height blank; report each height and its source.")


def height_need(what: str, trade: str = "") -> str:
    """Which height a takeoff of these words needs ('' for none)."""
    for name, rx in _HEIGHT_WORDS:
        if rx.search(what or ""):
            return name
    return trade if trade in ("walls", "electrical") else ""


TAIL = (" Conditions: only a tag / legend item the documents print or a plain trade name; reuse an existing condition "
        "with the same tag (any trade) instead of adding another. Re-check ONCE with one more overlay after the fixes, then stop. Do not duplicate shapes already on the sheet "
        "(TAKEOFF STATE / the overlay shows them). Report in short: what the model / takeoff found, what the check added "
        "and removed, the final quantities per condition, and the real open questions (carry the likely choice).")

FALLBACK = ("The takeoff saved nothing on this sheet ({why}). This is NOT the answer: do the takeoff yourself in this "
            "same turn, by hand, on the sheet on screen. FIRST get_annotations for this sheet: a room, run or device "
            "already covered by a shape (accepted or pencil, from any earlier takeoff) is DONE; take off only what no shape "
            "covers, and say what was already there. ")

RETRY = ("A save was refused ({why}). Retry that save ONCE now with the arguments fixed as the error says; if it is "
         "refused again, place the items another way (propose_missed_items / propose_floor_from_walls / propose_candidates) and carry on.")


def trade_of(what: str) -> str:
    for name, rx in _TRADES:
        if rx.search(what or ""):
            return name
    return "generic"


def _receipt(res: dict) -> dict:
    js = res.get("json") if isinstance(res, dict) else None
    return js if isinstance(js, dict) else {}


def saved_nothing(res: dict) -> str:
    """Why a takeoff result placed nothing ('' when it placed something or is waiting on an approval card)."""
    if not isinstance(res, dict):
        return "no result"
    js = _receipt(res)
    if res.get("is_error"):
        return str(js.get("error") or js.get("message") or "the tool failed")[:200]
    status = str(js.get("status") or "")
    if status in ("needs_model_ok", "still_running", "needs_scale"):
        return ""              # an approval card / a running job / a scale ask is its own answer
    if int(js.get("already_on_canvas") or 0) > 0 or js.get("double_counts"):
        return ""              # its finds are on the sheet already: check them, do not redo them by hand
    count = js.get("proposed_count")
    if count is None:
        count = sum(int((r or {}).get("proposed_count") or 0) for r in (js.get("receipts") or []))
        if not js.get("receipts") and status in ("done", "ok", "partial"):
            return ""
    if int(count or 0) > 0:
        return ""
    return status or "nothing proposed"


def review_step(what: str, res: dict, kind: str = "") -> str:
    """The CHECK + FIX instruction the loop adds after the takeoff tool's result ('' when none applies)."""
    if not isinstance(res, dict):
        return ""
    status = str(_receipt(res).get("status") or "")
    if status in ("needs_model_ok", "still_running", "needs_scale"):
        return ""
    trade = trade_of(what)
    why = saved_nothing(res)
    body = CHECK[trade] if trade != "generic" else CHECK_KIND.get(kind or str(_receipt(res).get("measure_kind") or ""),
                                                                  CHECK["generic"])
    doubles = _receipt(res).get("double_counts") or []
    if doubles:
        body = (f"DOUBLE COUNTS FIRST: {len(doubles)} pencil run(s)/count(s) repeat one already on the sheet under the same "
                "condition (the result's double_counts): withdraw_proposal every 'withdraw' id in one call, keep the "
                "'keep' ones, and say how many you removed. ") + body
    need = height_need(what, trade)
    if need:
        body += HEIGHT_STEP.format(what=HEIGHTS[need])
    if why:
        return FALLBACK.format(why=why) + body.replace("CHECK", "FIND", 1) + TAIL
    return "Model first, now check and fix. " + body + TAIL


def kind_of(what: str) -> str:
    """How the trade the words name is measured (area / linear / count / volume), '' when unknown."""
    try:
        from procedures import trades
        for name in trades.for_words(what):
            spec = trades.resolve(name)
            if spec is not None and getattr(spec, "measure_kind", ""):
                return str(spec.measure_kind)
    except Exception:   # noqa: BLE001 - the generic check stands
        pass
    return ""


PLACE_WRITES = ("propose_candidates", "propose_missed_items", "propose_floor_from_walls", "propose_takeoff",
                "propose_symbol_count", "count_takeoff", "roof_takeoff", "floor_takeoff", "framing_takeoff",
                "doors_windows_takeoff", "trace_open_area", "derive_base")
PLACE_NUDGE = ("Nothing is placed on the sheet yet and this is a takeoff. Before answering, place what you have: "
               "propose_candidates the sure symbol_sweep matches (into one condition per type; split by height after), "
               "propose_missed_items the counts / runs you located, propose_floor_from_walls the areas you traced. If "
               "shapes from earlier takeoffs already cover everything, say that with their counts. Then answer.")


def placed_any(results) -> bool:
    """Did this turn put (or find already on the sheet) anything for the takeoff: a successful placing write, or a
    takeoff receipt with proposed / already-present items."""
    for name, res in results or []:
        if not isinstance(res, dict) or res.get("is_error"):
            continue
        js = _receipt(res)
        if name in PLACE_WRITES and name not in TAKEOFF_TOOLS:
            return True
        if name in TAKEOFF_TOOLS or name.endswith("_takeoff"):
            if int(js.get("proposed_count") or 0) > 0 or js.get("already") or js.get("existing_count"):
                return True
    return False


def refused_save(name: str, res: dict) -> str:
    """The one-retry instruction for a refused write ('' for anything else)."""
    if name not in ("propose_takeoff", "propose_symbol_count", "revise_proposal", "add_condition", "propose_missed_items",
                    "propose_candidates", "propose_floor_from_walls", "set_condition_height"):
        return ""
    if not (isinstance(res, dict) and res.get("is_error")):
        return ""
    js = _receipt(res)
    return RETRY.format(why=str(js.get("error") or js.get("message") or "refused")[:200])
