"""Assistant contracts for the exterior and specialty trade suites (trade_suites_api.py), shared with the MCP server.

The same list is stored as agent_runtime/trade_suite_contracts.json, which the agent registry (and so the MCP server) serves exactly as it
serves the estimating contracts (tests/test_trade_suites_api.py keeps the two equal; regenerate the JSON with
``python -c "import trade_suites_tools as t; t.write_contracts()"``). Each tool reads what is already taken off and the
inputs the documents state; propose:true writes pending build-up rows the contractor accepts on the canvas.

Like roof_takeoff and trade_takeoff, these carry no "suite" gate: they stay callable on every project (by name from the
MORE TOOLS index), while the suites decide which project lists them up front (agent_runtime/suite_scope.py) and which
project's reference carries their method (suites/trade_suites.py).
"""
from __future__ import annotations

import json
from pathlib import Path

CONTRACTS = Path(__file__).resolve().parent / "agent_runtime" / "trade_suite_contracts.json"

_COND = {"type": "string", "description": "condition id (beats tag) or finish tag"}
_PROPOSE = {"type": "boolean", "description": "false (default) figures and reports only; true writes the quantities as pending build-up rows on the condition (Accept lands them in the estimate; a re-run updates its own rows)"}
_PENCIL = {"type": "boolean", "description": "default true: pending (pencil) shapes count too; their number is reported per source"}
_WASTE = {"type": "number", "minimum": 0, "maximum": 50, "description": "the company's waste %; absent = the suite allowance, reported as an allowance"}
_PITCH = {"anyOf": [{"type": "number", "minimum": 0, "maximum": 48}, {"type": "string", "maxLength": 40}], "description": "rise per 12 as the documents print it: 6, \"6/12\", \"1/4 per ft\", \"2%\", \"22.5 deg\", \"1:48\""}


def obj(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


TOOLS = [
    {"name": "concrete_card",
     "description": ("Concrete order quantities in ONE call from a pour condition already drawn (the canvas concrete card): kind "
                     "slab (area x thickness: CY with waste, slab edge forms LF, vapor retarder and finish SF), placement (a "
                     "footing / pad drawn as an area: CY, forms SFCA), footing (a run: width_in x depth_in, forms both sides, "
                     "bars continuous) or pad (counted: length_ft x width_ft x depth_ft). Rebar LF from bar spacing both ways "
                     "(area / spacing each way + an edge bar per side) plus lap_pct, weight from the bar size (ASTM A615). "
                     "Thickness / depth from the section or schedule (else the condition's depth), never guessed: a missing "
                     "one is needs_you. propose:true writes pending rows; a row the condition already carries is held."),
     "input_schema": obj({
         "condition": {**_COND, "description": "the concrete pour condition (volume, or counted pads)"},
         "kind": {"type": "string", "enum": ["slab", "placement", "footing", "pad"], "description": "default from the condition: counted = pad, a run = footing, deeper than 1 ft = placement, else slab"},
         "thickness_in": {"type": "number", "exclusiveMinimum": 0, "maximum": 120},
         "waste_pct": _WASTE,
         "bar_size": {"type": "string", "maxLength": 12, "description": "#3 to #11"},
         "spacing_x_in": {"type": "number", "exclusiveMinimum": 0, "maximum": 48},
         "spacing_y_in": {"type": "number", "exclusiveMinimum": 0, "maximum": 48},
         "lap_pct": {"type": "number", "minimum": 0, "maximum": 100},
         "bars": {"type": "integer", "minimum": 1, "maximum": 50, "description": "a continuous footing's bars"},
         "width_in": {"type": "number", "exclusiveMinimum": 0, "maximum": 240},
         "depth_in": {"type": "number", "exclusiveMinimum": 0, "maximum": 240},
         "length_ft": {"type": "number", "exclusiveMinimum": 0, "maximum": 100},
         "width_ft": {"type": "number", "exclusiveMinimum": 0, "maximum": 100},
         "depth_ft": {"type": "number", "exclusiveMinimum": 0, "maximum": 20},
         "include_pencil": _PENCIL, "propose": _PROPOSE}, ("condition",)),
     "method": "POST", "path": "/api/projects/{project_id}/canvas/concrete-card",
     "body": ["condition", "kind", "thickness_in", "waste_pct", "bar_size", "spacing_x_in", "spacing_y_in", "lap_pct", "bars",
              "width_in", "depth_in", "length_ft", "width_ft", "depth_ft", "include_pencil", "propose"],
     "kind": "pencil"},
    {"name": "roof_accessories",
     "description": ("Roofing accessories in ONE call from the roof already taken off (roof_takeoff or traced planes): sloped SF "
                     "and squares with the waste allowance (10%, 15% with hips or valleys, unless waste_pct), true rake / hip / "
                     "valley LF, drip edge (eaves + true rakes), starter (eaves), ridge cap (ridges + true hips), underlayment, "
                     "and ice & water SF from the band widths the spec or code gives. condition is the roof field (plan areas); "
                     "edge LF come from the RF-EAVE / RF-RAKE / RF-RIDGE / RF-HIP / RF-VALLEY linear conditions or the plan LF "
                     "you pass in edges (e.g. what roof_takeoff reported). pitch: the documents' slope callout or the person's "
                     "word, else the field condition's pitch; never guess one (status needs_pitch: raise an RFI)."),
     "input_schema": obj({
         "condition": {**_COND, "description": "the roof field condition (plan-view areas), default RF-FIELD"},
         "pitch": _PITCH,
         "plan_sf": {"type": "number", "minimum": 0, "description": "optional: plan SF stated instead of the condition's areas"},
         "edges": obj({k: {"type": "number", "minimum": 0} for k in ("eave", "rake", "ridge", "hip", "valley")}),
         "edge_conditions": obj({k: {"type": "string"} for k in ("eave", "rake", "ridge", "hip", "valley")}),
         "waste_pct": _WASTE,
         "ice_water": obj({"eave_ft": {"type": "number", "minimum": 0, "maximum": 20},
                           "valley_ft": {"type": "number", "minimum": 0, "maximum": 20}}),
         "include_pencil": _PENCIL, "propose": _PROPOSE}),
     "method": "POST", "path": "/api/projects/{project_id}/canvas/roof-accessories",
     "body": ["condition", "pitch", "plan_sf", "edges", "edge_conditions", "waste_pct", "ice_water", "include_pencil", "propose"],
     "kind": "pencil"},
    {"name": "siding_takeoff",
     "description": ("Siding from the elevations in ONE call: gross and net wall SF, squares, order SF with the waste allowance, "
                     "J / opening trim (windows 4 sides, doors 3), starter along wall bottoms (doors cut out; a wall sitting on "
                     "another gets none), outside / inside corner LF and lap pieces from exposure_in x piece_length_ft. Wall "
                     "faces are the condition's area shapes (gable ends included), openings its deduct shapes and the "
                     "openings_condition's shapes; name the door openings by shape id."),
     "input_schema": obj({
         "condition": {**_COND, "description": "the wall-face condition, default SD-WALL"},
         "openings_condition": {"type": "string", "description": "default SD-OPEN"},
         "door_openings": {"type": "array", "items": {"type": "string"}, "maxItems": 500, "description": "shape ids of the openings that are doors"},
         "outside_corner_condition": {"type": "string", "description": "default SD-OSC"},
         "inside_corner_condition": {"type": "string", "description": "default SD-ISC"},
         "outside_corner_lf": {"type": "number", "minimum": 0}, "inside_corner_lf": {"type": "number", "minimum": 0},
         "waste_pct": _WASTE,
         "exposure_in": {"type": "number", "exclusiveMinimum": 0, "maximum": 24, "description": "lap reveal, inches (product)"},
         "piece_length_ft": {"type": "number", "exclusiveMinimum": 0, "maximum": 40},
         "include_pencil": _PENCIL, "propose": _PROPOSE}),
     "method": "POST", "path": "/api/projects/{project_id}/canvas/siding-takeoff",
     "body": ["condition", "openings_condition", "door_openings", "outside_corner_condition", "inside_corner_condition",
              "outside_corner_lf", "inside_corner_lf", "waste_pct", "exposure_in", "piece_length_ft", "include_pencil", "propose"],
     "kind": "pencil"},
    {"name": "soffit_fascia_takeoff",
     "description": ("Soffit & fascia in ONE call: soffit SF (eave LF x overhang depth, rakes x rake_overhang_in, a depth "
                     "square per outside corner), order SF with the waste allowance, fascia LF (eaves + true rakes with the "
                     "pitch), wall receiver LF and, with vent {attic_sf or attic_condition, ratio 150 | 300, nfa_in2_per_lf}, "
                     "the attic intake net free area and vented soffit LF. Eaves and rakes come from RF-EAVE / RF-RAKE or "
                     "eave_lf / rake_plan_lf. overhang_in is the wall section's depth (wall face to fascia): not dimensioned, "
                     "raise an RFI. condition is where the rows land (add_condition SF-SOFFIT first)."),
     "input_schema": obj({
         "condition": {**_COND, "description": "the soffit condition the rows land on, default SF-SOFFIT"},
         "overhang_in": {"type": "number", "exclusiveMinimum": 0, "maximum": 120},
         "rake_overhang_in": {"type": "number", "exclusiveMinimum": 0, "maximum": 120},
         "pitch": _PITCH,
         "eave_lf": {"type": "number", "minimum": 0}, "rake_plan_lf": {"type": "number", "minimum": 0},
         "eave_condition": {"type": "string"}, "rake_condition": {"type": "string"},
         "outside_corners": {"type": "integer", "minimum": 0, "maximum": 500},
         "waste_pct": _WASTE,
         "vent": obj({"attic_sf": {"type": "number", "exclusiveMinimum": 0}, "attic_condition": {"type": "string"},
                      "ratio": {"type": "number", "exclusiveMinimum": 0}, "intake_share": {"type": "number", "minimum": 0, "maximum": 1},
                      "nfa_in2_per_lf": {"type": "number", "exclusiveMinimum": 0}}, ["ratio"]),
         "include_pencil": _PENCIL, "propose": _PROPOSE}),
     "method": "POST", "path": "/api/projects/{project_id}/canvas/soffit-fascia-takeoff",
     "body": ["condition", "overhang_in", "rake_overhang_in", "pitch", "eave_lf", "rake_plan_lf", "eave_condition",
              "rake_condition", "outside_corners", "waste_pct", "vent", "include_pencil", "propose"],
     "kind": "pencil"},
    {"name": "glazing_takeoff",
     "description": ("Storefront / curtain wall in ONE call, per frame opening traced on an elevation under condition: width, "
                     "height, lites, lite daylight opening, glass SF, vertical and horizontal mullion LF (equal spacing) and "
                     "perimeter sealant, plus totals. grid gives each frame's bays across and rows up as read off the "
                     "elevation; frames not listed use default_bays x default_rows and are named. sightline_in and "
                     "sealant_sides come from the spec (absent: 2\" and 2 beads, reported as carried)."),
     "input_schema": obj({
         "condition": {**_COND, "description": "the frame condition, e.g. GL-SF1"},
         "grid": {"type": "array", "maxItems": 1000, "items": obj({"shape_id": {"type": "string"},
                                                                  "bays": {"type": "integer", "minimum": 1, "maximum": 200},
                                                                  "rows": {"type": "integer", "minimum": 1, "maximum": 200}},
                                                                 ["shape_id", "bays", "rows"])},
         "default_bays": {"type": "integer", "minimum": 1, "maximum": 200},
         "default_rows": {"type": "integer", "minimum": 1, "maximum": 200},
         "sightline_in": {"type": "number", "minimum": 0, "maximum": 24},
         "sealant_sides": {"type": "integer", "minimum": 1, "maximum": 2},
         "include_pencil": _PENCIL, "propose": _PROPOSE}, ["condition"]),
     "method": "POST", "path": "/api/projects/{project_id}/canvas/glazing-takeoff",
     "body": ["condition", "grid", "default_bays", "default_rows", "sightline_in", "sealant_sides", "include_pencil", "propose"],
     "kind": "pencil"},
    {"name": "ceiling_grid",
     "description": ("Acoustical lay-in grid in ONE call from an ACT condition's ceiling areas (ceiling_takeoff first): tiles "
                     "and tiles to order with the waste allowance, main runners (LF and pieces), long and short cross tees, "
                     "hanger wires at the spec spacing and wall angle LF from the areas' perimeters. module is the RCP "
                     "legend's (\"2x2\", \"2x4\"; metric:true for \"600x600\" / \"600x1200\" mm); not stated: raise an RFI "
                     "(status needs_module). Average-density counts: border cuts, perimeter hangers and seismic bracing are "
                     "named as not figured."),
     "input_schema": obj({
         "condition": {**_COND, "description": "the ACT condition, e.g. ACT-1"},
         "module": {"type": "string", "description": "lay-in module as printed WITH its unit: 2x2, 2x4, 24in x 48in, 600x600mm (a bare 600x600 needs metric:true; a bare 24x48 is not read)"},
         "metric": {"type": "boolean"},
         "hanger_spacing_ft": {"type": "number", "exclusiveMinimum": 0, "maximum": 20},
         "main_piece_ft": {"type": "number", "exclusiveMinimum": 0, "maximum": 40, "description": "absent = 12 ft allowance"},
         "waste_pct": _WASTE,
         "area_sf": {"type": "number", "minimum": 0, "description": "optional: stated instead of the condition's areas"},
         "perimeter_lf": {"type": "number", "minimum": 0, "description": "optional: stated wall angle run"},
         "include_pencil": _PENCIL, "propose": _PROPOSE}, ["condition"]),
     "method": "POST", "path": "/api/projects/{project_id}/canvas/ceiling-grid",
     "body": ["condition", "module", "metric", "hanger_spacing_ft", "main_piece_ft", "waste_pct", "area_sf", "perimeter_lf",
              "include_pencil", "propose"],
     "kind": "pencil"},
    {"name": "electrical_rollup",
     "description": ("Electrical material rollup in ONE call from conditions already taken off: per conduit run (linear "
                     "condition, drops and rises included) wire LF = conduit LF x conductors x sets x (1 + slack), couplings "
                     "per conduit stick and straps per support spacing; a box and a plate per device (count condition); "
                     "fixture whip LF. Defaults (3 conductors, 1 set, 10% slack, 10 ft sticks and supports, 6 ft whips) are "
                     "reported as carried: take the real values from the drawings and spec."),
     "input_schema": obj({
         "runs": {"type": "array", "maxItems": 200, "items": obj({
             "condition": {"type": "string"}, "conductors": {"type": "integer", "minimum": 1, "maximum": 50},
             "sets": {"type": "integer", "minimum": 1, "maximum": 50}, "slack_pct": {"type": "number", "minimum": 0, "maximum": 50}},
             ["condition"])},
         "devices": {"type": "array", "maxItems": 200, "items": {"type": "string"}, "description": "count conditions that get a box and plate each"},
         "fixtures": {"type": "array", "maxItems": 200, "items": obj({"condition": {"type": "string"},
                                                                     "whip_ft": {"type": "number", "exclusiveMinimum": 0, "maximum": 100}},
                                                                    ["condition"])},
         "coupling_every_ft": {"type": "number", "exclusiveMinimum": 0, "maximum": 40},
         "strap_every_ft": {"type": "number", "exclusiveMinimum": 0, "maximum": 40},
         "include_pencil": _PENCIL, "propose": _PROPOSE}),
     "method": "POST", "path": "/api/projects/{project_id}/canvas/electrical-rollup",
     "body": ["runs", "devices", "fixtures", "coupling_every_ft", "strap_every_ft", "include_pencil", "propose"],
     "kind": "pencil"},
    {"name": "plumbing_rollup",
     "description": ("Plumbing rollup in ONE call from conditions already taken off: per pipe run (linear condition by system "
                     "and size) hangers at the spec spacing, a fittings allowance per 100 LF and insulation LF; per fixture "
                     "(count condition) the plan count checked against the schedule QTY: the plan count carried, the "
                     "schedule QTY only when nothing is tagged, every difference in needs_you. A run without hanger_every_ft "
                     "is reported as not figured, never assumed."),
     "input_schema": obj({
         "pipes": {"type": "array", "maxItems": 200, "items": obj({
             "condition": {"type": "string"}, "hanger_every_ft": {"type": "number", "exclusiveMinimum": 0, "maximum": 40},
             "fittings_per_100_lf": {"type": "number", "exclusiveMinimum": 0, "maximum": 200}, "insulate": {"type": "boolean"}},
             ["condition"])},
         "fixtures": {"type": "array", "maxItems": 500, "items": obj({"condition": {"type": "string"},
                                                                     "schedule_qty": {"type": "integer", "minimum": 0}},
                                                                    ["condition"])},
         "include_pencil": _PENCIL, "propose": _PROPOSE}),
     "method": "POST", "path": "/api/projects/{project_id}/canvas/plumbing-rollup",
     "body": ["pipes", "fixtures", "include_pencil", "propose"],
     "kind": "pencil"},
]
for _t in TOOLS:
    _t.setdefault("timeout", 60.0)


def contracts() -> dict:
    # agent_tools.bind_contracts stamps each spec's "effects" in place; the shared manifest is the request contract only
    return {"tools": json.loads(json.dumps([{k: v for k, v in t.items() if k != "effects"} for t in TOOLS]))}


def write_contracts() -> None:
    CONTRACTS.write_text(json.dumps(contracts(), indent=1) + "\n")
