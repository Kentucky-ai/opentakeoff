"""Agent tool registry — the in-app assistant's hands.

THIS REGISTRY IS ALSO THE MCP SERVER'S. opentakeoff-mcp (``mcp/app``) lists exactly these tools through
``GET /api/mcp/tools`` and runs them through ``POST /api/mcp/tools/{name}`` (``mcp_api.py``), so the in-app assistant
and an MCP client cannot disagree about what the product can do. The argument shapes were first ported from the
legacy direct-REST ``mcp/server.js`` (removed in opentakeoff-mcp 0.10.0) and keep its names.

One deliberate difference from the MCP's view: ``project_id`` is absent from every
project-scoped input_schema. The chat has an OPEN project whose id is injected
server-side into every call, so the model never picks a project id for a tool and
cannot address one by typing it. It can still CHANGE which project is open, but
only through the workspace tools (``create_project`` / ``open_project``), and every
request they lead to still passes the per-person project gate in main.py, so an
estimator reaches exactly the projects their own board shows.

WORKSPACE MODE. With no project open the model is offered only the ``scoped: False``
tools (``list_projects``, ``create_project``, ``open_project``, ``list_library``):
enough to start or resume a job, not to touch one. ``create_project`` /
``open_project`` return ``project_id`` and the loop re-points every later call of
the turn at it, and the panel follows.

Intake in the chat. ``upload_documents`` reads files off the caller's own disk, which
the chat does not have; ``add_attachments_to_project`` is its chat twin: it saves the
PDFs attached to THIS turn through the same ``/upload`` route the Documents drop zone
uses. ``start_parse`` / ``parse_status`` mirror the MCP pair. ``start_parse`` spends
Kentucky AI hosted models, so it states the estimate first and starts only when the
person has said go (``confirmed``).

Engine-backed reads: ``symbol_sweep`` / ``propose_symbol_count`` / ``trace_line`` / ``get_wall_model``
run the canvas's own JS engines through ``mcp/scripts/engine_cli.mjs`` (the
detect-rooms precedent): Python answers window fetches and reads the documents, the
JS does the geometry, so the assistant counts and models what the estimator's own
canvas does.

Not ported, on purpose: ``upload_documents`` (local file paths — see above). The
set is pinned by tests/test_assistant_parity.py.

``read_room_finish_schedule`` / ``reconcile_rooms`` run the room-schedule reader
(lib/roomFinishTools.js over lib/roomFinishSchedule.js) through engine_cli's
``room-schedule`` mode: Python reads the sheets' text, the JS does the reading, so the
chat answers what the canvas's schedule marquee and the MCP verbs answer.

The flood pair (``trace_room`` / ``detect_rooms``) IS ported as of the #225
layer-aware masking work — the gate that used to sit here ("mcp/trace.js
floods blind without the #180 OCG roles") was discharged with evidence: on the
proof planset the heuristic trace returned a 1 SF tile-grid cell for a 48 SF
restroom; the layer-aware trace returns the room. This surface runs the
VECTOR TIER ONLY (the raster tier needs pngjs, absent from the deployed
tree): the backend converses with mcp/scripts/engine_cli.mjs over
line-delimited JSON — the ladder POLICY stays in tracevec.js/detect.js (one
engine), the DATA (window fetches, incl. the drop-layer truncation retry)
stays in Python. Scan sheets come back "no_vectors", honestly, and the
manual-polygon playbook carries them.

(derive_transitions and the annotate / link_annotation / list_annotations /
mark_verdict / delete_verdict family are ported the same way — engine CLI and
dedicated agent endpoints respectively.)
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import time
import uuid
from contextvars import ContextVar
from typing import Any
from urllib.parse import quote

import config
import suites
from agent_runtime.project_records import SECTIONS as PROJECT_RECORD_SECTIONS
from agent_runtime.tool_effects import bind_contracts
from agent_runtime.validation import ContractViolation, strict_schema, validate_arguments, validate_result
from contextlib import contextmanager

from agent_runtime.budget import BudgetExceeded, current_budget
from agent_runtime.contracts import schema as domain_schema, validate_domain

# Same budgets the MCP server uses: a fast clean error beats a mystery stall.
API_TIMEOUT_S = 30.0
IMAGE_TIMEOUT_S = 90.0
DOC_TIMEOUT_S = 90.0

AGENT_TOKEN_HEADER = "X-Spline-Agent-Token"

_ESTIMATE_WRITES = frozenset({
    "/edit", "/scope-measure", "/container-rounding", "/attic-stock", "/estimating-rules",
    "/general", "/alternates", "/travel-distance", "/corrections", "/rfi", "/questions",
    "/estimate", "/rfq", "/site-walk", "/export", "/scope/merge", "/canvas/commit",
    "/estimate-template/apply", "/conditions/doc-buildup", "/canvas/rebuild-from-documents",
})


def _estimate_write(method: str, path: str) -> bool:
    if method not in ("POST", "PATCH", "DELETE"):
        return False
    tail = path.split("?", 1)[0].split("/api/projects/", 1)[-1].partition("/")[2]
    route = "/" + tail
    return route in _ESTIMATE_WRITES or (route.startswith(("/rfi/", "/questions/", "/apply-template/"))
                                        and len(route.split("/")) == 3)


ADMISSION_RETRIES = 4   # a 429 from the gateway's admission (nothing ran) is retried this many times, Retry-After apart


# One-Click's flood fill is withdrawn from the AGENT surface, as the open-source OpenTakeoff server withdraws it
# (mcp/src/gate.ts, "temporarily gated"): on a real sheet detect_rooms ran minutes and answered bogus rooms. The
# person's own canvas tools (the One-Click click, the browser routes) are not touched; only what an agent can list or
# call is. OPENTAKEOFF_ONE_CLICK=1 puts both back for the bench and lab use, the same switch the open-source server has.
GATED_TOOLS = ("one_click", "detect_rooms")
GATE_MESSAGE = ("one_click and detect_rooms are not available to agents: the flood engine is gated while it is re-validated "
                "(the open-source OpenTakeoff server gates it the same way). Measure a room with trace_room (the wall-network "
                "trace from a seed), floor_takeoff (the room schedule's floors) or measure_polygon (the wall faces you read "
                "from get_sheet_vectors), and look at the result on a get_sheet_image overlay. The canvas One-Click tool stays "
                "with the person.")


def gate_up() -> bool:
    return os.getenv("OPENTAKEOFF_ONE_CLICK", "").strip() != "1"


class ToolError(RuntimeError):
    """A tool call that failed — surfaced to the model as an error tool_result
    so it can adjust, never raised out of the loop."""

class ApprovalRequired(ToolError):
    def __init__(self, payload):
        self.payload = payload
        super().__init__(payload["message"])



class ModelConflict(ToolError):
    """An estimate write refused as stale (409 field_conflict / stale_model_rev). The
    structured payload reaches the model intact (both values and who changed them)."""

    def __init__(self, payload: dict):
        super().__init__(json.dumps(payload, ensure_ascii=False))
        self.payload = payload


# ── shared schema fragments (ported from server.js's zod shapes) ─────────────

_VERTS = {
    "type": "array",
    "minItems": 2,
    "items": {"type": "array", "minItems": 2, "maxItems": 2,
              "items": {"type": "number", "minimum": 0, "maximum": 1}},
    "description": ("sheet-normalized [x,y] pairs, each 0..1 (fraction of the sheet image's "
                    "width/height), origin top-left, y down — off-sheet vertices are rejected, "
                    "never clamped"),
}

_MEASURE_ROLE = {"type": "string",
                 "enum": ["floor_area", "deduct", "linear", "surface_area", "count"]}

_PT = {
    "type": "array", "minItems": 2, "maxItems": 2,
    "items": {"type": "number", "minimum": 0, "maximum": 1},
    "description": "[x,y] sheet-normalized 0..1 point, origin top-left, y down",
}
_NORM_RECT = {"type": "array", "minItems": 4, "maxItems": 4,
              "items": {"type": "number", "minimum": 0, "maximum": 1}}
_SPLITS = {"type": "array", "maxItems": 20, "description": "engine:fills only; source-backed finish split segments", "items": {"type": "array", "minItems": 2, "maxItems": 2, "items": _PT}}
_EXCLUDES = {"type": "array", "maxItems": 20, "description": "engine:fills only; casework exclusion rectangles", "items": _NORM_RECT}

_CROP = {
    "type": "object",
    "description": "normalized page-fraction crop rect (origin top-left, y down); omit for the full page",
    "properties": {k: {"type": "number", "minimum": 0, "maximum": 1} for k in ("x0", "y0", "x1", "y1")},
    "required": ["x0", "y0", "x1", "y1"],
    "additionalProperties": False,
}


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or []}


_RUN_HEIGHT = {"type": "number", "exclusiveMinimum": 0, "maximum": 40,
               "description": "wall-finish run (surface_area) only: its new height in feet; wall SF and openings recomputed"}
_HEIGHT_SOURCE = {"type": "string", "maxLength": 240, "description": "where the height comes from"}
_OPENINGS = {"type": "array", "minItems": 1, "maxItems": 20,
             "description": "door/window openings to deduct from this wall-finish run (wall SF less width x height)",
             "items": _obj({"mark": {"type": "string", "description": "the door or window mark as scheduled, e.g. 108"},
                            "w_ft": {"type": "number", "exclusiveMinimum": 0, "description": "only when no schedule sizes it"},
                            "h_ft": {"type": "number", "exclusiveMinimum": 0, "description": "only when no schedule sizes it"},
                            "source": {"type": "string", "description": "the sheet and note that size it (with w_ft/h_ft)"}},
                           ["mark"])}


# A Decisions citation (questions_api.py): the same normalized page frame find_text returns.
_CITATION = _obj({
    "sheet_id": {"type": "string", "description": "sheet key \"file.pdf#page\""},
    "sheet_label": {"type": "string", "description": "e.g. A300"},
    "bbox_norm": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4,
                  "description": "[x0,y0,x1,y1] page fractions, top-left origin — the region to frame"},
    "highlights": {"type": "array", "items": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
                   "description": "exact boxes to paint (the conflicting words)"},
    "text": {"type": "string"}, "ref": {"type": "string", "description": "e.g. '09 6519 §2.3.H p.6'"},
})


_SWEEP_PROPS = {
    "region": {"type":"array","minItems":4,"maxItems":4,"items":{"type":"number","minimum":0,"maximum":1},
               "description":"Optional bounded search [x0,y0,x1,y1] on each target sheet; must contain the seed. Outside remains explicitly unsearched. Use for dense sheets or one plan view, never claim a whole-sheet count from it."},
    "sheet_id": {"type": "string", "description": "the sheet the seed instance is ON (get_annotations sheet key)"},
    "seed": _obj({
        "rect": {"type": "array", "minItems": 4, "maxItems": 4, "items": {"type": "number", "minimum": 0, "maximum": 1},
                 "description": "[x0,y0,x1,y1] page fractions TIGHT around ONE whole symbol instance — segments crossing the edge are not the symbol"},
        "point": {**_PT, "description": "[x,y] page fractions ON the symbol's linework — click-to-seed: the connected ink cluster under it becomes the seed"},
    }),
    "scope": {"type": "string", "enum": ["sheet", "all"],
              "description": "'sheet' (default) = the seed's sheet; 'all' = every sheet of the project's source PDFs, superseded revisions skipped"},
    "sheet_ids": {"type": "array", "minItems": 1, "maxItems": 200, "items": {"type": "string"},
                  "description": "explicit sheet list to count on (overrides scope). Include the seed's sheet to count there too"},
    "max_sheets": {"type": "integer", "minimum": 1, "maximum": 200, "description": "scope:'all' cap (default 40) — the rest come back in `remaining`"},
    "rotations": {"type": "boolean", "description": "search 90/180/270 degree placements (default true)"},
    "mirror": {"type": "boolean", "description": "search mirrored placements (default true)"},
    "tol_px": {"type": "number", "minimum": 0.5, "maximum": 6, "description": "endpoint tolerance in canvas px (2 px per point; default 2)"},
    "engine": {"type": "string", "enum": ["v1", "v2"],
               "description": ("'v2' (default) = Precise, the engine the canvas Symbol tool sweeps with: text-layer masking, pen gate (a "
                               "look-alike in another pen comes back as a question), stretch/shear fitting, counter-examples (exclude). "
                               "'v1' = the long-standing standard search, only when you name it")},
    "affine": {"description": ("Precise's bounded stretch/shear refinement — placements drawn slightly squashed, "
                               "skewed or at an odd angle are fitted and disclosed per row (transform). On by default (the canvas "
                               "setting); false turns it off, or {max_stretch (1-3, default 1.5), max_shear_deg (0-30, default 10)}"),
               "anyOf": [{"type": "boolean"},
                         _obj({"max_stretch": {"type": "number", "minimum": 1, "maximum": 3},
                               "max_shear_deg": {"type": "number", "minimum": 0, "maximum": 30}})]},
    "variant_guard": {"type": "boolean", "description": ("false = count RICHER VARIANTS (full recall of the seed plus extra ink — "
                                                         "a register against a grille seed) as matches, each disclosing its extra "
                                                         "ink. Default: richer variants are withheld as questions")},
    "exclude": {"type": "array", "maxItems": 8, "items": {"type": "array", "minItems": 4, "maxItems": 4,
                                                          "items": {"type": "number", "minimum": 0, "maximum": 1}},
                "description": ("COUNTER-EXAMPLES on the seed's sheet: [x0,y0,x1,y1] page-fraction boxes "
                                "around look-alikes that are NOT the symbol. The engine works out what tells each apart (extra ink, "
                                "or a line through it) and turns away every placement that carries it, on every sheet — listed per "
                                "sheet in `rejected`")},
}


# ── the registry ─────────────────────────────────────────────────────────────
# Entry keys:
#   name, description, input_schema  → what the model sees
#   method, path                     → the backend endpoint (format template)
#   path_args                        → arg names substituted into `path` (URL-quoted)
#   query                            → {arg name: query param name}
#   query_obj                        → {arg name: (subkeys…)} — object flattened to query params
#   body                             → arg names carried in the JSON body
#   pick                             → response key to return instead of the whole payload
#   view                             → named post-processor (see _VIEWS)
#   scoped                           → False for the handful of endpoints with no project in the path
#   kind                             → read | pencil | write | binary
#
# kind is the legacy presentation axis; typed effects describe attempted work:
#   read    nothing changes
#   pencil  a PROPOSAL — server-stamped reviewed:False, waiting on a human Accept
#   write   lands directly (config, RFIs, corrections, scope hygiene)
#   binary  renders a document; the executor returns a link, never the bytes

_RECORD_PATH = "/api/projects/{project_id}/record-answer"
_RECORD_NOTE = (" Answers from the project record (every indexed schedule, legend, tag, room, sheet, spec section and "
                "condition, linked once with sources); status ok | partial | not_in_record. Recite it with its sources; "
                "on not_in_record say so, and use next_read only if the person wants the drawings checked.")
# The project record's answers come first in every suite (2026-10-27, B1: the agent looks in one place and recites).
RECORD_TOOLS: list[dict[str, Any]] = [
    {
        "name": "lookup_mark",
        "description": ("Everything about one code or mark (finish code CPT-2, fixture or equipment mark, door or window "
                        "mark, hardware set): its row in every schedule with all cells, its legend entry, its "
                        "specification section and products, the rooms and sheets that use it, the conditions and "
                        "quantities on it, and conflicts or unresolved items." + _RECORD_NOTE),
        "input_schema": _obj({"mark": {"type": "string", "minLength": 1, "maxLength": 60,
                                       "description": "the code or mark as the person wrote it (CPT-2, cpt2, RTU-1, 102)"}},
                             ["mark"]),
        "method": "GET", "path": _RECORD_PATH, "query_fixed": {"op": "lookup_mark"}, "query": {"mark": "q"},
        "kind": "read", "result_limit": 16000,
    },
    {
        "name": "room_facts",
        "description": ("One room or a group of rooms by number (A206), name with level words (\"second-floor break "
                        "room\"), range (A104-A107) or kind (\"restrooms\", \"second-floor offices\"): finishes by family "
                        "(floor, base, wall, paint, ceiling) with how each is linked, finish callouts printed near it that "
                        "the record could not tie to a room, one-letter twins of its codes, its room finish schedule row, "
                        "printed vs measured area, doors, ceiling, sheets and notes; a group adds the rooms grouped by "
                        "finishes. A miss lists candidates." + _RECORD_NOTE),
        "input_schema": _obj({"room": {"type": "string", "minLength": 1, "maxLength": 200,
                                       "description": "room number (A206, 110), range, name or kind, as the person wrote it"},
                              "topic": {"type": "string", "enum": ["floor", "base", "wall", "paint", "ceiling", "area",
                                                                   "door", "scope", "finish"]}}, ["room"]),
        "method": "GET", "path": _RECORD_PATH, "query_fixed": {"op": "room_facts"}, "query": {"room": "q", "topic": "topic"},
        "kind": "read", "result_limit": 16000,
    },
    {
        "name": "door_facts",
        "description": ("One door by mark: its door schedule row (type, size, material, frame, rating), its hardware set "
                        "with the hardware schedule rows and the specification section (08 71 00) text that lists the "
                        "set's contents, and the rooms it opens into." + _RECORD_NOTE),
        "input_schema": _obj({"door": {"type": "string", "minLength": 1, "maxLength": 40}}, ["door"]),
        "method": "GET", "path": _RECORD_PATH, "query_fixed": {"op": "door_facts"}, "query": {"door": "q"},
        "kind": "read", "result_limit": 12000,
    },
    {
        "name": "project_status",
        "description": ("What's left: the bid-readiness checklist beside the project record's open review items "
                        "(conflicts, codes with no definition, rooms with no finish, missing scales) and any source the "
                        "index could not read." + _RECORD_NOTE),
        "input_schema": _obj({}),
        "method": "GET", "path": _RECORD_PATH, "query_fixed": {"op": "project_status"}, "kind": "read",
        "result_limit": 12000,
    },
    {
        "name": "get_record",
        "description": ("One project record entity by id (code:CPT-2, room:A206, opening:102, sheet:<sheet_id>, "
                        "spec:09 68 13, schedule:<id>) or by its key or label: its facts, every link one hop with the "
                        "other end and its source, conflicts and unresolved items." + _RECORD_NOTE),
        "input_schema": _obj({"entity": {"type": "string", "minLength": 1, "maxLength": 200}}, ["entity"]),
        "method": "GET", "path": _RECORD_PATH, "query_fixed": {"op": "get_record"}, "query": {"entity": "q"},
        "kind": "read", "result_limit": 16000,
    },
    {
        "name": "search_record",
        "description": ("Search the project record's keys, labels and aliases (exact key first). kinds narrows it: a "
                        "comma list of sheet, room, opening, code, schedule, row, legend, note, spec, condition, quantity, "
                        "hardware_set, scope_key." + _RECORD_NOTE),
        "input_schema": _obj({"text": {"type": "string", "minLength": 1, "maxLength": 200},
                              "kinds": {"type": "string", "maxLength": 200}}, ["text"]),
        "method": "GET", "path": _RECORD_PATH, "query_fixed": {"op": "search_record"}, "query": {"text": "q", "kinds": "kinds"},
        "kind": "read", "result_limit": 8000,
    },
    {
        "name": "project_review",
        "description": ("The project record's open review list: conflicts between documents (schedule vs legend, spec vs "
                        "schedule, printed vs measured area, revisions) and unresolved items (codes with no row, near "
                        "keys, rooms with no finish, doors with no hardware set, missing callout targets)." + _RECORD_NOTE),
        "input_schema": _obj({}),
        "method": "GET", "path": _RECORD_PATH, "query_fixed": {"op": "project_review"}, "kind": "read",
        "result_limit": 16000,
    },
    {
        "name": "correct_record",
        "description": ("Propose a correction to the project record when the person says a record fact is wrong (\"CPT-2 "
                        "in A206 is wrong, it's LVT-1\", \"PFT-2 is a typo for PTF-2\"): field defined_by / finish / "
                        "hardware / specified_in / references / code / scale, or any fact name; value is the entity id "
                        "or the value. Returns a review card; NOTHING changes until the person confirms it. Never call "
                        "it on your own guess."),
        "input_schema": _obj({"entity_id": {"type": "string", "minLength": 3, "maxLength": 200,
                                            "description": "record entity id, e.g. code:PFT-2, room:A206"},
                              "field": {"type": "string", "pattern": "^[a-z_][a-z0-9_.]*$", "maxLength": 60},
                              "value": {"type": "string", "maxLength": 400,
                                        "description": "an entity id (code:PTF-2) for a link field, else the value"},
                              "reason": {"type": "string", "maxLength": 400,
                                         "description": "what the person said, in their words"}},
                             ["entity_id", "field", "value"]),
        "method": "POST", "path": "/api/projects/{project_id}/record/correct-request", "kind": "pencil",
        "body": ("entity_id", "field", "value", "reason"),
    },
    {
        "name": "spec_facts",
        "description": ("Specification answers in one call, by section number (09 51 13), title words, product, code "
                        "(ACT-1) or topic (\"ceiling tile NRC\", \"interior paint\", \"hardware set 4\"): the section(s), "
                        "from a project manual or printed on drawing sheets, with the relevant clauses quoted with their "
                        "sheet or page and box, the products (basis of design, manufacturers, the code each is for), the "
                        "linked codes, schedule rows, sheets, keynotes and hardware sets, the conflicts (schedule product "
                        "vs spec, a spec item no drawing uses, articles printed twice) and where the set's specifications "
                        "are (coverage). On not_in_record it says whether the set has any specification at all and lists "
                        "the drawings' printed section citations." + _RECORD_NOTE),
        "input_schema": _obj({"query": {"type": "string", "minLength": 1, "maxLength": 200,
                                        "description": "the person's words: a section number, code, product or topic"}},
                             ["query"]),
        "method": "GET", "path": _RECORD_PATH, "query_fixed": {"op": "spec_facts"}, "query": {"query": "q"},
        "kind": "read", "result_limit": 16000,
    },
    {
        "name": "schedule_facts",
        "description": ("A schedule's rows with all cells, the row count, counts by type column and by hardware set, "
                        "quantity totals, conflicts and one-letter twins, and the table's region: \"how many doors are on "
                        "the door schedule\", \"list the light fixture types\", \"what hardware sets\", \"what's on panel "
                        "B\", \"what are the exhaust fans\". query: the person's words (a kind, a title or a panel name)."
                        + _RECORD_NOTE),
        "input_schema": _obj({"query": {"type": "string", "minLength": 1, "maxLength": 200},
                              "want": {"type": "string", "enum": ["rows", "count", "types", "hardware"]}}, ["query"]),
        "method": "GET", "path": _RECORD_PATH, "query_fixed": {"op": "schedule_facts"}, "query": {"query": "q", "want": "want"},
        "kind": "read", "result_limit": 16000,
    },
    {
        "name": "count_facts",
        "description": ("What is already counted for a count ask (\"count the plumbing fixtures on the second floor\", "
                        "\"how many C3 in the classrooms\"): canvas conditions and quantities on the sheets the ask points "
                        "at, the printed tags the record holds by sheet and room, scheduled counts. Writes nothing: when "
                        "nothing is taken off it says so, and the takeoff (takeoff) runs only if the person asks for "
                        "it." + _RECORD_NOTE),
        "input_schema": _obj({"query": {"type": "string", "minLength": 1, "maxLength": 200}}, ["query"]),
        "method": "GET", "path": _RECORD_PATH, "query_fixed": {"op": "count_facts"}, "query": {"query": "q"},
        "kind": "read", "result_limit": 12000,
    },
    {
        "name": "sheet_facts",
        "description": ("Which sheets: by discipline, level and title words (\"the electrical sheets\", \"second floor "
                        "plans\", \"which sheet is the RCP\"), or the sheets a schedule, mark or room is on (\"which "
                        "sheet has the door schedule and which the panel schedules\")." + _RECORD_NOTE),
        "input_schema": _obj({"query": {"type": "string", "minLength": 1, "maxLength": 200}}, ["query"]),
        "method": "GET", "path": _RECORD_PATH, "query_fixed": {"op": "sheet_facts"}, "query": {"query": "q"},
        "kind": "read", "result_limit": 12000,
    },
    {
        "name": "project_facts",
        "description": ("What the set prints about a topic, read from every sheet's visible text and tabulations: code "
                        "data (construction type, occupancy, occupant loads, sprinklered, building / scope areas, "
                        "stories), structural design criteria (live / dead / snow / wind / seismic loads, soil bearing, "
                        "concrete and masonry strengths, rebar and steel grades), electrical service and panel totals, "
                        "fire-protection design data, site data, scope statements, and each sheet's issue, revisions "
                        "and stamps (NOT RELEASED FOR CONSTRUCTION, FOR REFERENCE ONLY). topic is a name or plain words "
                        "(\"occupant load second floor\", \"soil bearing\", \"issue status\"). Each fact has its sheet, "
                        "box and printed quote; different values printed for one topic come back as conflicts — state "
                        "both, never pick one." + _RECORD_NOTE),
        "input_schema": _obj({"topic": {"type": "string", "minLength": 1, "maxLength": 200,
                                        "description": "a topic name (occupant_load, construction_type, stamp) or the "
                                                       "person's words"}}, ["topic"]),
        "method": "GET", "path": _RECORD_PATH, "query_fixed": {"op": "project_facts"}, "query": {"topic": "q"},
        "kind": "read", "result_limit": 14000,
    },
]

TOOLS: list[dict[str, Any]] = [
    *RECORD_TOOLS,
    {
        "name": "discover_tools",
        "description": "Discover the current permitted tool catalog or a named bundle. Use q to rank tool capabilities locally, or an exact tool name for recovery; this searches tool metadata, not project sources. Clear q to browse every authorized tool. Page with next_offset until complete. Returned descriptions and input schemas retain their warnings. Discovered tools become available on the next model round; discovery does not authorize execution or override actor, suite, source, approval or spending checks.",
        "input_schema": domain_schema("discover_tools", "input"),
        "method": "GET", "path": "/api/assistant/tool-catalog", "scoped": False,
        "handler": "tool_catalog", "kind": "read", "result_limit": 24000,
    },
    {
        "name": "takeoff_method",
        "description": ("THE MEASURING METHOD for a kind of takeoff, loaded once per conversation before its first shape: "
                        "kind floor (room and finish areas traced from the drawing's own wall faces), wall_tile (wall tile "
                        "and wall finishes, from the interior elevations at their own scale), base (base and transitions as "
                        "open runs), doors_windows (the schedules against every plan, every opening located, misses fixed, "
                        "counts reconciled) or general (ANY other takeoff: counts, lines, areas, e.g. plumbing fixtures, "
                        "ceilings, devices, framing). Load it before a doors/windows or other trade takeoff too: it is how "
                        "an expert estimator checks the whole set. It reads nothing from the project; it returns the steps "
                        "and this company's own rules (Settings) for that kind."),
        "input_schema": _obj({"kind": {"type": "string", "enum": ["floor", "wall_tile", "base", "doors_windows", "general"]}}, ["kind"]),
        "method": "GET", "path": "/api/projects/{project_id}/takeoff-method",
        "handler": "takeoff_method", "kind": "read", "result_limit": 10000,
    },
    # ── reading the project ──────────────────────────────────────────────────
    {
        "name":"get_estimate_proposals",
        "description":"Read pending estimate pencil proposals in small pages (default5); follow next_offset until has_more:false before making completeness claims. Filter entity_kind/entity_id for an exact draft, e.g. model_setting/document_reading for selected-page reader facts. A proposal_saved response means saved suggestions; accepted quantities and prices change only after human review in the app.",
        "input_schema":_obj({"offset":{"type":"integer","minimum":0},
            "limit":{"type":"integer","minimum":1,"maximum":20},
            "entity_kind":{"type":"string","maxLength":80,"pattern":"^[a-z_]+$"},
            "entity_id":{"type":"string","minLength":1,"maxLength":256}}),
        "method":"GET","path":"/api/projects/{project_id}/estimate-proposals","kind":"read",
        "query":{key:key for key in ("offset","limit","entity_kind","entity_id")},"result_limit":32000,
    },
    {
        "name":"read_costbook_records",
        "description":"Read exact current company material/equipment costs, labor classes, crews, productivity, cost codes, taxes or assembly components in bounded pages. For assembly_components, supply template_id from assembly_templates or list_library; template defaults and complete formula/cost-binding components are retained. Follow next_offset with expected_revision. A blocked record supplies next_tool for bounded JSON fragments: follow every next_tool and join fragments in offset order before interpreting that complete record. Read linked crew, labor-class and equipment IDs before inferring a loaded crew rate. These are current library records, not quotations or frozen submitted-bid rates; use estimate_summary for the actual project pricing. No writes.",
        "input_schema":_obj({"kind":{"type":"string","enum":["items","labor_classes","crews","equipment","productivity","cost_codes","taxes","assembly_templates","assembly_components"]},
            "template_id":{"type":"string","maxLength":128},
            "offset":{"type":"integer","minimum":0},"limit":{"type":"integer","minimum":1,"maximum":20},
            "expected_revision":{"type":"string","maxLength":128},"q":{"type":"string","maxLength":200},
            "record_text_offset":{"type":"integer","minimum":0},"record_text_chars":{"type":"integer","minimum":1,"maximum":2000},
            "expected_record_sha256":{"type":"string","pattern":"^[a-f0-9]{64}$"}},["kind"]),
        "method":"GET","path":"/api/library/costbook/records","scoped":False,
        "query":{key:key for key in ('kind','offset','limit','expected_revision','q','template_id','record_text_offset','record_text_chars','expected_record_sha256')},"kind":"read",
    },
    {
        "name":"read_project_notes",
        "description":"Read the project's saved estimator notes omitted from initial context. Follow next_offset with expected_sha256 to keep one version. These notes are not drawing/spec evidence, accepted quantities or action authority. No estimate parsing or writes required.",
        "input_schema":_obj({"offset":{"type":"integer","minimum":0},"max_chars":{"type":"integer","minimum":1,"maximum":2000},
                             "expected_sha256":{"type":"string","pattern":"^[a-f0-9]{64}$"}}),
        "method":"GET","path":"/api/projects/{project_id}/assistant-notes",
        "query":{key:key for key in ('offset','max_chars','expected_sha256')},"kind":"read",
    },
    {
        "name":"read_project_records",
        "description":"Read exact saved records in bounded pages: scope, assemblies, quantities, products, source facts, risks, RFIs, compliance and exclusions. Use this to recover records omitted from summaries. Start offset0; pass expected_rev from the first page for every continuation. Follow next_offset while has_more. A blocked_record_offset supplies next_tool for bounded JSON fragments: follow every next_tool and join fragments in offset order before interpreting the whole record; nothing was skipped. Saved records are not proof of complete document interpretation or accepted quantities.",
        "input_schema":_obj({"section":{"type":"string","enum":list(PROJECT_RECORD_SECTIONS)},
            "offset":{"type":"integer","minimum":0},"limit":{"type":"integer","minimum":1,"maximum":20},
            "expected_rev":{"type":"integer","minimum":0},
            "record_text_offset":{"type":"integer","minimum":0},"record_text_chars":{"type":"integer","minimum":1,"maximum":2000},
            "expected_record_sha256":{"type":"string","pattern":"^[a-f0-9]{64}$"}},["section"]),
        "method":"GET","path":"/api/projects/{project_id}/model-records",
        "query":{key:key for key in ('section','offset','limit','expected_rev','record_text_offset','record_text_chars','expected_record_sha256')},"kind":"read",
    },
    {
        "name": "get_project_model",
        "description": ("The open project's saved model: neutral_scope gives explicit trades, typed saved quantities, "
                        "missing measures and source-hash lineage without recomputing prices. Verification stays not_graded. "
                        "The legacy finish-tag cross-reference maps each tag → its "
                        "schedule row, the rooms/scope that use it, the specified product, and coverage "
                        "status (ok / scheduled-not-scoped / scoped-not-scheduled). Empty finish tags do not prove no other-trade or source content."),
        "input_schema": _obj({}),
        "method": "GET", "path": "/api/projects/{project_id}/cross-reference", "kind": "read",
        "view": "project_model", "result_limit": 16000,
    },
    {
        "name": "read_project_info",
        "description": ("Read the project information the plans print (cover sheet and title blocks): jobsite address, "
                        "architect, building owner and plan date, each with its sheet and label, beside what the project "
                        "carries now; plus the cover's project directory (every role heading — architect, client, civil, structural, MEP, "
                        "landscape, contractor — with the firm, address, person and contact printed under it) and its "
                        "project data lines (ADDRESS:, SQUARE FOOTAGE:, OCCUPANCY:, CONSTRUCTION TYPE: ...). strong = printed under the project's own label (PROJECT ADDRESS, ARCHITECT, OWNER, "
                        "DATE); a weak read (a bare ADDRESS, an address on the cover with no label) may be the owner's or "
                        "architect's office: show it to the person, never write it unasked. Free; reads only."),
        "input_schema": _obj({}),
        "method": "GET", "path": "/api/projects/{project_id}/project-info/from-plans", "kind": "read",
    },
    {
        "name": "fill_project_info",
        "description": ("Fill the project's EMPTY address / architect / building owner / plan date from what the plans print "
                        "under those labels (the strong reads of read_project_info). A typed value is never overwritten. "
                        "Use it when the person asks to fill in the project info; report what was filled and from which "
                        "sheet, and name any weak candidate for them to confirm."),
        "input_schema": _obj({}),
        "method": "POST", "path": "/api/projects/{project_id}/project-info/from-plans", "kind": "write",
    },
    {
        "name": "set_project_info",
        "description": ("Set project information the person gives you (or confirms): jobsite address, architect, building "
                        "owner, plan date, and who the proposal goes to (gc, gc_attn, gc_email, gc_phone, gc_address). "
                        "Only the fields sent change. Never overwrite a value the person typed unless they ask for the change."),
        "input_schema": _obj({k: {"type": "string", "maxLength": 300} for k in (
            "address", "architect", "building_owner", "plan_date", "gc", "gc_attn", "gc_email", "gc_phone", "gc_address")}),
        "method": "POST", "path": "/api/projects/{project_id}/project-info",
        "body": ("address", "architect", "building_owner", "plan_date", "gc", "gc_attn", "gc_email", "gc_phone", "gc_address"),
        "kind": "write",
    },
    {
        "name": "rename_project",
        "description": ("Rename the project: the name on the bid board, the project header and every export (the "
                        "board's and the project header's Rename). Use it when the person asks for a new name. Only "
                        "the name changes: the project id, its files and its work stay as they are. The GC, address, "
                        "architect, owner, plan date and proposal addressee are set_project_info."),
        "input_schema": _obj({"name": {"type": "string", "minLength": 1, "maxLength": 200,
                                       "description": "the new project name, as the person gave it"}}, ["name"]),
        "method": "PATCH", "path": "/api/projects/{project_id}", "body": ("name",), "kind": "write",
    },
    {
        "name": "resolve_materials",
        "description": ("Flooring material preferences and mapped vendor families for a flooring build-up row: "
                        "{recommended: the company preference ladder for the flooring/category, order verbatim; "
                        "catalog: vendor families that fit}. Other trades use their company assemblies and cost bindings; this Flooring vocabulary does not classify their products. An empty "
                        "catalog beside a populated recommended is the answer, not breakage. An empty result "
                        "returns known_categories — pick from it and retry rather than concluding 'no requirement'."),
        "input_schema": _obj({
            "category": {"type": "string", "description": "build-up row category, e.g. adhesive, mortar, membrane, transition (setting_material resolves flooring-aware)"},
            "flooring": {"type": "string", "description": "flooring type context, e.g. lvt, ceramic, carpet_tile"},
            "q": {"type": "string", "description": "free-text filter"},
        }),
        "method": "GET", "path": "/api/materials/for-category", "scoped": False,
        "query": {"category": "category", "flooring": "flooring", "q": "q"}, "kind": "read",
    },
    {
        "name": "get_annotations",
        "description": ("The Takeoff Canvas annotation set: sheets (with scales as units_per_px), conditions "
                        "(finish tag + build-up), and shapes (verts_norm geometry). Read this BEFORE proposing "
                        "anything — you need real sheet_ids and condition_ids. On a big project DON'T pull the "
                        "whole doc: summary:true returns sheets + conditions + shape counts with no geometry; "
                        "summary:true WITH a sheet_id or condition also lists those shapes' ids, SF, bounding boxes "
                        "and review state (no vertices) — the way to find a shape id to withdraw or check. "
                        "Then filter by sheet_id or condition for the geometry you actually need. Use compact_shapes:true for current geometry/review states without build-up or edit history; page with offset/limit. Match IDs, not quantities or array positions."),
        "input_schema": _obj({
            "summary": {"type": "boolean", "description": "true = sheets + conditions + shape COUNTS only, no geometry — the cheap orientation call"},
            "sheet_id": {"type": "string", "description": "only shapes on this sheet (sheets list trimmed to match)"},
            "condition": {"type": "string", "description": "only shapes of this condition (finish tag or condition id)"},
            "compact_shapes": {"type": "boolean", "description": "paged current geometry + saved review evidence; excludes build-up/edit history, default20 shapes"},
            "shape_ids": {"type": "array", "minItems": 1, "maxItems": 200, "items": {"type": "string"}},
            "offset": {"type": "integer", "minimum": 0, "description": "page start: compact_shapes paging, or with summary + a filter the shape index page (next_offset from the last page)"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100},
        }),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/annotations",
        "view": "annotations", "kind": "read", "result_limit": 16000,
    },
    {
        "name": "read_sheet_text",
        "description": ("READ a sheet's text layer — what a region actually SAYS (finish-schedule rows, general "
                        "notes, dimension strings, legends) as lines with normalized bboxes in the same frame as "
                        "get_sheet_image. Far cheaper and more accurate than reading text out of a rendered crop. "
                        "q returns the matching lines, each with `near`: the lines printed within a few text heights of it (a room "
                        "tag's finish and ceiling height, the value beside a label). In a legend or table `near` can be a "
                        "neighbouring entry's: it is not that entry's definition. "
                        "For an exact product code q (e.g. WB-1), legend_lookup also returns bounded "
                        "literal definition excerpts when available. Use only that entry's fields; "
                        "ambiguous/incomplete/not_located means inspect the source, never borrow "
                        "a neighboring product's style, SKU or blank value. "
                        "Locate a code, then read a padded crop without q or inspect get_sheet_image to read "
                        "the complete legend entry. Empty filtered results do not prove missing text, a scan "
                        "or absent requirements. sheet_context carries separate cited whole-sheet notes; read their conditions and exceptions. "
                        "Related indexed_rows may come from another current drawing when this sheet has no matching table; each retains its own source. "
                        "Check coverage. A sheet title is not a contents inventory."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "sheet key \"file.pdf#page\" — any source page, calibrated or not"},
            "crop": _CROP,
            "q": {"type": "string", "description": "case-insensitive substring filter over line text"},
            "ocr": {"type":"string", "enum":["off","auto","on"], "description":"auto uses indexed OCR/ink words or a bounded native fallback; every word states its source"},
            "max_lines": {"type": "integer", "minimum": 1, "maximum": 800, "description": "cap returned lines (default 800)"},
        }, ["sheet_id"]),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/sheet-lines",
        "query": {"sheet_id": "sheet", "q": "q", "max_lines": "max_lines", "ocr":"ocr"},
        "query_obj": {"crop": ("x0", "y0", "x1", "y1")}, "kind": "read", "timeout": 80, "result_limit": 12000,
    },
    {
        "name": "verify_drawing_evidence",
        "description": "Re-read current drawing evidence IDs from read_sheet_text or its legend_lookup. Supply the original source_sha256, sheet and original code q for legend entries. Changed sources refuse409. Returns exact literal text/boxes; this verifies observation identity, never OCR accuracy, product grouping or semantic completeness. Cite these records; do not invent missing values.",
        "input_schema": _obj({"sheet_id":{"type":"string"},"source_sha256":{"type":"string","pattern":"^[a-f0-9]{64}$"},
            "evidence_ids":{"type":"array","minItems":1,"maxItems":20,"items":{"type":"string","pattern":"^(line|entry)_[a-f0-9]{64}$"}},"q":{"type":"string","maxLength":120}},["sheet_id","source_sha256","evidence_ids"]),
        "method":"GET","path":"/api/projects/{project_id}/canvas/source-evidence",
        "query":{"sheet_id":"sheet","source_sha256":"source_sha256","evidence_ids":"evidence_ids","q":"q"},"kind":"read","timeout":120,
    },
    {
        "name": "find_text",
        "description": ("Search a sheet's TEXT LAYER — deterministic locate, no vision. Room numbers and labels "
                        "on a CAD-exported plan are text with exact positions; this finds them by lookup instead "
                        "of hunting a raster. Returns each match's normalized bbox and center. On a scanned page with "
                        "no text layer it searches the plan index's OCR words instead (text_source:'ocr'; check digits "
                        "on a crop). count: 0 for text you can SEE in a render = no text layer and no OCR hit."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "sheet key — any page of an uploaded source"},
            "q": {"type": "string", "minLength": 1, "description": "text to find — a room number ('116'), label ('RECEPTION'), or note fragment; case-insensitive"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 500, "description": "max matches (default 200)"},
        }, ["sheet_id", "q"]),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/sheet-text",
        "query": {"sheet_id": "sheet", "q": "q", "limit": "limit"}, "kind": "read", "result_limit": 12000,
    },
    {
        "name": "search_drawings",
        "description": ("Search drawing sources only (classified specification books are excluded and disclosed). Search EVERY plan sheet's text layer at once — which sheets a finish code ('CPT-2'), "
                        "room name, keynote or spec reference appears on. Each match comes back with its sheet_id, "
                        "normalized bbox (the find_text frame), the text of its line and `then`, the lines printed under it (a wrapped note, the value under a label). no_text_pages lists scanned "
                        "pages with no text layer that were NOT searched — an empty result with that list non-empty "
                        "is not proof the text is absent. truncated/partial = narrow q."),
        "input_schema": _obj({
            "q": {"type": "string", "minLength": 1, "maxLength": 120, "description": "text to find in every sheet; case-insensitive substring"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "description": "max matches across the set (default 300)"},
        }, ["q"]),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/plan-search",
        "query_fixed": {"drawings_only": True},
        "query": {"q": "q", "limit": "limit"}, "kind": "read", "view": "plan_search", "result_limit": 12000,
    },
    {
        "name": "get_plan_index",
        "description": ("THE PLAN-SET INDEX — what was read from EVERY page of EVERY discipline when the plans "
                        "arrived (no page cap, no size cap, no trade filter, no AI): per sheet its title-block "
                        "number, title, the drawn scale note (a suggestion — confirm before measuring) and whether "
                        "it has text at all (scanned_pages names the ones that don't), plus the set-wide sheet "
                        "graph's counts (schedules by kind, rooms, tags, callouts). state 'indexing' = still reading. "
                        "Use it to orient on a set before opening sheets. Sheets come in sheet-number order "
                        "(discipline, then number) with page_index = their place in the PDF page order; order:'page' "
                        "lists them in page order. Read-only."),
        "input_schema": _obj({
            "sheets": {"type": "boolean", "description": "include the per-sheet list (default true; false = just the counts)"},
            "offset": {"type": "integer", "minimum": 0, "description": "first sheet row of this page (default 0); follow next_offset"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200, "description": "sheet rows per page (default 120)"},
            "order": {"type": "string", "enum": ["sheet_number", "page"],
                      "description": ("sheet_number (default) = by discipline, then sheet number in natural order "
                                      "(G001, G020, G102, A106A, A200 ...), sheets with no number last in page order; "
                                      "page = the PDF page order. Every row carries page_index either way.")},
        }),
        "method": "GET", "path": "/api/projects/{project_id}/plan-index",
        "query": {"sheets": "sheets"}, "kind": "read", "result_limit": 16000, "view": "plan_index",
    },
    {
        "name": "review_hvac_schedule",
        "description": ("Compare the current sheet's finished HVAC job with Plan Indexer schedule marks. Read-only. "
                        "Returns missing devices, ambiguous matches and tag differences with normalized text boxes. "
                        "Use review_plan.areas to inspect flagged runs, unpaired devices and open marks. "
                        "Coverage is unverified even when the model totals agree. "
                        "Issue boxes locate text. Area boxes locate regions to inspect. Verify the symbol and leader with get_sheet_image and the "
                        "row with get_record before using propose_missed_items or revise_proposal. Never expand TYP blindly."),
        "input_schema": _obj({"sheet_id": {"type": "string", "minLength": 1},
                              "offset": {"type": "integer", "minimum": 0},
                              "limit": {"type": "integer", "minimum": 1, "maximum": 20}}, ["sheet_id"]),
        "method": "GET", "path": "/api/projects/{project_id}/hvac-model/review",
        "query": {"sheet_id": "sheet_id", "offset": "offset", "limit": "limit"},
        "kind": "read", "result_limit": 16000,
    },
    {
        "name": "get_sheet_graph",
        "description": ("THE SET-WIDE SHEET GRAPH — built from every sheet's text when the plans arrived, "
                        "deterministically: every SCHEDULE as a logical table (kind, title, headers, rows, each "
                        "cell cited to its box), rooms with their names, drawn tags, detail callouts and revision "
                        "markers, across every discipline. part 'summary' (default) = counts + the schedule list "
                        "without rows; then 'tables' (filter with sheet or q), 'rooms', 'unmatched_tags', 'tags', "
                        "'callouts', 'revisions', 'sheets'. Boxes are page fractions of the sheet each entry "
                        "cites. Follow next_offset. For the rows of one large schedule use query_table (sheet_id, "
                        "include_cells:true, one read): a whole table here is sampled. Read-only."),
        "input_schema": _obj({
            "part": {"type": "string", "enum": ["summary", "tables", "rooms", "unmatched_tags", "tags", "callouts", "revisions", "sheets"]},
            "sheet": {"type": "string", "description": "only entries citing this sheet key"},
            "q": {"type": "string", "maxLength": 120, "description": "only entries whose content contains this text"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "description": "max entries (default 200)"},
            "offset": {"type": "integer", "minimum": 0},
        }),
        "method": "GET", "path": "/api/projects/{project_id}/sheet-graph",
        "query": {"part": "part", "sheet": "sheet", "q": "q", "limit": "limit", "offset": "offset"},
        "kind": "read", "result_limit": 16000,
    },
    {
        "name": "resolve_tag",
        "description": ("Resolve ONE room tag across the set: the plan tag -> its room-finish schedule row -> each finish "
                        "code's definition in the finish/material schedule, every edge cited (sheet, literal text, bbox in "
                        "page fractions; view it with get_sheet_image). A room on the plan with no schedule row answers "
                        "status 'unresolved' with the reason; a number reused across buildings answers with the "
                        "candidates instead of picking one ('A-134' names the building). Free: without the Plan Indexer "
                        "it runs the open-source sheet graph; with it the project record answers (lookup_mark). Read-only."),
        "input_schema": _obj({
            "tag": {"type": "string", "minLength": 1, "maxLength": 40, "description": "the room tag as drawn, e.g. '134' or '139A', or building-qualified 'A-134'"},
        }, ["tag"]),
        "method": "GET", "path": "/api/projects/{project_id}/resolve-tag",
        "query": {"tag": "tag"}, "kind": "read", "result_limit": 12000,
    },
    {
        "name": "read_printed_scale",
        "description": ("The scale note printed on one sheet (e.g. 1/4\" = 1'-0\") as a SUGGESTION: {suggestion: {label, "
                        "why, multi?, found_scales?} | null}. Where the sheet prints several, it suggests the main views' one "
                        "(under a plan title, else the most printed); found_scales counts each. Nothing is set: apply it with set_scale {sheet_id, label} after checking "
                        "a dimension. Free: without the Plan Indexer the open-source scale reader reads the note."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "sheet key \"file.pdf#page\""},
        }, ["sheet_id"]),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/plan-scale",
        "query": {"sheet_id": "sheet_id"}, "kind": "read", "result_limit": 4000,
    },
    {
        "name": "read_drawn_doors",
        "description": ("Every door swing DRAWN on one sheet, read from the page's vectors by the open-source door reader "
                        "(no model, no schedule): each door's normalized bbox, jamb-to-jamb line, single or pair, stall "
                        "doors apart, dashed (existing or to be removed), its drawn width in feet once the sheet's scale "
                        "is set, and a confidence with the doubts that lowered it. Free. Matching doors to the door "
                        "schedule, hardware and placing them is takeoff(doors). Frame: page fractions of the "
                        "UNROTATED page. Read-only."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "sheet key \"file.pdf#page\""},
        }, ["sheet_id"]),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/drawn-doors",
        "query": {"sheet_id": "sheet"}, "kind": "read", "result_limit": 16000,
    },
    {
        "name": "get_sheet_image",
        "description": ("SEE a sheet — render one page of a source PDF (or a zoomed crop of it) and look at it. "
                        "Full-page overview first, then tight crops at higher px to read dimension strings and "
                        "room labels. overlay:true burns in the sheet's existing shapes (accepted ink solid red, "
                        "unreviewed proposals dashed blue) — use it AFTER proposing to verify shapes landed where "
                        "you intended. grid burns in a calibrated 1-ft/5-ft measuring grid ('auto' on a calibrated "
                        "sheet, else the drawing scale as inches-per-foot like '1/4'): count grid cells rather than "
                        "judging distance by eye. Keep crops tight — a full-page render at high px is a large image. Do not "
                        "use it to confirm a server takeoff tool's result (floor_takeoff, wall_finish_takeoff, count_takeoff, "
                        "trade_takeoff, derive_*): look only at shapes you placed by hand, items its read.unresolved / "
                        "needs_you lists, and the numbered spots on floor_takeoff's coverage view (one crop each). A crop "
                        "you already looked at this turn is not rendered again. At most 3 images per turn; later calls get "
                        "a short note instead of an image."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "sheet key \"file.pdf#page\" — calibrated canvas sheets AND any other source page both render"},
            "crop": _CROP,
            "px": {"type": "integer", "minimum": 200, "maximum": 2000, "description": "long-side pixel budget (default 1400) — small crop + high px = readable dimension strings"},
            "overlay": {"type": "boolean", "description": "burn existing shapes into the render (solid = accepted, dashed = pending proposals)"},
            "grid": {"type": "string", "description": "'auto' (calibrated sheets) or the drawing scale as inches-per-foot, e.g. '1/4', '1/8', '3/16'"},
        }, ["sheet_id"]),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/sheet-image",
        "query": {"sheet_id": "sheet", "px": "px", "overlay": "overlay", "grid": "grid"},
        "query_obj": {"crop": ("x0", "y0", "x1", "y1")}, "kind": "image",
    },
    {
        "name": "get_sheet_vectors",
        "description": ("READ THE LINES — the PDF's own vector linework for a WINDOW of a sheet, as data. "
                        "This is how you draw a takeoff polygon on real geometry instead of guessing from a "
                        "picture: coordinates come back in the SAME 0..1 normalized frame verts_norm uses "
                        "(rotation already applied), so a wall endpoint is a polygon vertex VERBATIM — copy "
                        "the number, never convert it. Collinear segments are merged into straight runs, each "
                        "with its length in feet (calibrated sheets), so you can sanity-check a wall before "
                        "building on it. crop IS REQUIRED and must be tight — one room, not one sheet; a dense "
                        "page truncates and this tool then REFUSES rather than hand you a partial picture of "
                        "the walls (halve the crop and re-call). min_width_pt filters to structural linework: "
                        "walls run ~0.5-1.0 pt, equipment and hatch are ~0.24 pt hairlines — pass 0.5 first. "
                        "Scanned sheets have no vector layer and come back empty — that is not an error, it "
                        "means look with get_sheet_image instead."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "sheet key \"file.pdf#page\""},
            "crop": _CROP,
            "min_width_pt": {"type": "number", "minimum": 0,
                             "description": "drop strokes thinner than this (points). 0.5 keeps walls, drops hairline equipment/hatch. Default 0 = everything."},
            "min_len_ft": {"type": "number", "minimum": 0,
                           "description": "drop runs shorter than this in feet (default 1.0) — hatch ticks and fixture detail"},
            "max_runs": {"type": "integer", "minimum": 20, "maximum": 600,
                         "description": "cap on reported runs (default 240) — tighten the crop instead of raising this"},
        }, ["sheet_id", "crop"]),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/sheet-vectors",
        "query": {"sheet_id": "sheet", "min_width_pt": "min_width_pt"},
        "query_obj": {"crop": ("x0", "y0", "x1", "y1")},
        "view": "sheet_vectors", "kind": "read", "result_limit": 20000,
    },

    {
        "name": "process_floor_sheet",
        "description": "Submit ONE calibrated source sheet to the configured paid proprietary floor model. Use it when the person asks for a floor or room takeoff on a plan sheet (that request is the go-ahead). Durable cache prevents duplicate submissions for the same source and scale; server limits gate spending. Returns queued/running/done/failed/unknown status, not accepted quantities. Poll floor_model_status, then trace_room engine:it33b and inspect candidates before proposal.",
        "input_schema": _obj({"sheet_id":{"type":"string"}},["sheet_id"]),
        "method":"POST", "path":"/api/projects/{project_id}/floor-model",
        "body":("sheet_id",), "kind":"write", "timeout":75.0,
    },

    {
        "name": "trace_room",
        "description": ("A FLOOD FILL: it finds a room, it never makes a takeoff shape (rings follow door swings and hatch); "
                        "trace the room's shape from get_sheet_vectors with propose_floor_from_walls. "
                        "Seed point in, wall-traced room boundary out. For printed room numbers, use detect_rooms "
                        "with explicit rooms first: its seed ladder rejects number boxes. Here click on open floor, "
                        "away from text and label boxes, and the flood/trace "
                        "pipeline the canvas one-click runs returns a server boundary candidate; precision "
                        "depends on the selected engine. engine:it33b uses the configured proprietary floor model, cached per source/scale; in a hosted workspace use floor_model_start and floor_model_status (job_id) instead; a floor or room takeoff request is the go-ahead. It never falls back to exterior faces. LAYER-AWARE: on plansets that state their PDF layers, "
                        "stated annotation/pattern/equipment ink is not plotted and stated walls are hard "
                        "— the mask reads what the file SAYS before any heuristic guesses. Vector tier "
                        "for local engines: a scanned sheet answers no_vectors (not an error) — measure "
                        "those with the manual playbook. escaped/leak = this tracer could not enclose the seed "
                        "(an open edge or unrecognized linework) — draw it manually rather than accepting a window-shaped rectangle. "
                        "A closed flood can stop at dimension or annotation ink. Overlay-check the complete room. "
                        "Default auto selects from observed wall ink; explicit engine choices are retained. For a visibly rectangular room, boxes can inspect its interior faces; alcoves, notches and door-center recesses are not captured. For nonrectangular rooms, consider fills where painted wall faces exist, otherwise cells. Compare suitable source-derived candidates rather than repeat a failed engine. "
                        "splits/excludes are supported ONLY by engine:'fills'; other engines reject them. "
                        "READ-ONLY: verify the ring on a get_sheet_image overlay render, then "
                        "propose_candidates with its immutable candidate ID. Status ok and arithmetic do not establish the source boundary: inspect parallel strokes and actual door-center finish limits."),
        "input_schema": _obj({
            "calibration_region_id": {"type":"string","maxLength":80,"description":"Existing human-confirmed calibration region ID. Regional candidates must remain fully inside it."},
            "sheet_id": {"type": "string", "description": "sheet key \"file.pdf#page\""},
            "seed_norm": _PT,
            "splits": _SPLITS, "excludes": _EXCLUDES,
            "mode": {"type": "string", "enum": ["room", "field"]},
            "sensitivity": {"type": "number", "minimum": 0, "maximum": 1,
                            "description": "fill sensitivity (canvas knob): 0 strict, 0.5 balanced (default), 1 aggressive — raise when a trace stops short at hatching inside the room"},
            "engine": {"type": "string", "enum": ["auto", "flood", "sam2", "boxes", "cells", "net", "fills", "it33b"],
                       "description": ("Omit or use auto for deterministic source-ink selection: fills for painted walls, "
                                       "net for calibrated linework, otherwise flood. Explicit \"flood\" floods a rendered raster — "
                                       "vertices land on pixel centers, so a busy or hatched sheet "
                                       "gives ragged edges. \"boxes\" returns the wall-face RECTANGLE "
                                       "crossing the seed's row and column — exact on a plain room, "
                                       "wrong the moment the room has an alcove. \"cells\" floods the "
                                       "cells between the detected wall lines and outlines them, so "
                                       "detected lines can miss or misplace wall faces, alcoves and jamb notches; it "
                                       "merges two spaces that genuinely open onto each other. \"net\" is "
                                       "the wall-NETWORK engine — the same One-Click the estimator clicks "
                                       "on a vector sheet: rooms are faces of the confirmed wall network, "
                                       "door pockets and jamb notches are not guaranteed; it may refuse an open plan. THE "
                                       "network requires closed geometry, not merely a vector sheet and a scale. fills follows painted CAD wall faces. Disclose approximate boundaries; convert normalized source offsets through calibration to physical distances before calling them negligible. Do not invent a normalized tolerance."),}
        }, ["sheet_id", "seed_norm"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-trace-room",
        "body": ("calibration_region_id", "sheet_id", "seed_norm", "sensitivity", "engine", "mode", "splits", "excludes"), "kind": "read", "timeout": 40.0,
    },
    {
        "name": "one_click",
        "description": ("One-Click Area, as the open-source OpenTakeoff app has it: flood the room under a seed point on the "
                        "sheet's own vector linework and trace its ring. Measures at the sheet's current scale (yours, set "
                        "with set_scale, or the person's); with no scale the ring comes back in page fractions only. "
                        "READ-ONLY: look at the ring on a get_sheet_image overlay, then propose it with propose_takeoff. "
                        "leak = the fill escaped through a gap (an open door or a missing wall line); dense = the seed landed in "
                        "hatch or text. Free: no Plan Indexer."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "sheet key \"file.pdf#page\""},
            "seed_norm": _PT,
            "seeds_norm": {"type": "array", "minItems": 1, "maxItems": 200, "items": _PT,
                           "description": "several seeds at once (one ring each, in `results`), instead of seed_norm"},
            "sensitivity": {"type": "number", "minimum": 0, "maximum": 1,
                            "description": "fill sensitivity (canvas knob): 0 strict, 0.5 balanced (default), 1 aggressive"},
        }, ["sheet_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-one-click",
        "body": ("sheet_id", "seed_norm", "seeds_norm", "sensitivity"), "kind": "read", "timeout": 60.0,
    },
    {
        "name": "detect_rooms",
        "description": ("FLOOD FILLS that FIND rooms by their labels; never propose its rings as takeoff shapes (they follow "
                        "door swings and hatch): trace each room from get_sheet_vectors with propose_floor_from_walls. "
                        "Scope large sheets with region:[x0,y0,x1,y1] before tracing. On vector plans prefer engine:'cells'; use 'fills' for painted walls. "
                        "A budget stop returns partial candidates and coverage: keep them, narrow the region, then trace_room per missing room; offer manual drawing for unresolved rooms. Never repeat identical input more than once. "
                        "Batch room detection from the sheet's OWN labels — one call composes what "
                        "read_sheet_text + N trace_room calls would do: every room-number label found, "
                        "a seed ladder probed per label (room numbers sit in little BUBBLES — the ladder "
                        "and a scale-free bubble reject exist for exactly that), each room flood-traced "
                        "with the layer-aware mask, deduped one region per number. PRECISION STANCE: "
                        "only cleanly-traced rings return; leaks/escapes are withheld and counted in "
                        "`skipped`. Closure is not semantic verification: dimension/annotation ink can cut a room short. Inspect every boundary; the missing rooms are "
                        "yours to trace_room or draw manually. Quantities appear on calibrated sheets. "
                        "READ-ONLY by default; propose:true with condition_id submits every kept ring as "
                        "PENCIL (reviewed:false, an Accept away from ink) with the room number as its "
                        "label. Vector tier only: scans answer with an honest note, not fabricated rooms."),
        "input_schema": _obj({
            "calibration_region_id": {"type":"string","maxLength":80,"description":"Existing human-confirmed calibration region ID. Regional candidates must remain fully inside it."},
            "sheet_id": {"type": "string", "description": "sheet key \"file.pdf#page\""},
            "propose": {"type": "boolean", "description": "true = submit every kept ring as a pending proposal (needs condition_id)"},
            "condition_id": {"type": "string", "description": "propose:true only: an existing condition id from get_annotations (or add_condition)"},
            "rooms": {"type": "array", "items": {"type": "string"},
                      "description": "only these room numbers — THE way to answer 'detect the bathrooms': read the numbers off the plan/schedule first (find_text / read_sheet_text / get_project_model rooms), then pass them here. Requested numbers with no label come back in `unmatched`, never guessed"},
            "region": _NORM_RECT,
            "whole_sheet": {"type": "boolean"},
            "splits": _SPLITS, "excludes": _EXCLUDES,
            "max_rooms": {"type": "integer", "minimum": 1, "maximum": 25,
                          "description": "per-call cap (default 10) — labels past it return in `remaining`; re-call with rooms=remaining to continue next turn. Keeps a big sheet inside the turn budget"},
            "min_area_sf": {"type": "number", "minimum": 0.5,
                            "description": "plausibility floor on calibrated sheets (default 5 SF) — clean non-bubble rings under this are withheld"},
            "sensitivity": {"type": "number", "minimum": 0, "maximum": 1,
                            "description": "fill sensitivity, as in trace_room (flood engine only)"},
            "engine": {"type": "string", "enum": ["auto", "flood", "boxes", "cells", "fills"],
                       "description": ("Omit or use auto for deterministic source-ink selection: fills for painted walls, "
                                       "cells for calibrated linework, otherwise flood. Explicit \"flood\" is the "
                                       "raster fill — ragged edges on a busy sheet. \"cells\" outlines the "
                                       "cells between detected WALL lines; faces and alcoves may be missed or misplaced. Review each source boundary on a "
                                       "vector plan. \"boxes\" is the wall-face rectangle.")},
            "skip_taken": {"type": "boolean",
                           "description": ("default true: a label whose seed already sits inside a "
                                           "committed ring is reported in `already_taken_off` and NOT "
                                           "proposed again. Turn off only when deliberately re-tracing "
                                           "work that is already on the canvas.")},
        }, ["sheet_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-detect-rooms",
        "body": ("calibration_region_id", "sheet_id", "propose", "condition_id", "rooms", "max_rooms", "min_area_sf", "sensitivity", "engine", "skip_taken", "region", "whole_sheet", "splits", "excludes"),
        "kind": "pencil", "timeout": 65.0,
    },

    # ── geometry proposals (pencil) ──────────────────────────────────────────
    {
        "name": "propose_takeoff",
        "description": ("Propose takeoff shapes on the canvas — ADD ONLY, never overwrite. Every shape is appended "
                        "server-side and stamped a pending proposal (reviewed:false) with its geometry frozen: "
                        "PENCIL for a human to Accept on the canvas, not ink. sheet_id and condition_id must "
                        "already exist (get_annotations / add_condition first). Verify with a get_sheet_image "
                        "overlay render after proposing; a shape that landed wrong is yours to withdraw and re-propose."),
        "input_schema": _obj({
            "operation_id": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,128}$",
                             "description": "Only reuse the ID returned by a timed-out proposal when retrying that exact request; otherwise omit for a new operation."},
            "shapes": {
                "type": "array", "minItems": 1, "maxItems": 200,   # main._MAX_AGENT_SHAPES: the route refuses a bigger batch whole
                "items": _obj({
                    "sheet_id": {"type": "string", "description": "an existing sheet key from get_annotations"},
                    "condition_id": {"type": "string", "description": "an existing condition id from get_annotations (or add_condition)"},
                    "measure_role": _MEASURE_ROLE,
                    "verts_norm": {**_VERTS, "minItems": 1},
                    "curved": {"type": "boolean", "description": "linear only: verts are spline control points"},
                    "label": {"type": "string", "description": "optional phase/area/room label"},
                    "height_ft": {"type": "number", "exclusiveMinimum": 0, "description": "surface_area only: wall height in feet"},
                    "wall_band": {"type": "object", "description": "linear walls only (set by the walls takeoff): the wall's kind and thickness, drawn as both faces + filled body; still measured on the centreline",
                                  "properties": {"kind": {"type": "string"}, "thickness_in": {"type": "number", "description": "omit when unknown"}, "width_norm": {"type": "number"}}},
                    "alternate": {"type": "string", "description": "bid alternate id or GC label — this shape is ONLY in that alternate (out of the base bid); create it first with set_alternate"},
                    "deduct_alternates": {"type": "array", "items": {"type": "string"}, "description": "bid alternate ids/labels that DEDUCT this base shape (it stays in the base bid)"},
                }, ["sheet_id", "condition_id", "verts_norm"]) | {
                    "allOf": [{
                        "if": {"properties": {"measure_role": {"const": "count"}}, "required": ["measure_role"]},
                        "then": {"properties": {"verts_norm": {"minItems": 1, "maxItems": 1}}},
                        "else": {"properties": {"verts_norm": {"minItems": 2}}},
                    }, {
                        "if": {"properties": {"measure_role": {"enum": ["floor_area", "deduct"]}}},
                        "then": {"properties": {"verts_norm": {"minItems": 3}}},
                    }],
                },
            },
        }, ["shapes"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-shapes",
        "body": ("shapes",), "kind": "pencil",
    },
    {
        "name": "propose_missed_items",
        "description": ("The check step's fix for a LINE or COUNT a takeoff missed (a wall, pipe, conduit or footing run; a "
                        "door, device, fixture or tag no marker covers) when trace_line / symbol_sweep candidates do not "
                        "cover it: linear = the run's path with every vertex copied verbatim from get_sheet_vectors "
                        "endpoints (a wall on its centreline between the two faces); count = one point on the symbol or "
                        "tag. Areas go through propose_floor_from_walls. PENCIL for the person to Accept; check it on a "
                        "get_sheet_image overlay and withdraw_proposal what landed wrong. Never a guessed coordinate: "
                        "only points read from the sheet's vectors or text positions."),
        "input_schema": _obj({
            "shapes": {"type": "array", "minItems": 1, "maxItems": 60, "items": _obj({
                "sheet_id": {"type": "string", "description": "an existing sheet key"},
                "condition_id": {"type": "string", "description": "an existing condition id (add_condition first)"},
                "measure_role": {"type": "string", "enum": ["linear", "count"]},
                "verts_norm": {**_VERTS, "minItems": 1, "maxItems": 40},
                "label": {"type": "string", "description": "what it is, e.g. 'missed: restroom N wall'"},
            }, ["sheet_id", "condition_id", "measure_role", "verts_norm"])},
        }, ["shapes"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-shapes",
        "body": ("shapes",), "kind": "pencil", "handler": "missed_items",
    },
    {
        "name": "preview_takeoff_sheets",
        "description": ("Before AI takeoff, preview the selected sheets and estimated credits. "
                        "The reply includes estimated_credits and credits_remaining. Selecting or writing sheets "
                        "does not charge; each AI provider call consumes fractional credits, including rereads. "
                        "The selection limits which sheets the turn may write. Tool calls may use additional credits. "
                        "metered:false identifies a self-hosted workspace. Relay a credit refusal and Billing link; do not retry."),
        "input_schema": _obj({
            "sheets": {"type": "array", "minItems": 1, "items": {"type": "string"},
                       "description": "sheet keys (\"file.pdf#page\") the takeoff will land on"},
        }, ["sheets"]),
        "method": "POST", "path": "/api/projects/{project_id}/takeoff-sheets/preview",
        "body": ("sheets",), "kind": "read",
    },
    {
        "name": "verify_takeoff",
        "description": "Check saved shape quantities using the canvas ruler without opening the canvas. Accepts saved IDs, never new geometry. Reports source/calibration dependencies, stale stored quantities, pending review and paged coverage. A passed arithmetic check is not semantic or whole-workflow verification. Failed checks stop completion claims; inspect the saved work before correcting it.",
        "input_schema": domain_schema("verify_takeoff", "input"),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/quantity-check", "kind": "read", "handler": "quantity_check",
        "result_limit": 16000,
    },
    {
        "name": "get_agent_operation",
        "description": ("Read a committed proposal receipt by the operation ID returned on success or in a timeout error. "
                        "A receipt proves what committed. A 404 does not prove a timed-out request stopped; never repeat a write with a new ID."),
        "input_schema": domain_schema("get_agent_operation", "input"),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/agent-operations/{operation_id}",
        "path_args": ("operation_id",), "kind": "read",
    },
    {
        "name": "propose_candidates",
        "description": ("Propose detected rooms, symbol matches or traced runs by their candidate IDs. "
                        "The server resolves immutable geometry and verifies actor/project scope, source, calibration, expiry, measurement compatibility and quantities. "
                        "Inspect candidate images first. A general area condition (e.g. paint) with an explicit positive height_ft in feet can turn one straight traced run into a wall surface; unresolved/inferred typed heights and bent runs are refused. This does not infer coats, openings or products. For a selected, enabled Drywall package with existing human-authored wall inputs, a single straight traced run can become a wall-surface proposal using those inputs. Review wall type, openings, height changes, exclusions and assembly completeness; no specification interpretation is certified. "
                        "Repeated identical selection returns its original receipt; all work stays pending human Accept. Never supply coordinates."),
        "input_schema": domain_schema("propose_candidates", "input"),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-candidates/propose",
        "body": ("candidate_ids", "condition_id", "operation_id"), "kind": "pencil",
    },
    {
        "name": "propose_floor_from_walls",
        "description": ("Propose traced floor OR roof plan areas from the drawing's own lines. For ROOFS: use "
                        "get_sheet_vectors to copy boundary/facet corners; walls and room enclosure are NOT required. "
                        "Use a roofing area condition and label each facet. The legacy floor_area role stores PLAN SF, "
                        "not sloped surface SF. Do not use flood fill or a room detector for roofs. "
                        "This checks corner anchors, not complete edge alignment, roof scope or pitch. "
                        "For FLOORS, read the walls "
                        "with get_sheet_vectors over a tight crop, then write each area's corners from those numbers: every "
                        "corner is where two inner wall FACES meet (the room side of each wall pair), copied verbatim; a door "
                        "or cased opening is crossed on the wall line so both rooms share it; the floor runs under casework "
                        "and fixtures; split only where the finish changes (a door, a border, a pattern or transition line). "
                        "The server checks every corner against the sheet's strokes and REFUSES a ring with a corner farther "
                        "than tol_in (default 8 in) from any drawn line, naming that corner and the nearest stroke so you can "
                        "fix it. A dimension, extension or leader line is never a wall face: a corner on one alone does not anchor, and a "
                        "floor ring with a side running along a dimension line is REFUSED (refused[].sides_on_dimension_lines); "
                        "split rooms only at a drawn finish / transition line or a door. Floor never runs over a wall: the "
                        "drawn wall bands (hatched stud walls too) are taken out of each ring and a tab cut off past a wall "
                        "is dropped (anchor[].clipped_to_walls says how much). Each accepted floor ring is also read against the WALLS: anchor[].sides_not_on_walls (a side "
                        "on a toilet partition, fixture or dimension line) and anchor[].short_of_walls (the walls enclose more "
                        "floor than the ring: a stall row or an entry alcove left out, with walls_verts_norm to revise to). A "
                        "flagged ring is not on the walls: revise it or name it in the reply, never call it on the walls. "
                        "Accepted rings land as pencil for a human Accept, like every proposal; check them with a "
                        "get_sheet_image overlay. A plan placed as a picture has no lines: the reply marks those rings "
                        "raster and they still need the estimator's look."),
        "input_schema": _obj({
            "shapes": {
                "type": "array", "minItems": 1, "maxItems": 40,
                "items": _obj({
                    "sheet_id": {"type": "string", "description": "an existing sheet key from get_annotations (the sheet must have a scale)"},
                    "condition_id": {"type": "string", "description": "the floor finish or roofing area condition: an existing id from get_annotations (or add_condition)"},
                    "measure_role": {"type": "string", "enum": ["floor_area", "deduct"], "default": "floor_area"},
                    "verts_norm": {**_VERTS, "minItems": 3,
                                   "description": "corners in the get_sheet_vectors frame (page fractions, origin top-left, y down), copied from its runs"},
                    "label": {"type": "string", "description": "room/finish or roof facet/system, e.g. '104 OFFICE — CPT-1' or 'Roof B east facet — EPDM'"},
                }, ["sheet_id", "condition_id", "verts_norm"]),
            },
            "tol_in": {"type": "number", "minimum": 1, "maximum": 12,
                       "description": "how far (inches) a corner may sit from a drawn line; default 8"},
        }, ["shapes"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-shapes-from-walls",
        "body": ("shapes", "tol_in"), "kind": "pencil", "timeout": 60.0,
    },
    {
        "name": "trace_open_area",
        "description": ("TRACE A BIG OPEN AREA FROM THE WALLS (dining, service, sales floor, an open office, a kitchen run, any room "
                        "the floor model left out or got wrong): the server builds the outline from the drawing's own wall "
                        "linework, the estimator's way: innermost wall faces, doors and cased openings closed on the wall "
                        "centerline, straight past windows and storefront, columns wrapped, casework / fixtures / hatch "
                        "ignored, excluded rooms (walk-ins BY OTHERS) cut out. No flood fill. Give a seed_norm on the area's "
                        "floor or its printed room name/number (label). split_by_hatch:true splits it by the sheet's floor "
                        "patterns: each pattern's own extent read from where its lines stop, on this sheet or on the finish plan named in "
                        "split_hatch_sheet_id (laid over by the walls both sheets draw); pattern_tags list the finish/base "
                        "tags printed in each pattern; split_lines_norm splits along a "
                        "drawn finish / transition line (from get_sheet_vectors) or the person's line. Read first, then call "
                        "again with propose:true and condition_id (or assign per pattern / piece): pencil awaiting Accept, "
                        "every outline checked against the wall faces. Areas open to each other (service into dining) come "
                        "back as ONE area: split it, never refuse it."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "a calibrated canvas sheet key"},
            "seed_norm": {**_PT, "description": "a point on the area's open floor (page fractions)"},
            "label": {"type": "string", "description": "or the room name / number printed in the area, e.g. 'DINING' or '100'"},
            "outline_shape_id": {"type": "string", "description": "or split a floor shape already on this sheet (no trace)"},
            "boundaries_norm": {"type": "array", "maxItems": 40, "items": {"type": "array", "minItems": 2, "items": _PT},
                                "description": "lines the area stops at (a finish line, an open storefront), copied from get_sheet_vectors"},
            "exclude_labels": {"type": "array", "items": {"type": "string"},
                               "description": "rooms cut out of the area (e.g. 'WALK-IN' for a cooler by others)"},
            "exclude_seeds_norm": {"type": "array", "items": _PT},
            "rooms_behind_doors": {"type": "boolean", "description": "also hand back each room behind a closed door of the "
                                   "seed's room (and behind theirs), each its own outline in rooms[] / its own shape on "
                                   "propose: a dwelling unit in one call (bedrooms, bath, closets, MECH), never the corridor "
                                   "past its entry door or a patio. Not with boundaries_norm / exclude_*"},
            "stop_at_rooms": {"type": "boolean", "description": "stop at the floor shapes already drawn around the seed: an "
                              "untagged alcove or closet between rooms (floor review enclosed_gap) comes back alone"},
            "open_max_ft": {"type": "number", "minimum": 2, "maximum": 16,
                            "description": "widest cased opening closed on its centerline (default 10)"},
            "split_by_hatch": {"type": "boolean", "description": "cut the area by the floor patterns (hatch) of the finish plan"},
            "split_hatch_sheet_id": {"type": "string", "description": "the finish plan when it is another sheet than sheet_id: "
                                     "the outline is laid on it by the walls both draw and cut by ITS hatch (the drawing's "
                                     "graphics, never its text)"},
            "split_lines_norm": {"type": "array", "maxItems": 40, "items": {"type": "array", "minItems": 2, "items": _PT}},
            "propose": {"type": "boolean"},
            "condition_id": {"type": "string", "description": "the finish condition for the whole area (or the default for pieces)"},
            "assign": {"type": "array", "items": _obj({"pattern": {"type": "integer"}, "piece": {"type": "integer"},
                                                       "condition_id": {"type": "string"}, "label": {"type": "string"}},
                                                      ["condition_id"]),
                       "description": "per split pattern (or piece): its condition and label"},
            "area_label": {"type": "string", "description": "label for the proposed shape, e.g. '100 DINING - FT-1'"},
        }, ["sheet_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/trace-open-area",
        "body": ("sheet_id", "seed_norm", "label", "outline_shape_id", "boundaries_norm", "exclude_labels", "exclude_seeds_norm", "stop_at_rooms", "rooms_behind_doors", "open_max_ft",
                 "split_by_hatch", "split_hatch_sheet_id", "split_lines_norm", "propose", "condition_id", "assign", "area_label"),
        "kind": "pencil", "timeout": 90.0, "result_limit": 16000,
    },
    {
        "name": "detect_pours",
        "description": ("FIND THE POURS ON A STRUCTURAL / FOUNDATION / SITE PLAN: slab, footing, pad and concrete-wall OUTLINES read "
                        "from the sheet's own vectors, aware of dashed (hidden) edges and of hatching: a dashed foundation line "
                        "closes like a solid one, a hatch or stipple never cuts a slab into cells, a poche (filled wall) is an "
                        "outline, and two outlines a footing's width apart give the footing STRIP between them. Concrete has no "
                        "room walls, so use this instead of the room tracers. Read first (nothing is written): the candidates "
                        "come with kind, SF, the layer they were read from and why. Then call again with propose:true and "
                        "condition_id (or assign per kind): pencil awaiting Keep / Dismiss, never accepted. A joint-grid panel, "
                        "a footing's inner edge and a ring under 8 SF are reported, not proposed. Check the candidates against the "
                        "sheet before proposing (a stray ring is a wrong pour); say what was NOT found (rebar, depths) - this "
                        "measures plan outlines only."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "a calibrated canvas sheet key"},
            "kinds": {"type": "array", "items": {"type": "string", "enum": ["slab", "footing", "pad", "footing_strip", "wall"]},
                      "description": "which outlines to propose (default all)"},
            "min_score": {"type": "number", "minimum": 0, "maximum": 1, "description": "propose only candidates at or over this (default 0.6)"},
            "propose": {"type": "boolean"},
            "condition_id": {"type": "string", "description": "the concrete condition for every proposed outline (or the default for kinds)"},
            "assign": {"type": "array", "items": _obj({"kind": {"type": "string"}, "condition_id": {"type": "string"}}, ["kind", "condition_id"]),
                       "description": "per kind: its condition (slab, footing, pad, footing_strip, wall)"},
        }, ["sheet_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/detect-pours",
        "body": ("sheet_id", "kinds", "min_score", "propose", "condition_id", "assign"),
        "kind": "pencil", "timeout": 90.0, "result_limit": 16000,
    },
    {
        "name": "get_candidate",
        "description": "Inspect a candidate by ID. Linear candidates return linear_diagnostics: length, unique/repeated length, crossings, and clipping to an explicit area scope. parallel_distance_ft explicitly searches near-parallel runs (0 disables). opening_evidence inspects nearby source swings and wall strokes/fills within 5 ft; crosses_run distinguishes actual contact. measurement_basis declares intended wall_face/centerline/separate_runs but stays unverified. Wall/opening checks allow 16 selected runs and never merge faces or deduct openings. near_distance_ft explicitly bounds endpoint gaps (0 disables); these are not verified construction connections. Set diagnostics:true before proposing an area: flags slivers and possible overlap with simple painted wall strips. Inspect those locations; strips are heuristic evidence, not a complete wall model. compare_candidate_ids batches quantity/wall-strip summaries and overlaps for the selected candidates, plus target-only/alternative-only areas and locations for the first eight alternatives; compare tracers before choosing. scope_candidate_id bounds uncovered area to an explicit boundary. Use per-region locations for separate changes; an overall bbox can include unchanged space. Omitted finding/region counts remain explicit. Returns IDs, locations and SF, never full vertices. Findings do not authorize repairs or establish completeness. Stale IDs require analysis again.",
        "input_schema": domain_schema("get_candidate", "input"),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/agent-candidates/{candidate_id}",
        "path_args": ("candidate_id",), "kind": "read",
        "query": {"diagnostics": "diagnostics", "compare_candidate_ids": "compare_candidate_ids", "scope_candidate_id": "scope_candidate_id", "near_distance_ft": "near_distance_ft", "parallel_distance_ft":"parallel_distance_ft", "opening_evidence":"opening_evidence", "measurement_basis":"measurement_basis"},
        "result_limit": 20000,
    },
    {
        "name": "get_candidate_image",
        "description": "Inspect only this immutable candidate's boundary, cutouts or count placement on its actual source crop, by ID. Other annotations are hidden. Check the overlay before proposing it.",
        "input_schema": domain_schema("get_candidate_image", "input"),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/agent-candidates/{candidate_id}/image",
        "path_args": ("candidate_id",), "query": {"px": "px"}, "kind": "image",
    },
    {
        "name": "get_candidates_image",
        "description": ("Up to 40 candidates of ONE sheet in one picture: each outline in its own colour with a number at "
                        "its centre. The result's labels map each number to its candidate_id; crop gives the picture's "
                        "extent in page fractions (sheet x = x0 + image_x_fraction * (x1 - x0), same for y) for a "
                        "floor_model_click or trace_room point. Use it to check a floor-model or detection batch in one "
                        "call, then get_candidate_image only where a boundary needs a closer look."),
        "input_schema": _obj({
            "candidate_ids": {"type": "array", "items": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,128}$"},
                              "minItems": 1, "maxItems": 40, "uniqueItems": True},
            "px": {"type": "integer", "minimum": 400, "maximum": 2000, "description": "longest side in pixels (default 1400)"},
        }, ["candidate_ids"]),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/agent-candidates-image",
        "query": {"candidate_ids": "ids", "px": "px"}, "kind": "image",
    },
    {
        "name": "list_candidates",
        "description": "Read a complete analysis's candidate IDs in bounded pages. Use analysis_id from detection/tracing, follow next_offset while has_more; submitted candidates identify existing proposals. Count evidence.placement distinguishes seed/matched instances; withheld questions have no candidate IDs. Source labels are engine readings, not schedule verification. A page is not complete scope.",
        "input_schema": domain_schema("list_candidates", "input"),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/agent-candidate-analyses/{analysis_id}",
        "path_args": ("analysis_id",), "query": {"offset": "offset", "limit": "limit"}, "kind": "read",
    },
    {
        "name": "withdraw_proposal",
        "description": ("Withdraw YOUR OWN pending proposals — the self-correction half of propose → verify. Human "
                        "ink, accepted shapes, and anything another origin drew are refused per-id, never removed. A floor-model "
                        "room is withdrawn when another floor shape covers it (you merged or re-cut it), or with a reason: the "
                        "same floor drawn again on the sheet (keep one drawing), a room on a schedule, legend or detail, outside "
                        "the building line, a space with no floor, a room you re-traced (your new shape holds it or has its "
                        "label), or a room the finish schedule marks BY OTHERS / N.I.C. Look at it first; name each room you withdraw, its SF and "
                        "the reason in your reply. Results map: withdrawn | refused_not_agent_proposal | "
                        "refused_already_reviewed | refused_model_floor | refused_model_floor_unconfirmed (the server's "
                        "own read does not see that room as a second copy, away from the plan, outside the building or a "
                        "no-floor space: leave it and name it in your reply) | not_found."),
        "input_schema": _obj({
            "shape_ids": {"type": "array", "minItems": 1, "items": {"type": "string"},
                          "description": "shape ids from propose_takeoff's reply (or get_annotations)"},
            "reason": {"type": "string", "description": "required to withdraw a floor-model room: what it is and why it is "
                                                       "not floor (e.g. 'the floor pattern plan on the right repeats the finish "
                                                       "plan on the left')"},
        }, ["shape_ids"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-shapes/withdraw",
        "body": ("shape_ids", "reason"), "kind": "pencil",
    },
    {
        "name": "correct_accepted_shapes",
        "description": ("Suggest a fixed outline for ACCEPTED (kept) floor or deduction shapes, or DEDUCT a door / window "
                        "from an ACCEPTED wall-finish run (surface_area: wall tile, paint) with openings [{mark}], or re-run it "
                        "at a new height with height_ft (source: who gave it), instead of "
                        "verts_norm (the size from the door/window schedule row of that mark, as in revise_proposal). The kept shape does not change: "
                        "each fix lands as a pending suggestion that names the shape it replaces, with the quantity before and "
                        "after, and the person keeps or dismisses it on the canvas (the result's `suggested` maps shape → "
                        "suggestion). GET annotations first; submit its base_rev, a reason, the source you checked (sheet and "
                        "what the linework shows) and per shape either verts_norm (every new corner on a drawn line: "
                        "get_sheet_vectors) or candidate_id (combine_candidates on the shape's own ID, a trace). Atomic batch; "
                        "no deletion or condition changes. 403 means agent fixes are off on this project (the default until a "
                        "manager turns them on): tell the person what you would fix, do not work around it. 409 means re-read "
                        "and verify before retrying, or a fix for that shape already waits (revise_proposal it). Approval seals "
                        "remain protected."),
        "input_schema": _obj({
            "base_rev": {"type": "integer"},
            "reason": {"type": "string", "minLength": 1},
            "source": {"type": "string", "minLength": 1},
            "changes": {"type": "array", "minItems": 1, "maxItems": 50,
                        "items": _obj({"shape_id": {"type": "string"}, "verts_norm": {**_VERTS, "minItems": 3},
                                       "candidate_id": {"type": "string", "description": "new outline from this candidate instead of verts_norm"},
                                       "openings": _OPENINGS, "height_ft": _RUN_HEIGHT},
                                      ["shape_id"])},
        }, ["base_rev", "reason", "source", "changes"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-shapes/correct",
        "body": ("base_rev", "reason", "source", "changes"), "kind": "write",
    },
    {
        "name": "propose_shape_review",
        "description": ("When the PERSON asks to keep, delete or send back takeoff shapes they name (\"remove that A110 "
                        "WT-1 run\", \"keep the A610 faces\", \"put RB-1 on 2nd floor back to suggestions\"): ONE approval "
                        "card listing every shape (condition, sheet, SF/LF, label) and the condition totals before -> "
                        "after; their click on it does it, sends it to the estimate, and offers Undo. op keep = pending "
                        "suggestions on any sheet, open or not; op delete = kept shapes removed; op dismiss = kept "
                        "suggestions back to pencil. Name them by shape_ids (get_annotations), or by sheets (number, "
                        "e.g. A610) and/or finish_tags. Only what the person asked for; never on your own initiative. Your "
                        "own pending proposals you withdraw with withdraw_proposal instead."),
        "input_schema": _obj({
            "op": {"type": "string", "enum": ["keep", "delete", "dismiss"]},
            "shape_ids": {"type": "array", "maxItems": 200, "items": {"type": "string"}},
            "sheets": {"type": "array", "maxItems": 20, "items": {"type": "string"},
                       "description": "sheet numbers (A610) or ids: every shape there the op applies to"},
            "finish_tags": {"type": "array", "maxItems": 20, "items": {"type": "string"}},
            "reason": {"type": "string", "maxLength": 300, "description": "the person's request, in their words"},
            "approval_id": {"type": "string", "maxLength": 80},
        }, ["op"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/shape-review",
        "body": ("op", "shape_ids", "sheets", "finish_tags", "reason", "approval_id"), "kind": "write",
    },
    {
        "name": "revise_proposal",
        "description": ("REVISE a pending proposal in place instead of withdraw + re-propose — the floor model's rooms "
                        "included: verts_norm to reshape it (square a bevel at a door, pull an edge back to a wall or a "
                        "transition line; every NEW corner must sit on a drawn line, read them with get_sheet_vectors), "
                        "candidate_id to replace its outline with a server one (combine_candidates on its shape ID: difference "
                        "to cut a neighbour out, union to merge, intersection to clip; or a trace), condition_id to reassign, "
                        "measure_role to flip what it measures, label to relabel, openings to DEDUCT a door or window from "
                        "a wall-finish run (surface_area: wall tile, paint): [{mark}] takes the size from the door/window "
                        "schedule row of that mark (cite the row in your reply); an opening no schedule sizes needs w_ft, "
                        "h_ft and source; height_ft re-runs a wall-finish run at a new height (wall SF and openings "
                        "recomputed; height_source: who gave it, e.g. 'stated by the person'). It stays pencil for the person's Accept; "
                        "accepted shapes go through correct_accepted_shapes. Sheets never change on a revision. "
                        "MANY SHAPES: pass `revisions` (up to 100 items) in ONE call; never one call per shape. A shape the "
                        "gate refuses is listed under `refused` and the rest still land."),
        "input_schema": _obj({
            "shape_id": {"type": "string", "description": "your shape's id from propose_takeoff's reply (or get_annotations); omit when passing `revisions`"},
            "revisions": {"type": "array", "minItems": 1, "maxItems": 100,
                          "description": "BATCH: one entry per pending proposal to revise, each with its own fields. Replaces shape_id and the top-level fields.",
                          "items": _obj({"shape_id": {"type": "string"},
                                         "verts_norm": {**_VERTS, "minItems": 1}, "measure_role": _MEASURE_ROLE,
                                         "candidate_id": {"type": "string", "description": "replace the outline with this candidate's"},
                                         "condition_id": {"type": "string", "description": "reassign to this existing condition"},
                                         "label": {"type": "string", "description": "replace the label; empty string removes it"},
                                         "openings": _OPENINGS, "height_ft": _RUN_HEIGHT, "height_source": _HEIGHT_SOURCE},
                                        ["shape_id"])},
            "verts_norm": {**_VERTS, "minItems": 1},
            "candidate_id": {"type": "string", "description": "replace the outline (and cutouts) with this candidate's"},
            "condition_id": {"type": "string", "description": "reassign to this existing condition"},
            "measure_role": _MEASURE_ROLE,
            "label": {"type": "string", "description": "replace the label; empty string removes it"},
            "openings": _OPENINGS,
            "height_ft": _RUN_HEIGHT,
            "height_source": _HEIGHT_SOURCE,
        }),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-shapes/revise",
        "body": ("shape_id", "verts_norm", "candidate_id", "condition_id", "measure_role", "label", "openings", "height_ft",
                 "height_source", "revisions"),
        "kind": "pencil",
    },
    {
        "name": "combine_candidates",
        "description": ("Geometry operations on candidate IDs, or on floor SHAPE IDs (a pending proposal or an accepted shape, from get_annotations or a takeoff reply): pass a shape ID to cut a neighbour or a traced piece out of it, merge it, or clip it. op split with ONE linear ID returns straight legs in travel order, without changing total length. Area pieces are preserved by default; min_piece_area_sf is an explicit 0-1 SF discard threshold, with discarded locations in the receipt. Candidate operations use their confirmed region/axis frame and refuse cross-region mixing. Fix room geometry server-side: op 'union' joins rooms the "
                        "takeoff counts as one (gap_ft about 0.5 joins across the wall between them); op 'intersection' clips to all selected area boundaries; op 'difference' cuts the "
                        "later candidates out of the first, e.g. a hall merged into a corridor (trace_room the hall "
                        "first). Returns NEW candidate IDs with SF previews and bounded added/removed region locations; put one back on the "
                        "shape it came from with revise_proposal candidate_id (pending) or correct_accepted_shapes (accepted), and "
                        "propose extra pieces with propose_candidates. For a LINEAR run, put its ID first and area IDs after it: intersection clips to their common area, difference excludes their union. Returns ordered run IDs and linear_repair with kept/removed LF and bounded removed-segment locations; retains retracing and short fragments, never joins runs. Linear union is unsupported. Pass scope_candidate_id when checking an explicit scope to get refreshed coverage in repair.scope_after (areas) or linear_repair.scope_after (path LF). Pre-repair coverage is stale for repaired results. Nothing is proposed by this call."),
        "input_schema": domain_schema("combine_candidates", "input"),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-candidates/combine",
        "body": ("op", "candidate_ids", "gap_ft", "scope_candidate_id", "min_piece_area_sf"), "kind": "read", "timeout": 30.0, "result_limit": 20000,
    },
    # ── hosted floor model (it33b; a separate GPU service). Room detection is general platform: no suite gate. Offered
    # only where the model is configured (2026-11-07: with it unplugged, a call was a wasted round); when a configured
    # model cannot run (credits, no answer, failed job) it says so at once and the rooms are traced ──
    {
        "name": "floor_model_start",
        "description": ("LOW-LEVEL raw room detector on ONE floor/finish plan sheet. For any normal floor takeoff request, "
                        "ALWAYS call `floor_takeoff` instead — `floor_takeoff` runs this same GPU model AND proposes all "
                        "rooms straight onto the canvas in one call (saving 10+ list_candidates rounds). Use "
                        "floor_model_start ONLY when you specifically need a raw job_id for floor_model_click or raw "
                        "candidate inspection. The sheet must be open on the canvas with its scale confirmed. Use on plan "
                        "sheets only (never RCPs, elevations, or details). If the floor model cannot run, it answers at "
                        "once with fallback_reason: tell the person in one line and trace from wall lines (takeoff_method floor)."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "sheet key \"file.pdf#page\""},
        }, ["sheet_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/floor-model/start",
        "body": ("sheet_id",), "kind": "read", "timeout": 75.0, "view": "floor_model_status", "result_limit": 16000,
        "service": "floor_model",
    },
    {
        "name": "open_sheet",
        "description": ("OPEN a sheet of this project's drawings for the person: it appears on their canvas, joins this run's "
                        "picked sheets (so counts and proposals on it can land in this same request), and the canvas "
                        "switches to it. Use it whenever the work needs a sheet that is not open (a trade's plans, a "
                        "schedule sheet) or the person asks to see one; never tell them to open it themselves. Sets no scale: "
                        "counts work at once, measured lengths/areas need its scale confirmed on the canvas."),
        "input_schema": _obj({"sheet_id": {"type": "string", "description": "sheet key \"file.pdf#page\""}}, ["sheet_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-open-sheet",
        "body": ("sheet_id",), "kind": "read",
    },
    {
        "name": "stitch_sheets",
        "description": ("JOIN 2-4 sheets that continue each other across a match line (a floor drawn in parts: A101 + A102) "
                        "into ONE stitched working surface on the canvas, so a room crossing the match line is traced once "
                        "with one quantity. Members butt flush left to right; the stitch inherits the members' scale when "
                        "they agree. Returns stitch_id (a sheet key \"stitch:<id>\" usable wherever a sheet_id is) and a "
                        "seam_check: passed only when wall linework continues across the match line within 0.50\" and "
                        "0.25 deg. When it is withheld, align_stitch with the same feature's point on two members, or "
                        "measure the sheets separately; never present a withheld stitch as aligned."),
        "input_schema": _obj({"sheet_ids": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 4,
                                            "description": "member sheet keys \"file.pdf#page\", left to right"},
                              "name": {"type": "string", "description": "optional label, e.g. \"Level 1 (A101+A102)\""}},
                             ["sheet_ids"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/stitches",
        "body": ("sheet_ids", "name"), "kind": "write", "timeout": 120.0, "result_limit": 12000,
    },
    {
        "name": "align_stitch",
        "description": ("ALIGN a stitch's match line: give the SAME drawn feature (a wall corner, a grid intersection at the "
                        "match line) as point_norm [u, v] in each member sheet's own 0..1 frame (as view_sheet shows that "
                        "sheet alone) - anchor stays, moving's sheet slides so the points coincide. Or nudge one member by "
                        "{sheet_id, dx, dy} canvas px (2 px per PDF point). check_only re-runs the seam check. Refused "
                        "while takeoff lives on the stitch (moving sheets would shift it off its ink). Returns the new "
                        "placement and the seam_check; report a withheld check as withheld, with its reasons."),
        "input_schema": _obj({
            "stitch_id": {"type": "string", "description": "\"stitch:<id>\" from stitch_sheets"},
            "anchor": {"type": "object", "properties": {"sheet_id": {"type": "string"},
                       "point_norm": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}},
                       "required": ["sheet_id", "point_norm"]},
            "moving": {"type": "object", "properties": {"sheet_id": {"type": "string"},
                       "point_norm": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}},
                       "required": ["sheet_id", "point_norm"]},
            "nudge": {"type": "object", "properties": {"sheet_id": {"type": "string"}, "dx": {"type": "number"},
                      "dy": {"type": "number"}}, "required": ["sheet_id", "dx", "dy"]},
            "check_only": {"type": "boolean"}}, ["stitch_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/stitches/{stitch_id}/align",
        "path_args": ("stitch_id",), "body": ("anchor", "moving", "nudge", "check_only"), "kind": "write",
        "timeout": 120.0, "result_limit": 12000,
    },
    {
        "name": "count_takeoff",
        "description": ("THE count takeoff of ONE plan sheet in one call, for any trade whose schedule gives each fixture or "
                        "device a MARK that the plan draws as a tag (plumbing P-1/P-1A, light fixtures A/AE/M01, equipment, "
                        "devices, doors, FF&E). Pass the schedule's marks (with each row's description); every tag of those "
                        "marks on the sheet gets a pencil count marker under a count condition of that mark, created from the "
                        "documents when missing. Tags inside schedules and marks named in notes are not counted; a re-run "
                        "adds only new ones. Make it your FIRST write on a count takeoff once you have the schedule's marks; "
                        "call it once per plan sheet of the trade. Untagged symbols: symbol_sweep. Its read block gives the counts "
                        "per mark: do not re-view the sheet to confirm them unless read.unresolved lists a mark. Keynote numbers "
                        "mean different work on different sheets (demolition 1 = remove, new work 1 = install): give each mark "
                        "the count condition it belongs to (condition: an existing id or tag, or a new name to make), and a region to count one plan of "
                        "a sheet only. Keyed-notes legends and drawing titles are not counted."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "the PLAN sheet the tags are drawn on (\"file.pdf#page\"), open on the canvas"},
            "trade": {"type": "string", "description": "the trade, e.g. plumbing, electrical, mechanical, doors"},
            "marks": {"type": "array", "minItems": 1, "maxItems": 60,
                      "items": _obj({"mark": {"type": "string", "description": "the schedule mark exactly as tagged, e.g. P-1A"},
                                     "description": {"type": "string", "description": "the schedule row's description"},
                                     "condition": {"type": "string", "description": "the count condition the markers go to: an existing id "
                                                   "or tag, or a new name (made as a count condition); blank makes one "
                                                   "named after the mark"}},
                                    ["mark"])},
            "region": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4,
                       "description": "optional [x0, y0, x1, y1] page fractions: count only tags inside"},
        }, ["sheet_id", "trade", "marks"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/count-takeoff",
        "body": ("sheet_id", "trade", "marks", "region"), "kind": "pencil", "timeout": 60.0,
    },
    {
        "name": "wall_finish_takeoff",
        "description": ("Wall finishes of ONE plan sheet in one call (paint, wall tile, drywall faces, wall coverings) as "
                        "SURFACE AREA runs (perimeter x height = wall SF, measure_role surface_area), from the rooms already "
                        "on it. Use this for every paint and wall tile takeoff; never floor area or linear runs. It reads "
                        "the documents itself: each room's WALL codes from the room finish schedule, or from the room's tag "
                        "box on the plan when there is no schedule; each room's ceiling height from the schedule, else from "
                        "the RCP's ceiling tags at that room (C1 9'-0\", 9'-0\" A.F.F.); and the interior elevations' wall "
                        "tile with its dimensioned height on every wall, the paint running from the tile up to the ceiling. "
                        "A finish on one wall only (a lavatory wall's tile, an accent wall) comes back in needs_you with its "
                        "wall and height: take it with propose_takeoff measure_role surface_area and height_ft. Run "
                        "floor_takeoff first. Door and window openings from the schedules come off each room they open "
                        "into (net and gross reported; unplaced rows listed). needs_you lists rooms whose schedule gives no "
                        "code or height (carried or left, with why) and any opening carried at the 3'-0\" x 7'-0\" "
                        "allowance. The result's read block lists the schedule used and each room's wall code: do not re-read "
                        "the schedule or re-view the sheet unless read.unresolved lists something. WALL TILE and any wall "
                        "finish the schedule does not list (an enlarged plan, an interior elevation or a finish note gives "
                        "it, e.g. 'WT5 to 6'-8\" ALL 4 WALLS'): pass codes with its height, the rooms (numbers or names, "
                        "'all', or 'wet' for restrooms/showers/janitor rooms) and the citation; the runs are wall SF at that "
                        "height less the openings, never LF. A height the PERSON states goes in stated_heights (over the "
                        "documents' height). Measure only what was asked: pass only_codes with the code(s) the person names (a "
                        "call naming codes measures only those); a room and finish already run is never run twice, a "
                        "pending one at another stated height is revised in place. Do not draw wall tile with derive_base or trace_line. A finish drawn ON AN "
                        "INTERIOR ELEVATION sheet (no rooms there): elevation_wall_area takes the faces off that sheet; when its faces "
                        "cannot be closed to the dimensioned tile line, this tool with only_codes:[code] is the fallback "
                        "in the same turn: it reads each room's interior elevations and runs the tile at that room's "
                        "dimensioned height (no codes[] needed). A one-wall code comes back in needs_you with its wall and "
                        "plan side: measure it on the elevation."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "the floor/finish plan sheet with room shapes"},
            "codes": {"type": "array", "maxItems": 20,
                      "description": "wall finishes the room finish schedule does not list, from where the documents give them",
                      "items": _obj({
                          "code": {"type": "string", "description": "the finish code as printed, e.g. WT5"},
                          "height_ft": {"type": "number", "exclusiveMinimum": 0, "maximum": 40,
                                        "description": "the height it runs to, in feet (6'-8\" = 6.667)"},
                          "rooms": {"anyOf": [{"type": "string", "enum": ["all", "wet"]},
                                              {"type": "array", "items": {"type": "string"}, "minItems": 1}],
                                    "description": "room numbers or names on this sheet, or 'all', or 'wet'"},
                          "citation": {"type": "string", "description": "sheet and note, e.g. 'ID206 detail 09: ALL 4 WALLS'"},
                      }, ["code", "height_ft", "rooms"])},
            "only_codes": {"type": "array", "maxItems": 30, "items": {"type": "string"},
                           "description": "measure only these finish codes (e.g. [\"WT-3\"]); [\"all\"] runs every code"},
            "stated_heights": {"type": "array", "maxItems": 20,
                               "description": "wall heights the person stated in chat, recorded as stated by the person",
                               "items": _obj({
                                   "height_ft": {"type": "number", "exclusiveMinimum": 0, "maximum": 40},
                                   "codes": {"type": "array", "items": {"type": "string"},
                                             "description": "only these finishes (omit: every finish in the rooms)"},
                                   "rooms": {"anyOf": [{"type": "string", "enum": ["all", "wet"]},
                                                       {"type": "array", "items": {"type": "string"}, "minItems": 1}]},
                                   "quote": {"type": "string", "description": "the person's words"},
                               }, ["height_ft"])},
        }, ["sheet_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/wall-finish-takeoff",
        "body": ("sheet_id", "codes", "only_codes", "stated_heights"), "kind": "pencil", "timeout": 90.0,
    },
    {
        "name": "elevation_wall_area",
        "description": ("Wall tile or any wall finish DRAWN ON AN INTERIOR ELEVATION sheet (no rooms needed): the tiled face "
                        "of each wall as wall SF. Use it whenever the person says a finish is drawn or tagged on the "
                        "elevations (\"WT-1 and WT-2 are on the A610 elevations\"): the extents ARE drawn, so take them off "
                        "here; never answer that the elevation has no rooms, and never send it to an RFI. Step 1, no "
                        "regions: it finds where the code is tagged and, per tag, the WHOLE tiled field of the view its "
                        "leader points into (the drawn coursing up to the top-of-tile line, the top of base and around "
                        "openings, at the view's own scale) as faces with SF and a total per view, plus same-pattern "
                        "fields no tag reaches (untagged_fields); nothing written. Step 2: pass every view's faces as "
                        "regions [{verts_norm, label (room and wall or view), citation (sheet and view)}] with "
                        "propose:true (a face from step 1 as given; an outline of your own needs corners on the "
                        "elevation's lines, from get_sheet_vectors, refused corner by corner otherwise) and each lands "
                        "as one pencil wall-SF run for the person's Accept. A face already on that view is never "
                        "re-drawn by a later turn: to fix one, pass replaces (its shape_id) and reason; it is revised "
                        "in place. The elevation needs its own scale (the view title's): if it has none, "
                        "offer it to the person first. condition: an area condition for the finish (add_condition it, e.g. "
                        "WT-1, if missing). When the faces cannot be closed to the tile line the views dimension, never "
                        "stop: take the code off the plan's rooms with wall_finish_takeoff only_codes:[code] in the same "
                        "turn (it uses each room's dimensioned elevation height)."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "the interior elevation sheet's key"},
            "condition": {"type": "string", "description": "the wall finish's condition id or tag (an area condition)"},
            "code": {"type": "string", "description": "step 1: the tag to look for, when it differs from the condition's tag"},
            "regions": {"type": "array", "minItems": 1, "maxItems": 200,
                        "description": "step 2: the tiled faces to propose, one outline each",
                        "items": _obj({"verts_norm": {**_VERTS, "minItems": 3},
                                       "label": {"type": "string"}, "citation": {"type": "string"},
                                       "replaces": {"type": "string", "description": "the shape_id of the face this "
                                                    "outline re-draws (needs reason)"}}, ["verts_norm"])},
            "reason": {"type": "string", "description": "why a face is re-drawn (replaces): what the drawing shows"},
            "propose": {"type": "boolean", "description": "true writes the regions as pencil; false only measures them"},
            "tol_in": {"type": "number", "minimum": 1, "maximum": 12, "description": "corner anchor tolerance in inches (default 8)"},
        }, ["sheet_id", "condition"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/elevation-wall-area",
        "body": ("sheet_id", "condition", "code", "regions", "reason", "propose", "tol_in"), "kind": "pencil", "timeout": 60.0,
    },
    {
        "name": "ceiling_takeoff",
        "description": ("Ceilings per room in ONE call, from the rooms already on the floor plan: each room's ceiling type from "
                        "the room finish schedule, else the RCP's tag inside it, else the type most rooms have (carried, a "
                        "Decision); its height likewise. Drawn as pencil ceiling areas on the RCP when the RCP is the same "
                        "drawing as the plan (it needs no confirmed RCP scale: the areas are the plan rooms'), else the SF "
                        "per type is reported. It reuses the rooms already on the plan: run floor_takeoff first only when the plan has none yet "
                        "(and say in one line that the room outlines come first, as pencil); never stop at a missing RCP "
                        "scale or schedule."),
        "input_schema": _obj({"sheet_id": {"type": "string", "description": "optional: the floor plan with the room shapes"}}, []),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/ceiling-takeoff",
        "body": ("sheet_id",), "kind": "pencil", "timeout": 120.0,
    },
    {
        "name": "painter_trim_takeoff",
        "description": ("The painter's door items in ONE call, from the door schedule: painted door leaves (EA, SF both faces), "
                        "painted frames (EA, LF = 2 x height + width), casing/trim LF where called, window trim where a "
                        "window schedule calls it. Prefinished, factory, anodized, stained and laminate items are left out; "
                        "rows that do not say paint or stain come back in finish_not_stated. A pencil count marker lands at "
                        "each painted door's tag (DOOR-PT / FRAME-PT / CASING-PT), every item citing its schedule row. "
                        "Leave sheet_id empty to let the server find the plan that tags the doors."),
        "input_schema": _obj({"sheet_id": {"type": "string", "description": "optional: the plan sheet that tags the doors"}},
                             []),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/painter-trim-takeoff",
        "body": ("sheet_id",), "kind": "pencil", "timeout": 90.0,
    },
    {
        "name": "trade_takeoff",
        "description": ("THE whole count takeoff of a fixture trade in ONE call: plumbing (plumbing fixture schedule), electrical "
                        "/ lighting (light fixture schedule), mechanical (air devices). The server reads the trade's schedule "
                        "from the plan index, finds every plan sheet that tags its marks, opens them and places a pencil count "
                        "marker on every tag, one condition per mark, and checks the totals against the schedule's QTY. "
                        "Make it your FIRST call for those trades; then report totals, schedule_differences and "
                        "marks_not_tagged. status no_schedule: read the schedule and use count_takeoff per sheet. The result "
                        "already carries the schedules, marks and per-sheet counts it read: do not re-find the schedule or "
                        "re-view the sheets unless read.unresolved lists something."),
        "input_schema": _obj({"trade": {"type": "string", "enum": ["plumbing", "electrical", "lighting", "mechanical"]}}, ["trade"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/trade-takeoff",
        "body": ("trade",), "kind": "pencil", "timeout": 120.0,
    },
    {
        "name": "roof_takeoff",
        "description": ("THE roof takeoff of a roof plan in ONE call, zero model tokens: reads the sheet's own linework. "
                        "Low-slope (membrane): the roof field inside the parapet (plan SF, sloped SF at the printed 1/4\" per "
                        "foot), parapet LF and thickness, panel / standing-seam roofs beside it (plan SF), and roof drains, "
                        "overflows, scuppers, downspouts, crickets, curbs, walk pads and vents from text tags and keynote "
                        "tags. Pitched: every plane, ridge / hip / valley / rake / eave / headwall LF and sloped SF from the "
                        "plane solve (unique or withheld). Roof areas land as pencil shapes awaiting Accept. Make it your "
                        "FIRST call for any roof / roofing ask; leave sheet_id empty to let the server find the ROOF PLAN. "
                        "Give pitch_in_12 only when the documents or the person state it (stroke-lettered 'SLOPE 4/12' is "
                        "not text). Report every withheld item with its reason; never trace the roof by hand instead."),
        "input_schema": _obj({"sheet_id": {"type": "string", "description": "optional: the roof plan sheet"},
                              "pitch_in_12": {"type": "number", "description": "optional: rise in 12, as the documents give it"}},
                             []),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/roof-takeoff",
        "body": ("sheet_id", "pitch_in_12"), "kind": "pencil", "timeout": 90.0,
    },
    {
        "name": "doors_windows_takeoff",
        "description": ("THE doors & windows takeoff in ONE call, zero model tokens: the DOOR SCHEDULE's rows (each door number "
                        "once) grouped by door type and size, matched to the door tags on the plan sheets, with frames per "
                        "frame type and doors per hardware set where the schedule gives them, what each hardware set holds "
                        "(hardware.sets: items and quantities as the drawings print them, totalled over its doors in "
                        "hardware.items; a set the drawings do not print says so: it is in the specification), the install "
                        "items the schedule states (install_items: glazing per type, fire-rated openings, the comments "
                        "column's thresholds/undercuts, finishes, existing parts kept), the same lines split by trade (trades: doors & frames, door hardware, glazing, painting, electrical for electrified hardware, access control, by others; per_opening counts how many priced lines one tag carries, example lists one opening's lines), and the WINDOW SCHEDULE's types "
                        "counted from the window tags (checked against its QTY). One pencil count marker at each located "
                        "tag under a condition per type, every condition citing its schedule rows. Make it your FIRST call "
                        "for a doors, frames, hardware or windows takeoff. Report counts per type with the schedule "
                        "citation, frames, hardware sets with their items and totals, the install items, and every needs_you "
                        "row (scheduled doors found on no plan, tags with "
                        "no schedule row, existing doors, window counts that differ); never recount by hand. With no "
                        "schedule rows (absent, blank, unreadable) it counts the doors from the swings drawn on the plans "
                        "by leaf width and the windows from their tags or the glass in the walls: report those quantities, "
                        "never zero or 'schedule not machine-readable'. Leave sheet_id "
                        "empty to let the server find the plans. Then follow takeoff_method(doors_windows): look at every "
                        "plan's markers on an overlay, place or delete what it got wrong, resolve each needs_you row. "
                        "(Painted leaves/frames are painter_trim_takeoff.)"),
        "input_schema": _obj({"sheet_id": {"type": "string", "description": "optional: a plan sheet to read first"},
                              "only": {"type": "string", "enum": ["", "doors", "windows"],
                                       "description": "the takeoff tool's one object: only its markers, on sheet_id"}}, []),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/doors-windows-takeoff",
        "body": ("sheet_id", "only"), "kind": "pencil", "timeout": 120.0, "result_limit": 16000,
    },
    {
        "name": "takeoff",
        "description": ("THE takeoff tool, for any trade or object, in one call: \"run a doors takeoff\" -> what: "
                        "\"doors\"; \"run a HVAC takeoff\" -> what: \"HVAC\"; floor finishes, walls, windows, "
                        "electrical, sprinkler heads, casework, anything. Say what the person asked for in their words; "
                        "the app finds the trade, the schedules and legends the Plan Indexer read for it, and the company's "
                        "model for the object when it has one (a model runs only on the one sheet: the sheet named, or the "
                        "sheet on screen). Conditions are created and every find placed as pencil for the person to keep "
                        "or dismiss. Its numbers are the model's: then do the check-and-fix pass the turn asks for (add what it missed, withdraw what is wrong) and report both; never call it again for the same "
                        "ask in this turn. It WRITES pencil: only for an ask to take off / count / measure / run a "
                        "takeoff, never for a question about a schedule or what is already taken off."),
        "input_schema": _obj({
            "what": {"type": "string", "maxLength": 200,
                     "description": "what to take off, in the person's words: doors, walls, HVAC, floor finishes, ..."},
            "sheets": {"type": "array", "items": {"type": "string", "maxLength": 300}, "maxItems": 12,
                       "description": "sheets the person named (key \"file.pdf#page\" or number, e.g. A101); empty: the "
                                      "sheet on screen for a model, the trade's own sheets otherwise"},
            "levels": {"type": "array", "items": {"type": "string", "maxLength": 60}, "maxItems": 6,
                       "description": "optional: the levels the person named (Level 2, Roof), for a trade's takeoff"},
            "measure_kind": {"type": "string", "enum": ["count", "linear", "area", "volume"],
                             "description": "optional: how to measure an ask no trade claims (a generic takeoff)"},
            "model": {"type": "string", "maxLength": 120,
                      "description": "optional: the slug of one of the company's models in My models to run (find_tools "
                                     "lists them; an unknown slug answers with the list); leave out to let the app pick "
                                     "the model from the words"},
            "screen_sheet": {"type": "string", "maxLength": 300, "description": "filled in by the app"},
        }, ["what"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/run-takeoff",
        "handler": "object_takeoff", "kind": "pencil", "timeout": 300.0, "result_limit": 16000,
    },
    {
        "name": "set_condition_height",
        "description": ("Set a condition's height from the DOCUMENTS with its source: param height_ft for walls / wall "
                        "tile / wainscot / backsplash / casework (wall-type legend, sections, RCP ceiling heights, 'to deck', "
                        "interior elevations, finish schedule 'to 48 AFF'), mount_height_ft for devices and fixtures "
                        "(E-sheet legend / general notes, ADA mounting notes, specs). Find it first with sheet_facts / "
                        "search_record / spec_facts / schedule_facts / room_facts / find_text. When no document gives it, "
                        "pass assumed: true with the typical figure and say so as a question (e.g. receptacles 18\" AFF): "
                        "never leave a height blank."),
        "input_schema": _obj({
            "condition_id": {"type": "string", "description": "condition id or finish tag"},
            "height_ft": {"type": "number", "exclusiveMinimum": 0, "maximum": 60, "description": "feet (4'-0\" = 4)"},
            "source": {"type": "string", "maxLength": 200, "description": "sheet and note, e.g. 'A1.0 wall types: to deck, 14\'-0\"'"},
            "assumed": {"type": "boolean", "description": "true: no document gives it; a labelled typical figure"},
            "param": {"type": "string", "enum": ["height_ft", "mount_height_ft", "bottom_ft"],
                      "description": "bottom_ft: a fur-down / soffit's underside elevation ('FINISHES AT 6\'-8\" A.F.F.')"},
        }, ["condition_id", "height_ft"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/condition-height",
        "body": ("condition_id", "height_ft", "source", "assumed", "param"), "kind": "pencil", "timeout": 30.0,
    },
    {
        "name": "move_condition_trade",
        "description": ("Move a condition to another trade (e.g. from General to flooring, doors, windows, electrical). Its "
                        "shapes, build-up and review state stay; it joins the project's package for that trade, which is "
                        "added when the project has none. Use it when a condition landed under the wrong trade."),
        "input_schema": _obj({"condition_id": {"type": "string", "description": "condition id or finish tag"},
                              "trade": {"type": "string", "description": "flooring, doors, windows, electrical, plumbing, painting, …"}},
                             ["condition_id", "trade"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-condition-trade",
        "body": ("condition_id", "trade"), "kind": "pencil", "timeout": 30.0,
    },
    {
        "name": "find_doors",
        "description": ("Kentucky AI's door detector on ONE plan sheet (the company's Kentucky AI models, billed per sheet; "
                        "no Plan Indexer needed). Finds swing doors, cased openings and some sliding/bifold/overhead doors from the page "
                        "image, including scanned sheets, and places each as a pencil count suggestion under DR-CHECK "
                        "labelled 'check'. Needs the sheet's scale. Use it to count doors when takeoff(doors) is "
                        "unavailable or to catch doors with no tag; then look at an overlay and have the person accept or "
                        "delete each."),
        "input_schema": _obj({"sheet_id": {"type": "string", "description": "the plan sheet, \"file.pdf#page\""}}, ["sheet_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/find-doors",
        "body": ("sheet_id",), "kind": "pencil", "timeout": 300.0, "result_limit": 8000,
    },
    {
        "name": "framing_takeoff",
        "description": ("THE framing / partition takeoff of ONE plan sheet in one call, from the sheet's WALL TYPES (or "
                        "PARTITION TYPES) legend. Wall centerlines are for framing/drywall only; never use them as "
                        "roof/floor/ceiling area edges or paint/base/flashing finish limits. Every wall drawn with a "
                        "legend type's hatch is measured and drawn as a "
                        "pencil line under a framing condition per NEW wall type that is ours, with LF, studs (at the "
                        "legend's spacing), top+bottom track and, given height_ft, board SF per the sides the legend "
                        "states. Existing, demised and by-others walls (cooler/freezer by the manufacturer) are reported, "
                        "never framed. Needs the sheet's scale. Pass height_ft only when the person or the documents give "
                        "the wall height. Use it FIRST for any framing, stud, partition, drywall or wall-type takeoff. "
                        "With no hatch legend on the sheet it reads every wall the plan draws instead, types each by the "
                        "set's wall tags (legend on any sheet, outlined lettering included) and carries untagged walls and "
                        "the wall height as Decisions: it never comes back empty on a vector plan, so never answer "
                        "'no wall types' without calling it."),
        "input_schema": _obj({"sheet_id": {"type": "string", "description": "sheet key \"file.pdf#page\""},
                              "height_ft": {"type": "number", "description": "wall height in feet, only when stated"},
                              "propose": {"type": "boolean",
                                          "description": "false answers a wall type question (stud size, spacing, "
                                                         "board layers, which types are ours) without drawing; default true"}},
                             ["sheet_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/framing-takeoff",
        "body": ("sheet_id", "height_ft", "propose"), "kind": "pencil", "timeout": 60.0, "result_limit": 12000,
    },
    {
        "name": "floor_takeoff",
        "service": "floor_model",
        "description": ("THE room/floor takeoff of ONE floor or finish plan sheet in one call: runs the floor model (or reuses its "
                        "finished job), checks every room against the plan's room tags, splits rooms the model merged at open "
                        "doorways, proposes every room whose schedule floor code matches one condition as pencil, then the open "
                        "area (lobby, corridor) left in merged rooms. Usually 15-30 s (fast CAD-snapped Beta model). Returns proposed rooms per finish, what "
                        "was dropped (schedule/legend areas), qa_spots, and needs_you: candidate IDs it could not place, each with what to "
                        "do. Make it your FIRST call on a floor, flooring or room takeoff of a plan sheet (add_condition for "
                        "missing floor codes first only if TAKEOFF STATE shows none). It leaves the floors pencil; base and "
                        "transitions are NOT held for Accept: derive them from these pencil rooms in the same turn "
                        "(derive_base include_pencil:true, then derive_transitions). status running: call it again with the "
                        "same sheet_id. status none_proposed: nothing was proposed; refused / errors: writes the server "
                        "refused (not drawing gaps): say so. The sheet must be open on the canvas with its scale confirmed; never on an RCP, "
                        "elevation, enlarged plan or detail. The result's read block names the room finish schedule it used and each "
                        "room's matched row: do not re-search, re-read or re-view the sheet to confirm it unless read.unresolved "
                        "or needs_you lists something. When the result is from a vf* model (vf10/vf11/vf12 CAD-snapped Beta), "
                        "rooms are ALREADY snapped to drawn wall faces and door centerlines: DO NOT hand-trace rooms from "
                        "get_sheet_vectors, DO NOT page list_candidates, and DO NOT visually inspect clean rooms. Only inspect "
                        "the top 1-2 flagged qa_spots (closed_by: env or merged) with tight crops, fix clear errors, and finish fast."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "sheet key \"file.pdf#page\""},
        }, ["sheet_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/floor-takeoff",
        "body": ("sheet_id",), "kind": "pencil", "timeout": 150.0, "result_limit": 16000,
    },
    {
        "name": "run_takeoff",
        "description": ("Run a trade's whole takeoff as the server's fixed procedure (procedures.engine): sheets from the "
                        "project record, scale, scope and conditions from the schedules / legends / specs, the trade's "
                        "measure tool, each item assigned through record links (room tag, hatch, callout, symbol, mark, "
                        "linetype), quantities with waste in code, reconcile, pencil proposals and decisions. Returns the "
                        "receipt and its `text`: recite the text; do not recount, re-measure or re-derive its numbers. "
                        "trade: floors, walls, framing, ceilings, paint, doors, windows (doors_windows: both), glazing, electrical, low_voltage, "
                        "plumbing_fixtures, plumbing_piping, mechanical, hvac_ductwork, fire_alarm, fire_sprinkler, "
                        "roofing, linear_runs, counts, concrete, masonry, steel, insulation, cladding, waterproofing, "
                        "casework, specialties, signage, site, landscaping, demolition, or generic:<code family or "
                        "schedule kind> for any other trade. status needs_scale / still_running / none_proposed are "
                        "answers: say them as the text does. It WRITES pencil proposals: call it only when the person "
                        "asked for a takeoff in words (take off, measure, place, draw, run the takeoff). A question "
                        "(\"how many doors are on the schedule\", \"what fixtures are in the restrooms\") or a count of "
                        "what is already taken off is answered from schedule_facts / count_facts / the record, never by "
                        "running this. The receipt names the sheet it ran on: say it."),
        "input_schema": _obj({
            "trade": {"type": "string", "description": "the trade (see the list), e.g. floors"},
            "sheets": {"type": "array", "items": {"type": "string"}, "maxItems": 12,
                       "description": "optional sheet keys the person named or picked; the procedure says why when one "
                                      "is not a sheet for the trade"},
            "screen_sheet": {"type": "string", "maxLength": 300,
                             "description": "the sheet open on screen: used when no sheet is named and it is a sheet "
                                            "for the trade"},
            "only_these": {"type": "boolean",
                           "description": "true when the person limited the takeoff to sheets (\"on this sheet\", \"just "
                                          "A2.1\"): put those sheets (this sheet = the one on screen) in `sheets`; the run "
                                          "never moves to other sheets, and a sheet that is not one for the trade is "
                                          "answered as such (say why, and which sheets are) instead of taken off elsewhere"},
            "levels": {"type": "array", "items": {"type": "string", "maxLength": 8}, "maxItems": 6,
                       "description": "record level ids the ask names (L1, L2, B1): that level's sheets for the trade"},
            "measure_kind": {"type": "string", "enum": ["area", "linear", "count", "volume"],
                             "description": "only with generic:<…>: how that trade is measured"},
        }, ["trade"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/run-takeoff",
        "handler": "run_takeoff", "kind": "pencil", "timeout": 300.0, "result_limit": 16000,
    },
    {
        "name": "floor_model_status",
        "service": "floor_model",
        "description": ("Check a floor_model_start job; the call itself waits up to ~25 s (what the turn can spare) for a "
                        "running job. When done: one row per room — candidate_id, SF, the room's tag/name, the room check "
                        "verdict (room / merged / not_a_room / untagged), the tags inside, the schedule FLOOR code and the "
                        "existing condition_id it matches — plus any room withheld and why. Geometry stays on the server; "
                        "valid cutouts are preserved. Repeat calls return the same candidate IDs. Still running after the wait: "
                        "do other prep and check once more near the end of the turn, never back to back. sheet_id instead of "
                        "job_id finds the latest job on that sheet."),
        "input_schema": {**_obj({
            "job_id": {"type": "string", "description": "from floor_model_start"},
            "sheet_id": {"type": "string", "description": "Instead of job_id, inspect a process_floor_sheet cached job by source sheet"},
        }, [])},   # job_id OR sheet_id: enforced in _build; Anthropic rejects a top-level anyOf (it fails the whole request)
        "method": "GET", "path": "/api/projects/{project_id}/canvas/floor-model/{job_id}",
        "path_args": ("job_id",), "kind": "read", "timeout": 60.0, "view": "floor_model_status", "result_limit": 16000,
    },
    {
        "name": "floor_model_click",
        "service": "floor_model",
        "description": ("The room under one point of a sheet the floor model already finished (x, y = 0..1 fractions of the page as "
                        "shown). For a room the model missed or merged: returns one candidate ID, from the model's rooms or, if no "
                        "room is there, the closed face under the point (source='face': check it is floor)."),
        "input_schema": _obj({
            "job_id": {"type": "string", "description": "a finished floor_model_start job"},
            "x": {"type": "number", "minimum": 0, "maximum": 1},
            "y": {"type": "number", "minimum": 0, "maximum": 1},
        }, ["job_id", "x", "y"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/floor-model/{job_id}/click",
        "path_args": ("job_id",), "body": ("x", "y"), "kind": "read", "timeout": 60.0,
    },
    {
        "name": "derive_base",
        "suite": "flooring",
        "description": ("Derive wall base from the rooms — the most mechanical Division 9 derivation: "
                        "base LF = room perimeter − door openings. THE way to take off base: never trace base with "
                        "trace_line. Rooms you just proposed are PENCIL and that is fine: pass include_pencil:true and "
                        "derive base in the SAME turn as the floors, never wait for or ask the person to Accept the "
                        "rooms first (one Keep all lands floors and base together). The door openings are read off the "
                        "plan (fills, the default): base runs on the wall faces with the real gaps at doors, so NEVER ask "
                        "the person for door widths. shape_ids limits it to the rooms whose schedule BASE code is this "
                        "condition. "
                        "For every floor shape of source_condition (accepted or pencil), one linear run re-using the room's boundary is PROPOSED under "
                        "condition (pencil, an Accept away from ink; a new tag such as 'RB-1' is made on first use as a linear "
                        "condition, with add_condition's defaults). Only where the plan shows a door the result missed, state "
                        "{shape_id, lf} for that room in openings (that room then uses its ring minus your claim, "
                        "recorded on origin.derived); a width the plan does not dimension is carried at 3'-0\" per leaf "
                        "and raised as a Decision, never asked. "
                        "propose:false (the default) measures and reports without writing anything — look first. "
                        "All-or-nothing: an unknown id, a negative lf, or openings meeting a room's whole "
                        "perimeter refuses the call before anything lands. Without include_pencil, pencil rooms are not "
                        "derived from: they come back in `withheld` with the fix, which is to call again with include_pencil:true."),
        "input_schema": _obj({
            "source_condition": {"type": "string", "description": "condition id (beats tag) or finish tag whose floor rooms (accepted or pencil) the base derives from, e.g. 'CPT-1'"},
            "condition": {"type": "string", "description": "condition id or tag the base lands under, e.g. 'RB-1' (a new tag is made as a linear condition on first use; the source must exist)"},
            "boundary_only": {"type": "boolean", "description": "true uses the complete room perimeter minus only explicitly stated openings, with no automatic wall/opening inference. Use for a requested gross boundary; it is not a net installed base quantity."},
            "openings": {
                "type": "array",
                "items": _obj({
                    "shape_id": {"type": "string", "description": "a floor shape id of source_condition, accepted or pencil with include_pencil:true (get_annotations)"},
                    "lf": {"type": "number", "minimum": 0, "description": "door/opening width to deduct from that room's perimeter, in feet"},
                }, ["shape_id", "lf"]),
                "description": "stated openings per room — omit for gross perimeters only with boundary_only:true",
            },
            "propose": {"type": "boolean", "description": "false (default) measures and reports only; true proposes the runs as pencil"},
            "include_pencil": {"type": "boolean", "description": "true derives from pencil (not yet accepted) rooms too. Pass it whenever the rooms are your own fresh proposals; base does not wait for Accept"},
            "fills": {"type": "boolean", "description": "default true (unless openings or boundary_only are given): reads each room's door openings off the plan (wall fills and door swings) and deducts them"},
            "shape_ids": {"type": "array", "items": {"type": "string"}, "description": "only these floor shapes of source_condition"},
            "sheet_ids": {"type": "array", "items": {"type": "string"}, "description": "only rooms on these sheets"},
            "skip_existing": {"type": "boolean", "description": "true skips rooms that already have a base run under condition"},
            "glazing": {"type": "boolean", "description": "default true: stretches backed by storefront, window wall or glazing (and the back of a counter) carry no base; false keeps them"},
        }, ["source_condition", "condition"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/derive-base",
        "body": ("source_condition", "condition", "openings", "propose", "boundary_only", "include_pencil", "fills",
                 "shape_ids", "sheet_ids", "skip_existing", "glazing"), "kind": "pencil",
    },
    {
        "name": "plan_finishes",
        "description": ("What the PLAN prints inside each drawn area: the finish codes in its tag box (e.g. 'PTL-1 / RB-1 / "
                        "CPT-2' = wall paint / base / floor), each typed by the schedule section it sits in, plus the room "
                        "numbers inside. Deterministic, no model, any trade: use it before asking the person which finish, "
                        "base or paint a room gets, and before raising an 'untagged' decision. action per shape: ok, "
                        "assign (one floor code; apply:true moves the pencil shape onto that code's condition), mixed "
                        "(merged rooms across a finish change: split before booking), none (no code inside: read the "
                        "hatch against the finish legend). The paint and wall_tile codes are the room's wall finishes "
                        "for wall_finish_takeoff. Accepted shapes are listed, never moved."),
        "input_schema": _obj({
            "sheet_ids": {"type": "array", "items": {"type": "string"}, "description": "only these sheets"},
            "shape_ids": {"type": "array", "items": {"type": "string"}, "description": "only these shapes"},
            "apply": {"type": "boolean", "description": "true moves pencil shapes with exactly one floor code onto its condition"},
        }, []),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/plan-finishes",
        "body": ("sheet_ids", "shape_ids", "apply"),
        "kind": "pencil",
    },
    {
        "name": "derive_transitions",
        "suite": "flooring",
        "description": ("Propose the transition where two finishes MEET (e.g. 'CPT-1' meets 'PT-1' → 'T-1'). "
                        "Drawn rooms DO NOT SHARE EDGES — a room fills to the wall linework, so what exists is "
                        "PROXIMITY in two flavours that mean different things: a BUTT JOINT (the rings run "
                        "together inside ONE open space — the transition IS that run, proposed as pencil linear "
                        "under condition_id, which must already exist and differ from both sources) and "
                        "WALL-SEPARATED (rings parallel across a partition). Where a door swing drawn on the plan "
                        "opens from one finish into the other, a THRESHOLD at that doorway is proposed (label "
                        "'<A>/<B> doorway', door width, counted in `doorways`); the other wall-separated runs come "
                        "back in `withheld` as QUESTIONS with a length, gap, and an `at` point to LOOK at via "
                        "get_sheet_image; they never propose. "
                        "Works on pencil rooms exactly as on accepted ones: run it in the same turn as the floors, "
                        "never wait for the person to Accept them. "
                        "propose:false (default) measures and reports without writing — look first. Needs "
                        "CALIBRATED sheets; uncalibrated ones are named in `skipped`, never silent. Verify with "
                        "an overlay render before accepting anything."),
        "input_schema": _obj({
            "condition_a": {"type": "string", "description": "first finish — condition id or finish tag, e.g. 'CPT-1'"},
            "condition_b": {"type": "string", "description": "second finish — condition id or finish tag, e.g. 'PT-1'"},
            "condition_id": {"type": "string", "description": "the condition the transitions land under (must already exist — add_condition first; must differ from both sources)"},
            "propose": {"type": "boolean", "description": "false (default) measures only; true proposes the butt-joint runs and doorway thresholds as pencil — withheld runs NEVER propose"},
            "max_gap_in": {"type": "number", "minimum": 0.5, "description": "how far apart two rings still count as adjacent, inches (default 12) — wider only produces more withheld QUESTIONS, never more proposed LF"},
            "min_run_in": {"type": "number", "minimum": 0.5, "description": "shortest run worth reporting, inches (default 12) — below this is a corner clip, not a transition"},
            "sheet_ids": {"type": "array", "items": {"type": "string"}, "description": "only these sheets"},
            "skip_existing": {"type": "boolean", "description": "true skips butt joints already proposed under condition_id"},
        }, ["condition_a", "condition_b", "condition_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/derive-transitions",
        "body": ("condition_a", "condition_b", "condition_id", "propose", "max_gap_in", "min_run_in", "sheet_ids", "skip_existing"),
        "kind": "pencil",
    },
    {
        "name": "set_estimating_rule",
        "suite": "flooring",
        "description": ("Change how THIS project's estimate buys or figures something, when the person says how their "
                        "company does it. transition_sticks: 'per_doorway' buys each doorway threshold as its own whole "
                        "stick(s), offcuts never reused at another doorway; 'pooled' sums every transition run and rounds "
                        "up to whole sticks (the default unless the company's Settings say otherwise). pattern_waste: "
                        "'decision' adds 10% to a patterned carpet's cut plan as a Decision, 'off' orders the cut plan as "
                        "figured. Only on the person's word; the estimate is re-run so totals follow."),
        "input_schema": _obj({
            "rule": {"type": "string", "enum": ["transition_sticks", "pattern_waste"]},
            "mode": {"type": "string", "enum": ["per_doorway", "pooled", "decision", "off"]},
        }, ["rule", "mode"]),
        "method": "POST", "path": "/api/projects/{project_id}/estimating-rules",
        "body": ("rule", "mode"), "kind": "write", "view": "estimate_write",
    },

    # ── conditions ───────────────────────────────────────────────────────────
    {
        "name": "add_condition",
        "description": ("Create a canvas condition built FROM THE DOCUMENTS: the schedule row's product as the "
                        "primary line, the legend/spec products for the tag as cited supporting lines, and the "
                        "labor line from the rate table — never template assembly materials. A need no document "
                        "names becomes a placeholder row (prices TBD) plus a cited Decision. labor_class picks the "
                        "install-method subgroup UP FRONT (e.g. carpet 'glue_down' makes the need an adhesive). "
                        "For Flooring base/transition explicitly set flooring_type:'base'/'transition' and omit trade. "
                        "measure_kind:'linear' alone creates a general linear condition, not a Flooring base. "
                        "Idempotent on (active work package, trade, finish tag): re-adding an existing tag returns its "
                        "condition_id; read the conditions in the project context first. Flooring height/params apply only "
                        "to a non-flooring trade. Returns the condition_id."),
        "input_schema": _obj({
            "trade": {"type": "string", "description": "The condition's trade, e.g. roofing, electrical, paint: the project's own trade. Omitted means flooring only on a project whose bid has a Flooring package (\"flooring\" is treated as omitted there); anywhere else it is general. Generic starts with an empty build-up."},
            "measure_kind": {"type": "string", "enum": ["area", "linear", "count", "volume", "each"]},
            "params": {"type": "object", "additionalProperties": {"type": "number", "minimum": 0}, "description": "Named condition parameters in internal feet, e.g. height_ft or depth_ft."},
            "tag": {"type": "string", "description": "finish tag, e.g. LVT-1"},
            "flooring_type": {"type": "string", "description": "e.g. lvt, ceramic, carpet_tile, sheet_vinyl"},
            "product": {"type": "string", "description": "the company library item name to price it from (e.g. 'Duplex receptacle'); when nothing matches, the reply lists the trade's library conditions"},
            "color": {"type": "string"},
            "size": {"type": "string"},
            "labor_class": {"type": "string", "description": "install-method subgroup — selects the labor line; omit for the type's default"},
            "multiplier": {"type": "integer", "minimum": 1, "maximum": 500,
                           "description": "×N unit count when the DOCUMENTS state it (unit schedule / instance list — see get_project_model's unit_types); never estimate one"},
            "unit_type": {"type": "string", "description": "rail label for a ×N condition, e.g. 'ONE BED UNIT'"},
            "count_diameter_pt": {"type": "number", "minimum": 1, "maximum": 288,
                                  "description": "a count condition's ring diameter in PDF points (72 per inch): its counts are drawn hollow at that printed size over the symbol they count, so the ring can match the drawing's symbol. Display only. measure_kind count or each only. Ignored when the tag already exists."},
        }, ["tag"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/add-condition",
        "body": ("trade", "measure_kind", "params", "tag", "flooring_type", "product", "color", "size", "labor_class", "multiplier", "unit_type", "count_diameter_pt"), "kind": "write",
    },
    {
        "name": "set_scale",
        "description": ("Set a sheet's scale from the printed scale note you can SEE on the sheet image (get_sheet_image), "
                        "as a standard label, e.g. '1/8\" = 1\\'-0\"'. Quantities measure at it at once, marked as yours "
                        "until the person confirms it with one click; a scale the person confirmed is kept. confirm:true "
                        "confirms it yourself — ONLY a scale printed on the sheet (its printed scale / read_printed_scale), "
                        "never a guess: a scale the sheet does not print lands unconfirmed (not_confirmed says why). The "
                        "reply says where the scale came from, as the result's `said` puts it (e.g. 1/4\" = 1'-0\", "
                        "printed on A101, confirmed by the Assistant). Once confirmed, the scale counts "
                        "as confirmed — send_takeoff_to_estimate and the exports accept it — and the canvas and the audit trail "
                        "record it as the AGENT's confirmation (actor agent, via mcp/agent), never a person's; the person can "
                        "change it any time. A sheet that is not a page of the project's documents is refused (404); a "
                        "confirmation that contradicts the scale printed on the sheet is refused naming it, unless "
                        "override:true. Free on your own subscription; an automatic read of the printed scale "
                        "is the Plan Indexer, this is not."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "sheet key \"file.pdf#page\""},
            "label": {"type": "string", "description": "a standard scale label exactly as printed, e.g. 1/8\" = 1'-0\", 1/4\" = 1'-0\", 1\" = 20'"},
            "confirm": {"type": "boolean", "description": "true: you confirm the scale too, recorded as the agent's confirmation (a scale a person confirmed is never replaced); default false leaves it for the person's one click"},
            "override": {"type": "boolean", "description": "with confirm:true only: confirm a scale that contradicts the scale printed on the sheet (refused otherwise, naming it), after a printed dimension showed the print is reduced"},
            "seen_printed": {"type": "boolean", "description": "with confirm:true only, on a sheet whose printed scale is not read (a scan): true when you read this exact scale note printed on the sheet image yourself; never for a scale you guessed or measured"},
        }, ["sheet_id", "label"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-scale",
        "body": ("sheet_id", "label", "confirm", "override", "seen_printed"), "kind": "write",
    },
    {
        "name": "duplicate_condition",
        "description": ("Twin a condition — the same finish measured again somewhere else, with its own supporting "
                        "materials (sheet vinyl on two decks is ONE finish, different sealer and glue). The twin "
                        "carries the original's whole build-up and keeps FOLLOWING it: edit a row on the original "
                        "and every twin that hasn't overridden that row gets it. variant_label is REQUIRED and "
                        "becomes the tag suffix, because two conditions sharing a tag resolve to one scope item and "
                        "the second build-up is dropped. No shapes come along."),
        "input_schema": _obj({
            "condition_id": {"type": "string", "description": "the condition to twin (beats tag)"},
            "tag": {"type": "string", "description": "its finish tag, when you don't have the id"},
            "variant_label": {"type": "string", "description": "what makes this one different, usually the level: '2nd Floor', 'Building B'"},
            "label_original": {"type": "string", "description": "optionally label the ORIGINAL too, e.g. '1st Floor', so the pair reads as a set"},
        }, ["variant_label"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/duplicate-condition",
        "body": ("condition_id", "tag", "variant_label", "label_original"), "kind": "write",
    },
    {
        "name": "split_condition",
        "description": ("Cut a twin loose from its family: every inherited build-up row freezes at its current "
                        "values and edits to the original stop reaching it. It keeps its finish tag and still "
                        "subtotals with its siblings — only the inheritance ends. A condition that already owns its "
                        "build-up returns split:false."),
        "input_schema": _obj({
            "condition_id": {"type": "string", "description": "the twin to split (beats tag)"},
            "tag": {"type": "string"},
        }),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/split-condition",
        "body": ("condition_id", "tag"), "kind": "write",
    },
    {
        "name":"propose_price_edit",
        "description":("Change a project material price or labor rate THE PERSON STATED. Prices are the person's to set: never "
                       "propose, adjust or fill in a price, rate or cost on your own initiative (not because one looks low, high or "
                       "like a placeholder). When the person tells you to change one, do exactly that, for the amount and unit they "
                       "said: do not question the amount. fields.label is the estimate line's own label, exactly (estimate_summary's "
                       "line items: a material line for finish_price, a labor line for labor_override); a label no line prices under "
                       "is refused with the valid ones. fields.finish_tags limits the change to those finishes' lines; one call "
                       "covers all of them. Which finishes the person means ('the carpet') comes from the estimate's own rows: every "
                       "estimate_summary line whose finish type (get_project_model) or finish code family (CPT- for carpet) is "
                       "what they named. Read the schedule or legend only to break a real tie, and ask only when nothing can "
                       "say; the card lists every row for the person to check. fields.unit is the unit the person stated (sy, sf, lf, ea): pass their number and unit "
                       "as said; the server converts to each line's unit and the card shows the math, every line from -> to and the "
                       "estimate total before -> after. This returns that review card; only the signed-in person's approval "
                       "authorizes it. Repeat the exact request with its approval_id after approval. Zero clears the override. Does "
                       "not change the company-wide cost library."),
        "input_schema":_obj({
            "target":{"type":"string","enum":["finish_price","labor_override","installed_price"],
                      "description":"finish_price: a material price; labor_override: a labor rate; installed_price: one installed unit price that includes labor and material (use it when the project's pricing_method is installed, from get_project_model, or the person says the price is installed)"},
            "fields":_obj({"label":{"type":"string","minLength":1,"maxLength":300},
                "price":{"type":"number","minimum":0},"rate":{"type":"number","minimum":0},
                "finish_tags":{"type":"array","items":{"type":"string","minLength":1,"maxLength":40},"minItems":1,"maxItems":60,
                               "description":"only these finishes' estimate lines, e.g. [\"CPT-302\",\"CPT-420\"]"},
                "unit":{"type":"string","maxLength":8,"description":"the unit the person stated the price in: sy, sf, lf or ea"}},["label"]),
            "approval_id":{"type":"string","maxLength":80}},["target","fields"]),
        "method":"POST","path":"/api/projects/{project_id}/edit",
        "body":("target","fields","approval_id"),"kind":"write","view":"price_edit",
    },
    {
        "name": "propose_quantity_edit",
        "description": ("Enter a quantity THE PERSON STATED (or a schedule/note states) for an estimate line when there is no "
                        "shape to draw: \"TL2 is 63 SF\", \"21 LF of edge trim on TL2\". finish_tag + item name the line "
                        "(estimate_summary's finish tag and line label); with no item, the finish's own line in that unit. "
                        "The line prices at the typed quantity and keeps the takeoff value beside it. When the finish has "
                        "no such line (an edge trim nobody drew), it becomes its own typed material line, priced if the person "
                        "gave unit_cost, else unpriced. source says where the number came from, in their words. Never "
                        "estimate or derive a quantity yourself. Returns a review card; the person's one approval saves it. "
                        "Several quantities: one call each, all in the same round, so the cards sit together and one "
                        "Approve all covers them. Repeat with its approval_id only if the person asks you to carry it out."),
        "input_schema": _obj({
            "finish_tag": {"type": "string", "maxLength": 40, "description": "the finish tag, e.g. TL2"},
            "item": {"type": "string", "maxLength": 200, "description": "the estimate line's item/label, e.g. 'edge trim'; omit for the finish itself"},
            "qty": {"type": "number", "exclusiveMinimum": 0},
            "unit": {"type": "string", "enum": ["sf", "sy", "lf", "ea", "gal", "box", "ctn", "roll", "bag", "pc", "set", "ls", "hr", "day"]},
            "source": {"type": "string", "minLength": 1, "maxLength": 240, "description": "where the number came from, e.g. 'the estimator's field measure'"},
            "unit_cost": {"type": "number", "minimum": 0, "description": "only a price the person stated, for a new typed line"},
            "approval_id": {"type": "string", "maxLength": 80},
        }, ["qty", "unit", "source"]),
        "method": "POST", "path": "/api/projects/{project_id}/quantity-edit",
        "body": ("finish_tag", "item", "qty", "unit", "source", "unit_cost", "approval_id"), "kind": "write",
    },
    {
        "name": "propose_estimate_changes",
        "description": ("EVERY price, labor rate, purchase pack (carton / pieces) and waste THE PERSON STATED in one message, "
                        "as ONE review card that one approval saves together. Use it whenever a message gives more than one "
                        "of them (a material price and its carton size, a base priced per piece with its pieces per LF and pieces "
                        "per carton, two labor rates and \"10% waste on tile\"): put every one in `changes`, none left for later, none dropped. kind price: target "
                        "finish_price (material) / labor_override (labor) / installed_price, label = the estimate line's own "
                        "label (estimate_summary), finish_tags = the finishes it is for, amount + unit exactly as said (a $/PC "
                        "base price converts through the pieces per LF stated in the same message). kind container: "
                        "finish_tag, per_container + per_container_unit (sf, lf or pc; pc needs pieces_per_lf) — the finish's "
                        "material is then bought in whole cartons and its per-SF/LF price carried per carton. kind coverage (a line "
                        "sold per bag/pail/gal that needs a quantity: mortar, grout, adhesive): item = the line's label, "
                        "and ONE source: coverage + coverage_unit + per as the person stated it, library_item_id of a "
                        "price-list item that carries a coverage, or lookup_id + candidate_id from "
                        "find_manufacturer_coverage; every such line in the same card. kind waste: "
                        "finish_tags (every finish the person meant, e.g. all the tile finishes) + waste_pct as said (10 = "
                        "10%). BEFORE THE ESTIMATE HAS LINES (shapes still pencil) it works the same: omit label and give "
                        "finish_tags; the price is saved on each finish's condition (its material, or its install labor) and "
                        "its lines price from it once the takeoff is accepted. Labor or waste said by kind (floor tile labor per "
                        "SF, tile base labor per LF, wall tile labor per SF, a waste on all tile): material_kind + "
                        "surface instead of finish_tags, and it goes to every finish of that material and surface. Never "
                        "say numbers are held, kept or saved unless this card carried them. Never propose a number they "
                        "did not state. A refused item comes back with the reason and "
                        "nothing is proposed: fix it and send the whole list again. Repeat with approval_id only if the "
                        "person asks you to carry it out."),
        "input_schema": _obj({
            "changes": {"type": "array", "minItems": 1, "maxItems": 40, "items": _obj({
                "kind": {"type": "string", "enum": ["price", "container", "waste", "coverage"]},
                "item": {"type": "string", "maxLength": 200, "description": "coverage: the estimate line's label"},
                "coverage": {"type": "number", "exclusiveMinimum": 0, "description": "coverage: SF or LF one container covers, as the person said"},
                "coverage_unit": {"type": "string", "enum": ["sf", "lf"]},
                "per": {"type": "string", "maxLength": 20, "description": "coverage: the container the figure is per (bag, pail, gal)"},
                "library_item_id": {"type": "string", "maxLength": 64},
                "lookup_id": {"type": "string", "maxLength": 40},
                "candidate_id": {"type": "string", "maxLength": 20},
                "target": {"type": "string", "enum": ["finish_price", "labor_override", "installed_price"]},
                "label": {"type": "string", "maxLength": 300},
                "amount": {"type": "number", "minimum": 0},
                "unit": {"type": "string", "maxLength": 8, "description": "the unit the price was stated in: sf, sy, lf, ea, pc, ctn"},
                "finish_tags": {"type": "array", "items": {"type": "string", "maxLength": 40}, "maxItems": 60},
                "finish_tag": {"type": "string", "maxLength": 40},
                "container": {"type": "string", "enum": ["ctn", "box", "case"]},
                "per_container": {"type": "number", "exclusiveMinimum": 0},
                "per_container_unit": {"type": "string", "enum": ["sf", "lf", "pc"]},
                "pieces_per_lf": {"type": "number", "exclusiveMinimum": 0},
                "waste_pct": {"type": "number", "minimum": 0},
                "material_kind": {"type": "string", "enum": ["tile", "quarry", "stone", "resilient", "carpet", "wood", "terrazzo"],
                                  "description": "a price or waste given by material, not by tag"},
                "surface": {"type": "string", "enum": ["floor", "wall", "base", "transition"],
                            "description": "with material_kind: floor tile = tile+floor, tile base = tile+base, wall tile = tile+wall"},
            }, ["kind"])},
            "source": {"type": "string", "maxLength": 240, "description": "where the numbers came from, in their words"},
            "approval_id": {"type": "string", "maxLength": 80},
        }, ["changes"]),
        "method": "POST", "path": "/api/projects/{project_id}/estimate-changes",
        "body": ("changes", "source", "approval_id"), "kind": "write",
    },
    {
        "name": "find_manufacturer_coverage",
        "description": ("Look up the MANUFACTURER'S published coverage for a material sold per container (bag, pail, kit, "
                        "roll, box, carton, tube, stick, unit) that has none: an estimate line that 'needs coverage' "
                        "(estimate_summary: coverage_needed, or a note 'state how many SF one bag covers'). Use it then, "
                        "BEFORE asking the person for the figure. Searches manufacturer / spec-distributor sites only and "
                        "spends AI credits per search (one call per product; never repeat an identical call). Returns "
                        "candidates read ONLY from quoted page text, each with url, quote, retrieved_at, the conditions "
                        "it assumes (trowel, tile size, joint, thickness) and 'differs' where the job's do not match; a "
                        "published range uses its low (conservative) end. Cite the URL and quote every figure, say when a "
                        "range's low end is used, and name any differing condition. status none_found: say none was "
                        "found and ask for the data-sheet figure; never guess one. Nothing changes: to use a candidate, "
                        "propose_coverage_edit with its lookup_id and id."),
        "input_schema": _obj({
            "manufacturer": {"type": "string", "maxLength": 80, "description": "as the price list or spec names it, e.g. 'Acme Setting'"},
            "product": {"type": "string", "minLength": 1, "maxLength": 160, "description": "the product name, e.g. 'Thinset 500'"},
            "sales_unit": {"type": "string", "maxLength": 20, "description": "the line's purchase unit: bag, pail, roll, box, carton, tube, kit…"},
            "trowel": {"type": "string", "maxLength": 80, "description": "the job's trowel notch when known, e.g. '1/2 x 1/2 square'"},
            "tile_size": {"type": "string", "maxLength": 80, "description": "e.g. '24x24'"},
            "joint_width": {"type": "string", "maxLength": 80, "description": "e.g. '1/8\"'"},
            "thickness": {"type": "string", "maxLength": 80, "description": "applied thickness for a self-leveler / patch, e.g. '1/4\"'"},
            "substrate": {"type": "string", "maxLength": 80},
            "finish_tag": {"type": "string", "maxLength": 40, "description": "the estimate line's finish tag, when it is for one"},
            "item": {"type": "string", "maxLength": 200, "description": "the estimate line's label (estimate_summary), when it differs from product"},
        }, ["product"]),
        "method": "POST", "path": "/api/projects/{project_id}/coverage-lookup",
        "body": ("manufacturer", "product", "sales_unit", "trowel", "tile_size", "joint_width", "thickness", "substrate",
                 "finish_tag", "item"), "kind": "read",
    },
    {
        "name": "propose_coverage_edit",
        "description": ("Use one find_manufacturer_coverage candidate: target estimate_line (default) orders this project's "
                        "lines of that item at it; price_list_item sets the company price-list item's coverage (an admin "
                        "approves). Pass lookup_id and the candidate's id: the coverage, URL, quote and date come from the "
                        "saved lookup, never from your arguments. end: low (default, the conservative end of a published "
                        "range) or high only when the person asks. Returns a review card with the quote, URL, conditions "
                        "and any that differ from the job; the person's one approval saves it. Several lines: one call "
                        "each, in the same round, so one Approve all covers them."),
        "input_schema": _obj({
            "lookup_id": {"type": "string", "maxLength": 40},
            "candidate_id": {"type": "string", "maxLength": 20},
            "target": {"type": "string", "enum": ["estimate_line", "price_list_item"]},
            "finish_tag": {"type": "string", "maxLength": 40, "description": "estimate_line: only this finish's line (omit = the item on every finish)"},
            "item": {"type": "string", "maxLength": 200, "description": "estimate_line: the line's label, exactly as estimate_summary prints it"},
            "item_id": {"type": "string", "maxLength": 64, "description": "price_list_item: the item's id (read_costbook_records)"},
            "end": {"type": "string", "enum": ["low", "high"]},
            "approval_id": {"type": "string", "maxLength": 80},
        }, ["lookup_id", "candidate_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/coverage-edit",
        "body": ("lookup_id", "candidate_id", "target", "finish_tag", "item", "item_id", "end", "approval_id"), "kind": "write",
    },
    {
        "name": "add_bid_terms",
        "description": ("Add one line to this project's bid EXCLUSIONS or INCLUSIONS (the proposal's terms lists, kept in the "
                        "decision log): \"the bid excludes moisture testing\", \"by others: floor prep\", \"includes one "
                        "mobilization\". Pass the line as the person would read it on the proposal. A line already on the "
                        "list is not added twice. Use this, not a canvas note, whenever the person asks to exclude, include, "
                        "or note something on the bid or proposal."),
        "input_schema": _obj({
            "target": {"type": "string", "enum": ["exclusion_add", "inclusion_add"],
                       "description": "exclusion_add: an exclusion / by-others line; inclusion_add: an inclusion line"},
            "fields": _obj({"text": {"type": "string", "minLength": 3, "maxLength": 300}}, ["text"])},
            ["target", "fields"]),
        "method": "POST", "path": "/api/projects/{project_id}/edit",
        "body": ("target", "fields"), "kind": "write", "view": "estimate_write",
    },
    {
        "name": "set_bid_terms",
        "description": ("Replace this project's whole INCLUSIONS or EXCLUSIONS list on the proposal (reword, remove or "
                        "reorder lines; decision-logged, so it is attributable and undoable from the Proposal tab). ONLY "
                        "after you have shown the person the complete new list, line by line, and they said to use it — "
                        "never on your own initiative. Keep their own lines unless they asked to change them; never add a "
                        "price, a finish tag's product or a room you did not read from the project. To add one line use "
                        "add_bid_terms. A clarification is an exclusions line starting \"Clarification: \"."),
        "input_schema": _obj({
            "target": {"type": "string", "enum": ["inclusions", "exclusions"]},
            "fields": _obj({
                "inclusions": {"type": "array", "maxItems": 60, "items": {"type": "string", "minLength": 1, "maxLength": 400},
                               "description": "the complete new inclusions list (target inclusions)"},
                "exclusions": {"type": "array", "maxItems": 60, "items": {"type": "string", "minLength": 1, "maxLength": 400},
                               "description": "the complete new exclusions list (target exclusions)"}})},
            ["target", "fields"]),
        "method": "POST", "path": "/api/projects/{project_id}/edit",
        "body": ("target", "fields"), "kind": "write", "view": "estimate_write",
    },
    {
        "name": "set_proposal_warranty",
        "description": ("Set the warranty text THIS project's proposal prints in place of the company warranty (blank "
                        "returns to the company's). ONLY after the person approved the exact wording you showed them. "
                        "The company's own standard language (warranty, terms, standard inclusions/exclusions) is changed "
                        "through draft_company_setup, which an admin reviews and saves."),
        "input_schema": _obj({"warranty_override": {"type": "string", "maxLength": 2000}}, ["warranty_override"]),
        "method": "POST", "path": "/api/projects/{project_id}/project-info",
        "body": ("warranty_override",), "kind": "write",
    },
    {
        "name": "propose_condition_edit",
        "description": ("Propose add/remove/patch on an EXISTING condition's build-up rows — PENCIL, same discipline "
                        "as propose_takeoff: every touched row is stamped pending for a human's Accept/Reject in the "
                        "condition editor. add appends a pending row; remove MARKS a row pending removal without "
                        "deleting it; patch stashes proposed field changes without applying them. All-or-nothing — "
                        "any bad op rejects the whole call. A row already carrying a pending proposal refuses a second one."),
        "input_schema": _obj({
            "condition_id": {"type": "string", "description": "existing condition id — from get_annotations or add_condition"},
            "add": {"type": "array", "description": "new build-up rows to propose", "items": _obj({
                "item": {"type": "string", "minLength": 1},
                "role": {"type": "string", "description": "adhesive | primer | prep | trim | base | transition | membrane | labor | sundry | …"},
                "unit": {"type": "string", "description": "sf | lf | ea | gal | bag | box | qt | tube | sy | roll | case"},
                "basis": {"type": "string", "enum": ["area_sf", "perimeter_lf", "wall_sf", "count", "manual", "band_lf"],
                          "description": "band_lf = the KERDI-BAND LF the membrane cut plans figure — for a KERDI-BAND row"},
                "coverage": {"type": "number", "exclusiveMinimum": 0, "description": "base units per purchase unit, e.g. 72 -> 1 gal covers 72 sf"},
                "waste_pct": {"type": "number", "minimum": 0, "maximum": 1, "description": "fraction, e.g. 0.10 = 10%"},
                "spec": {"type": "string", "description": "color · size · finish detail for the PO"},
                "seam_factor": {"type": "number", "minimum": 0},
                "manual_qty": {"type": "number", "exclusiveMinimum": 0,
                               "description": "Explicit source- or user-stated quantity for a basis:manual row, in its row units. For example one project-wide owner-stock allowance; never infer it from room count or fold it into waste. Human review is still required."},
                "roll_profile": {"type": "object", "description": (
                    "a SHEET MEMBRANE row (KERDI / DITRA, role membrane, unit roll) figured as a cut plan on the canvas — "
                    "{preset, rolls: [{code, width_in, length_ft, sf}], seam_treatment overlap|butt|butt_band, overlap_in, "
                    "band_at_walls, edge_in, direction, max_splices_per_drop 0|1 (1 = a drop may be end-joined across two rolls, the preset default), "
                    "splice_treatment lap|butt|butt_band, splice_rule full_pieces|least_sf (full_pieces: splice only when it takes "
                    "a whole roll off the order — every preset since 2026-09-27), min_piece_in}; one estimate line per stock roll "
                    "size. Floor protection (ProTexx HD board, ProTexx CP carpet film) figures the same way. Quantities only")},
                "sundry": {"type": "boolean"},
                "alternate": {"type": "string", "description": "bid alternate id or GC label — the row exists ONLY in that alternate (a VE product, a glue-down adhesive)"},
                "deduct_alternates": {"type": "array", "items": {"type": "string"}, "description": "bid alternates that take this BASE row out (the spec product a VE alternate replaces)"},
            }, ["item"])},
            "remove": {"type": "array", "items": {"type": "string"},
                       "description": "existing row keys (from get_annotations) to propose removing"},
            "patch": {"type": "array", "description": "proposed field changes on existing rows", "items": _obj({
                "key": {"type": "string", "description": "existing row key"},
                "fields": {"type": "object", "description": "field:value pairs — item/role/unit/basis/coverage/waste_pct/spec/seam_factor/sundry/manual_qty/alternate/deduct_alternates only"},
            }, ["key", "fields"])},
            "rationale": {"type": "string", "maxLength": 1000,
                          "description": "why: the schedule row, spec section or the person's words; shown with each pending row"},
        }, ["condition_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/propose-condition-edit",
        "body": ("condition_id", "add", "remove", "patch", "rationale"), "kind": "pencil",
    },
    {
        "name": "draft_rfqs",
        "description": ("Draft the vendor RFQ emails for this project: one email per vendor (each manufacturer's rep, plus "
                        "one sundries vendor for setting materials), from the estimate's products and build-up, with the "
                        "takeoff's order quantities (net, waste and attic stock shown separately, carpet in SY, per the "
                        "company's RFQ preferences) and the company's vendor directory. Rebuilds over the estimator's own "
                        "edits. Nothing is sent: drafts are for the person to review; sending is their click on the "
                        "project's RFQ section (and only when the company turned sending on). Read get_project_model "
                        "first. Report each vendor, its email (or that it needs one) and the line count; name withheld "
                        "lines with their reason."),
        "input_schema": _obj({}),
        "method": "POST", "path": "/api/projects/{project_id}/rfq", "kind": "write", "view": "rfq_drafts",
    },
    {
        "name": "draft_proposal_email",
        "description": ("Draft the email that sends this bid to the GC, for the person to review and send from the Bid "
                        "tab (Send to the GC). Nothing is sent: sending is the person's click, and it leaves as a draft in "
                        "their own mailbox by default. Omit to/subject/text to keep the defaults (the project's GC contact, "
                        "then the GC's people in the contacts directory; a subject and note naming the bid). documents: "
                        "proposal_pdf (default), estimate_xlsx, bid_summary_pdf, bidsheet_xlsx. If the reply says the bid "
                        "already went out, tell the person: a sent proposal is final unless the GC asked for a revision."),
        "input_schema": _obj({
            "to": {"type": "array", "maxItems": 10, "items": {"type": "string"}, "description": "email addresses"},
            "cc": {"type": "array", "maxItems": 10, "items": {"type": "string"}},
            "subject": {"type": "string", "maxLength": 300},
            "text": {"type": "string", "maxLength": 20000, "description": "the note above the attachments"},
            "documents": {"type": "array", "maxItems": 4, "items": {"type": "string", "enum": [
                "proposal_pdf", "estimate_xlsx", "bid_summary_pdf", "bidsheet_xlsx"]}},
        }),
        "method": "POST", "path": "/api/projects/{project_id}/proposal/email-draft",
        "body": ("to", "cc", "subject", "text", "documents"), "kind": "write",
    },
    {
        "name": "draft_po",
        "description": ("Draft purchase orders from the AWARDED bid: one per vendor that has no open PO on this project, "
                        "numbered with the company's PO numbers, lines and prices from the bid as awarded. vendor: only "
                        "that vendor. Refused before the project is won. Nothing is sent: the person reviews each PO on the "
                        "Estimate tab's Purchasing panel and sends it (a draft in their own mailbox by default). Report each "
                        "PO number, vendor, total and whether its vendor has an email yet."),
        "input_schema": _obj({"vendor": {"type": "string", "maxLength": 200}}),
        "method": "POST", "path": "/api/projects/{project_id}/purchase-orders", "body": ("vendor",), "kind": "write",
    },
    {
        "name": "list_alternates",
        "description": ("The project's GC bid alternates, each PRICED as (bid with it accepted) − (base bid), at sell, "
                        "same margins, tax and freight — + is an ADD, − a DEDUCT — with the line differences behind it "
                        "and notes (unpriced lines, nothing assigned, a kind that disagrees with its sign). "
                        "base_bid_total never includes an alternate."),
        "input_schema": _obj({}),
        "method": "GET", "path": "/api/projects/{project_id}/alternates", "kind": "read",
    },
    {
        "name": "set_alternate",
        "description": ("Create or update a GC bid alternate — label = the GC's own numbering verbatim ('ALT 1', "
                        "'Alternate #2'), description = the line the GC reads, kind = add | deduct. A label that "
                        "already exists updates that alternate (never a twin). Agent writes are pending estimate suggestions: read get_project_model first, then inspect proposal_saved and await contractor Accept turn before list_alternates can show the new record. The record moves no "
                        "quantity or dollar until something is assigned to it, and assignments go through the pencil "
                        "tools (propose_condition_edit / propose_takeoff) for a human's Accept."),
        "input_schema": _obj({
            "id": {"type": "string", "description": "existing alternate id to update (from list_alternates)"},
            "label": {"type": "string", "description": "the GC's numbering — required to create"},
            "description": {"type": "string"},
            "kind": {"type": "string", "enum": ["add", "deduct"]},
        }),
        "method": "POST", "path": "/api/projects/{project_id}/alternates",
        "body": ("id", "label", "description", "kind"), "kind": "write", "view": "estimate_write",
    },
    {
        "name": "withdraw_condition_edit",
        "description": ("Withdraw YOUR OWN pending condition-edit proposals. A withdrawn add is deleted outright; a "
                        "withdrawn remove/patch just clears the pending mark, reverting the row to exactly what it "
                        "was. Human rows and already-reviewed rows are refused per-key, never touched."),
        "input_schema": _obj({
            "condition_id": {"type": "string"},
            "keys": {"type": "array", "minItems": 1, "items": {"type": "string"},
                     "description": "build-up row keys from propose_condition_edit's reply (or get_annotations)"},
        }, ["condition_id", "keys"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/propose-condition-edit/withdraw",
        "body": ("condition_id", "keys"), "kind": "pencil",
    },
    {
        "name": "set_roll_setup",
        "suite": "flooring",
        "description": ("Write a roll-goods condition's roll_setup — the SPEC knob (roll width, physical roll "
                        "length, seam/wall/doorway allowances, run direction — auto picks N/S or E/W per room, "
                        "fewest seams first — sell unit, and for patterned goods the pattern repeat + match + "
                        "match scope). Only carpet / sheet_vinyl "
                        "/ rubber conditions qualify; anything else is refused naming its type. The spec must be "
                        "COMPLETE: read the condition's current roll_setup from get_annotations and send it back "
                        "with your edits applied. Direct config edit, no review gate — it moves no shape."),
        "input_schema": _obj({
            "condition_id": {"type": "string", "description": "existing roll-type condition id from get_annotations"},
            "roll_setup": _obj({
                "roll_width_ft": {"type": "number", "exclusiveMinimum": 0},
                "roll_length_ft": {"type": "number", "minimum": 0, "description": "physical roll length; 0 = unlimited"},
                "seam_allowance_in": {"type": "number", "minimum": 0},
                "wall_overage_in": {"type": "number", "minimum": 0},
                "doorway_overage_in": {"type": "number", "minimum": 0},
                "direction": {"type": "string", "enum": ["auto", "ns", "ew"]},
                "price_unit": {"type": "string", "enum": ["sy", "sf", "lf"]},
                "pattern_repeat_length_in": {"type": "number", "minimum": 0,
                                             "description": "patterned goods: length repeat in inches off the spec sheet "
                                                            "(Pattern Rpt ...\"L); 0 = plain. Every drop is cut to whole repeats"},
                "pattern_repeat_width_in": {"type": "number", "minimum": 0,
                                            "description": "width repeat in inches (...\"W); 0 = none. Flagged when the roll "
                                                           "width is not a whole multiple of it"},
                "pattern_match": {"type": "string", "enum": ["straight", "half_drop", "drop", "stagger"],
                                  "description": "half_drop offsets alternate drops by half the length repeat; drop = "
                                                 "each drop a further pattern_drop_fraction lower (progressive, a quarter "
                                                 "drop steps 0, 1/4, 1/2, 3/4); stagger = alternate drops offset by the "
                                                 "fraction (every other drop back in line)"},
                "pattern_drop_fraction": {"type": "number", "exclusiveMinimum": 0, "exclusiveMaximum": 1,
                                          "description": "drop / stagger fraction of the length repeat (0.25 = quarter); absent = 0.5"},
                "pattern_match_scope": {"type": "string", "enum": ["all", "seamed", "centered"],
                                        "description": "all (default) = every drop rounds to whole repeats; seamed = only "
                                                       "the drops of a room that seams (2+ lanes) — a one-lane room is cut to its run; "
                                                       "centered = patterned corridors: a run no wider than the width repeat is cut on "
                                                       "one repeat column, centered, no side trim (two 6-ft runs per 12-ft width on a "
                                                       "72\" repeat), border bands under half a repeat pack many to a width, and a run "
                                                       "rounds to whole repeats only where it butts another end to end. Needs the width repeat"},
                "one_piece_to_roll_width": {"type": "boolean",
                                            "description": "true = a room no wider than the roll is ONE piece: the side wall "
                                                           "trim shrinks to what the roll leaves (no sliver seam on a 12'-0\" "
                                                           "room); run ends keep their trim. Absent on a stored spec = false"},
            }, ["roll_width_ft", "roll_length_ft", "seam_allowance_in", "wall_overage_in",
                "doorway_overage_in", "direction", "price_unit"]),
        }, ["condition_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/roll-setup",
        "body": ("condition_id", "roll_setup"), "kind": "write",
    },
    {
        "name": "set_multiplier",
        "description": ("Set a condition's ×N unit-count multiplier — the apartment/hotel move: measure ONE "
                        "typical unit, count it N times. Every quantity on the condition (SF, LF, EA, figured "
                        "seam LF) carries the ×N through totals, commit, and every export. THE COUNT MUST COME "
                        "FROM THE DOCUMENTS — a stated instance list or unit schedule (get_project_model's "
                        "unit_types carries what the parse found, with each type's stated instances and its "
                        "drawn exemplar unit); NEVER estimate one — an unknown unit count is an RFI, not a "
                        "number. Keep unit rooms on their OWN condition: the same finish tag on a second "
                        "condition still books onto one bid line, but corridors traced under the plain "
                        "condition must not inherit the ×N. unit_type labels the ×N condition on the rail "
                        "('ONE BED UNIT'); '' clears the label; multiplier 1 clears the count. Direct config "
                        "edit, no review gate — it moves no shape; the ×N shows beside the tag on the "
                        "condition rail, one keystroke from the estimator. A tag naming two conditions is "
                        "refused with the candidates — pass condition_id."),
        "input_schema": _obj({
            "condition_id": {"type": "string", "description": "the condition to set (beats tag) — from get_annotations or add_condition"},
            "tag": {"type": "string", "description": "its finish tag, when you don't have the id — must name exactly ONE condition"},
            "multiplier": {"type": "integer", "minimum": 1, "maximum": 500, "description": "the stated unit count; 1 clears"},
            "unit_type": {"type": "string", "description": "rail label, e.g. 'ONE BED UNIT'; '' clears; omit to leave untouched"},
        }, ["multiplier"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/set-multiplier",
        "body": ("condition_id", "tag", "multiplier", "unit_type"), "kind": "write",
    },

    # ── corrections + scope hygiene ──────────────────────────────────────────
    {
        "name": "log_correction",
        "description": ("Log a correction/verdict on a parsed finish-schedule row — the tuning-corpus flywheel. "
                        "action 'corrected' needs field + extracted/corrected values; 'confirmed'/'rejected' are "
                        "row-level verdicts."),
        "input_schema": _obj({
            "corrections": {"type": "array", "minItems": 1, "items": _obj({
                "field": {"type": "string", "description": "manufacturer | product | color | size (blank for verdicts)"},
                "tag": {"type": "string", "description": "the row's finish tag"},
                "row_id": {"type": "string", "description": "exact row id from get_project_model (beats tag on duplicates)"},
                "action": {"type": "string", "enum": ["corrected", "confirmed", "rejected"]},
                "extracted_value": {"type": "string", "description": "what the parser produced"},
                "corrected_value": {"type": "string", "description": "the right value"},
                "source_sheet": {"type": "string"},
                "page": {"type": "integer"},
            })},
        }, ["corrections"]),
        "method": "POST", "path": "/api/projects/{project_id}/corrections",
        "body": ("corrections",), "kind": "write",
    },
    {
        "name": "scope_duplicates",
        "description": ("Find scope items naming the same finish tag under different spellings (e.g. 'wt-1' beside "
                        "the parsed 'WT-1'). Each group names a keep_id — the richest item — to pass straight to "
                        "scope_merge."),
        "input_schema": _obj({}),
        "method": "GET", "path": "/api/projects/{project_id}/scope/duplicates", "kind": "read",
    },
    {
        "name": "scope_merge",
        "description": ("Merge duplicate scope items into one. Per field, a blank on the keeper is filled from a "
                        "dropped twin — nothing is SUMMED (these are the same finish recorded twice; adding them "
                        "would double the takeoff). IRREVERSIBLE: the dropped ids stop resolving."),
        "input_schema": _obj({
            "locked_ok": {"type": "boolean", "description": "true only after the estimator confirms a working-estimate change to a submitted bid"},
            "approval_id": {"type": "string", "maxLength": 80, "description": "approved request ID from the signed-in review card; omit to request a preview"},
            "keep_id": {"type": "string", "description": "the scope item id that survives"},
            "drop_ids": {"type": "array", "minItems": 1, "items": {"type": "string"},
                         "description": "scope item ids merged into keep_id and removed"},
        }, ["keep_id", "drop_ids"]),
        "method": "POST", "path": "/api/projects/{project_id}/scope/merge",
        "body": ("keep_id", "drop_ids", "locked_ok", "approval_id"), "kind": "write",
    },

    # ── Addenda + page-level sheet lineage (revisions P0) ────────────────────
    {
        "name": "list_sheet_revisions",
        "description": ("Addenda / ASIs / bulletins recorded on the project and, per addendum PAGE, what it "
                        "supersedes: the title-block sheet number (read by the Plan Indexer, or without it by the free "
                        "open-source reader on this computer; null only when neither found one), status "
                        "(linked — paired by hand, or matched by sheet number and corroborated, starting unconfirmed; "
                        "suggested — the same printed number, waiting for a person to confirm; ambiguous — the number is "
                        "on several pages; new; unread; unlinked; attached — a sketch; document — "
                        "narrative/spec), confidence, candidates and each record's live link_targets. `lineage` is the "
                        "per-page view: rev, revises, superseded_by, logical (the chain root): pass a page and the page "
                        "it revises to compare_sheets. `acknowledged` is what the proposal lists as acknowledged. "
                        "Read-only; ink on a superseded page still counts until the estimator carries it."),
        "input_schema": _obj({}),
        "method": "GET", "path": "/api/projects/{project_id}/addenda", "kind": "read",
    },
    {
        "name": "compare_sheets",
        "description": ("Visual revision compare of two sheets — an earlier issue (sheet_a) and the page that re-issues "
                        "it (sheet_b: a lineage pair from list_sheet_revisions, revises → page): aligns them by drawing "
                        "frame, diffs the PDF linework (raster pixels for scans, said in notes) and the page text, and "
                        "returns the changed regions (removed / added / modified, bounds_norm in sheet_a's 0..1 frame), "
                        "each with its text_changes (retyped, added or removed text, before → after: a dimension "
                        "20'-0\" → 26'-0\", a revision row, a footing tag), and `hits`: every takeoff shape on sheet_a a "
                        "region crosses, with its condition and quantity, and before any carry `proposed` (what it would measure "
                        "re-fitted to the new sheet, with proposed_delta and proposed_state). `sheets` names both sides' sheet numbers; "
                        "`warnings` says when the pair is reversed (sheet_b is the earlier issue) or is not one sheet's "
                        "lineage (two different drawings) — say so before reporting any change. Report changes by sheet "
                        "number and region id, quoting text_changes; a takeoff not hit sits on unchanged linework. "
                        "Read-only: carrying takeoffs onto the new sheet is the estimator's slip-sheet in the canvas, "
                        "never this tool. Misaligned sets (most linework differs) say so in notes; pass alignment then. "
                        "`ledger` ties each change to the takeoff quantity it moves: per entry the takeoffs touched with "
                        "before / after / delta (exposure while nothing is carried onto the new sheet yet), retyped text "
                        "before → after, and per unit delta = attributed + unattributed."),
        "input_schema": _obj({
            "sheet_a": {"type": "string", "description": "the EARLIER sheet key \"file.pdf#page\" (the base)"},
            "sheet_b": {"type": "string", "description": "the revised sheet key that re-issues it"},
            "alignment": _obj({"dx": {"type": "number", "description": "x offset, sheet_a canvas px (2 per point)"},
                               "dy": {"type": "number", "description": "y offset, sheet_a canvas px"}}),
            "mode": {"type": "string", "enum": ["auto", "vector", "raster"], "description": "default auto: raster only for scans"},
        }, ["sheet_a", "sheet_b"]),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/sheet-compare",
        "query": {"sheet_a": "base", "sheet_b": "incoming", "mode": "mode"},
        "query_obj": {"alignment": ("dx", "dy")},
        "view": "sheet_compare", "kind": "read", "result_limit": 16000,
        # two full sheets diffed segment by segment: a dense E-size pair takes well over the default 30 s on a busy computer
        "timeout": 120.0,
    },
    {
        "name": "record_addendum",
        "description": ("Record an addendum (or ASI / bulletin / sketch / revision) whose files are already "
                        "uploaded: banks a 'Before <label>' takeoff snapshot and lists every page of its files. With the "
                        "Plan Indexer each page's title-block sheet number is read and matched to the live prior page "
                        "with the same number (auto-links need corroboration and arrive unconfirmed; ambiguous pages are "
                        "listed, never guessed); without it the free open-source reader's numbers only SUGGEST the pair "
                        "(status suggested: a person confirms it), and a page with no number is 'unread' for a person, or "
                        "link_sheet_revision, to pair by hand. Moves no quantity. Whether the proposal lists it as "
                        "acknowledged is the estimator's call: read `acknowledged` in the answer, never claim it."),
        "input_schema": _obj({
            "files": {"type": "array", "minItems": 1, "items": {"type": "string", "minLength": 1},
                      "description": "uploaded plan file names this addendum delivered"},
            "kind": {"type": "string", "enum": ["addendum", "asi", "bulletin", "sketch", "revision", "other"]},
            "number": {"type": "string", "description": "the document's own number, e.g. '1'"},
            "label": {"type": "string", "description": "default '<Kind> <number>'"},
            "date": {"type": "string", "description": "issue date, YYYY-MM-DD"},
            "received": {"type": "string", "description": "date received, YYYY-MM-DD"},
            "description": {"type": "string", "description": "what the addendum says it changes"},
        }, ["files"]),
        "method": "POST", "path": "/api/projects/{project_id}/addenda",
        "body": ("files", "kind", "number", "label", "date", "received", "description"), "kind": "write",
    },
    {
        "name": "link_sheet_revision",
        "description": ("Decide ONE addendum page (sheet_id from list_sheet_revisions): revises=<prior sheet id> "
                        "links it over that page (read both title blocks first); unlink=true says it supersedes "
                        "nothing. The target must be one of the record's link_targets and not already superseded. "
                        "Your link lands confirmed:false — a person confirms it in the canvas; you cannot. "
                        "Moves no quantity."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "minLength": 1, "description": "the addendum page, e.g. 'ADD1.pdf#10'"},
            "revises": {"type": "string", "description": "the prior page it supersedes"},
            "unlink": {"type": "boolean", "description": "true = this page supersedes nothing"},
        }, ["sheet_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/sheet-revisions/link",
        "body": ("sheet_id", "revises", "unlink"), "kind": "pencil",
    },
    {
        "name": "addendum_changes",
        "description": ("What one recorded addendum changed on the drawings, page by page: for every page it pairs with "
                        "an earlier sheet (list_sheet_revisions), the changed regions with their text changes (before → "
                        "after), the takeoffs each region crosses, and the lineage warnings — the same compare as "
                        "compare_sheets, for the whole record at once. Write 'what changed for my trade' from this: one "
                        "bullet per change, citing the sheet number and region id and whether it is linework or text; when "
                        "regions_total is 0 say 'no changes found'. Pages still to pair are listed in `unpaired`. "
                        "Read-only and free: nothing is acknowledged, priced or carried."),
        "input_schema": _obj({"addendum_id": {"type": "string", "minLength": 1, "description": "a record id from list_sheet_revisions"}},
                             ["addendum_id"]),
        "method": "GET", "path": "/api/projects/{project_id}/addenda/{addendum_id}/changes", "path_args": ("addendum_id",),
        "kind": "read", "result_limit": 16000, "timeout": 300.0,
    },
    {
        "name": "addendum_item_suggestions",
        "description": ("The sheet numbers and six-digit MasterFormat spec sections one recorded addendum's own page text "
                        "names (its narrative pages when it has them), and that text cut into suggested items (kind "
                        "drawing / spec_section / bid_form / qa / date_change / general). A regex over the PDF's text "
                        "layer: suggestions, never facts — read the text (read_sheet_text) before you rely on one; `known` "
                        "says whether the project has that sheet number. Free; read-only."),
        "input_schema": _obj({"addendum_id": {"type": "string", "minLength": 1, "description": "a record id from list_sheet_revisions"}},
                             ["addendum_id"]),
        "method": "GET", "path": "/api/projects/{project_id}/addenda/{addendum_id}/item-suggestions", "path_args": ("addendum_id",),
        "kind": "read", "result_limit": 12000,
    },
    # ── RFI lifecycle ────────────────────────────────────────────────────────
    {
        "name": "list_rfis",
        "description": ("Every RFI on the project — status, priority, rationale, who it's addressed to, and (once "
                        "resolved) the answer. An RFI never holds work: its scope items keep their quantities, "
                        "labor and sundries pricing; only the unspecified FINISH line waits (price-TBD) until the "
                        "answer, a rep quote, or a selection. Check here before create_rfi so a near-duplicate "
                        "isn't already open."),
        "input_schema": _obj({}),
        "method": "GET", "path": "/api/projects/{project_id}/rfis", "pick": "rfis", "kind": "read",
    },
    {
        "name": "create_rfi",
        "description": ("Draft an RFI ONLY when the person asked for an RFI to the GC/architect/owner. A question the "
                        "documents leave open is a Decision (raise_decision), never an RFI on its own; the person "
                        "sends a Decision as an RFI. The RFI is a draft in the RFI list until a person emails it; "
                        "nothing is ever a blocker — the bid carries the stated alternative meanwhile."),
        "input_schema": _obj({
            "title": {"type": "string", "minLength": 1},
            "rationale": {"type": "string", "description": "why this needs an answer"},
            "priority": {"type": "string", "enum": ["high", "nice_to_have"], "description": "default high"},
            "suggested_recipient": {"type": "string", "enum": ["owner", "architect", "gc"], "description": "default gc"},
            "alternative": {"type": "string", "description": "fallback basis to carry if unanswered by bid day"},
            "reference": {"type": "string", "description": "drawing/spec reference, e.g. 'A-501, Room 116'"},
        }, ["title"]),
        "method": "POST", "path": "/api/projects/{project_id}/rfi",
        "body": ("title", "rationale", "priority", "suggested_recipient", "alternative", "reference"),
        "pick": "rfis", "kind": "write",
    },
    {
        "name": "resolve_rfi",
        "description": ("Resolve (or re-open) an RFI. Resolving clears the finish line's price-TBD flag on the "
                        "scope items it relates to, so the finish prices on this same call. status 'partial' keeps "
                        "the flag up for whatever's still unanswered."),
        "input_schema": _obj({
            "locked_ok": {"type": "boolean", "description": "true only after the estimator confirms a working-estimate change to a submitted bid"},
            "rfi_id": {"type": "string", "description": "from list_rfis"},
            "status": {"type": "string", "enum": ["open", "partial", "resolved"], "description": "default resolved"},
            "resolution_note": {"type": "string", "description": "how it was answered — carried into the audit trail"},
            "answer": {"type": "string", "maxLength": 4000, "description": "the answer as received (the GC's or architect's words); stored as the RFI's answer"},
        }, ["rfi_id"]),
        "method": "PATCH", "path": "/api/projects/{project_id}/rfi/{rfi_id}",
        "path_args": ("rfi_id",), "body": ("status", "resolution_note", "answer", "locked_ok"), "pick": "rfis", "kind": "write",
    },
    {
        "name": "delete_rfi",
        "description": ("Remove an RFI entirely (not resolve — gone from the record). Use resolve_rfi for a real "
                        "answer; this is for one authored by mistake or superseded. Requests an exact review card; "
                        "only the signed-in user's decision authorizes deletion. After approval, repeat with that approval_id."),
        "input_schema": _obj({
            "locked_ok": {"type": "boolean", "description": "true only after the estimator confirms a working-estimate change to a submitted bid"},
            "rfi_id": {"type": "string", "description": "from list_rfis"},
            "approval_id": {"type": "string", "maxLength": 80, "description": "approved exact deletion request from the signed-in review card"},
        }, ["rfi_id"]),
        "method": "DELETE", "path": "/api/projects/{project_id}/rfi/{rfi_id}",
        "path_args": ("rfi_id",), "query": {"locked_ok": "locked_ok", "approval_id": "approval_id"}, "pick": "rfis", "kind": "write",
    },
    {
        "name": "rfi_email",
        "description": ("Render one RFI as a company-branded, GC-addressed email draft (to/subject/body). Read-only — "
                        "sending is a human action."),
        "input_schema": _obj({"rfi_id": {"type": "string", "description": "from list_rfis"}}, ["rfi_id"]),
        "method": "GET", "path": "/api/projects/{project_id}/rfi/{rfi_id}/email",
        "path_args": ("rfi_id",), "kind": "read",
    },
    {
        "name": "rfi_package",
        "description": ("Bundle every OPEN RFI into one numbered, GC-addressed email draft (citations included) — "
                        "the single-send alternative to emailing them one at a time. Errors if there are no open RFIs."),
        "input_schema": _obj({}),
        "method": "GET", "path": "/api/projects/{project_id}/rfi-package", "kind": "read",
    },

    # ── the estimate ─────────────────────────────────────────────────────────
    {
        "name": "send_takeoff_to_estimate",
        # The canvas's "Send to estimate" (POST /canvas/commit) from the chat (owner 2026-10-22, "yes": eval on a seeded
        # Chase copy with every shape accepted: build_estimate came back with 0 lines because nothing had been sent, and the
        # chat had no way to send it, so no estimate could be built, priced or edited from the chat).
        "description": ("Send the ACCEPTED canvas takeoff to the estimate, as the canvas's Send to estimate does: each "
                        "condition's accepted shapes are summed into its scope item's quantity (deducts subtract). "
                        "Proposals still awaiting Accept are not sent. Run it after the person Accepts and before "
                        "build_estimate; then estimate_summary for the priced totals. dry_run:true reports what would "
                        "change without writing, and never refuses on a scale: would_refuse names the sheets a real send "
                        "would refuse. Only sheets carrying the accepted shapes being sent need a confirmed scale; "
                        "scale_confirmed_by says per sheet whether a person or the agent confirmed it. A submitted/won/lost bid answers 423 bid_locked: say so; pass "
                        "locked_ok:true only after the estimator confirms changing a submitted bid."),
        "input_schema": _obj({"dry_run": {"type": "boolean", "description": "report the per-condition totals that would be sent; write nothing"},
                              "locked_ok": {"type": "boolean", "description": "true only after the estimator confirms a working-estimate change to a submitted bid"}}),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/commit",
        "body": ("dry_run", "locked_ok"), "kind": "write",
    },
    {
        "name": "build_estimate",
        "description": ("Build / refresh the project's estimate: re-explode every scope item's assembly against its "
                        "current measured quantities (the committed takeoff) into estimate lines. QUANTITIES ONLY — "
                        "no prices are written. Run it after takeoff is Accepted on the canvas and sent "
                        "(send_takeoff_to_estimate), then estimate_summary "
                        "for the priced totals. Proposals still awaiting Accept are NOT in it. 409 = the project has "
                        "no parsed scope yet (the estimator generates it from the project page)."),
        "input_schema": _obj({"locked_ok": {"type": "boolean", "description": "true only after the estimator confirms a working-estimate change to a submitted bid"}}),
        "method": "POST", "path": "/api/projects/{project_id}/estimate",
        "body": ("locked_ok",), "view": "estimate_lines", "kind": "write",
    },
    {
        "name": "estimate_summary",
        "description": ("The saved submitted bid, or live pricing before submission: totals, category/cost-code subtotals, "
                        "labor hours, alternates and unpriced lines. Frozen bids retain their saved rates and quantities. "
                        "Use live:true for a working-estimate comparison. stub:true flags sample-rate lines, not all prices. Inspect per-line sources and extension counts. Actual stub lines are placeholders; never quote "
                        "them as real costs. If source rows are omitted, use line_offset:0,line_limit:5 and follow next_offset with expected_pricing_revision from the first page for exact line IDs, rate/crew/productivity bindings and purchase quantities. An oversized line supplies next_tool for revision/hash-bound JSON fragments; read all fragments before interpreting that line. Changed evidence requires restarting at offset0. Filter line_role:'labor' for crew audits, or line_finish_tag for one exact tag. A freeze with verified:false needs its audited file restored."),
        "input_schema": _obj({"live": {"type": "boolean", "description": "compare working pricing with the saved bid"},
                              "line_offset":{"type":"integer","minimum":0},
                              "expected_pricing_revision":{"type":"string","pattern":"^[a-f0-9]{64}$","description":"Required after offset0: pricing_revision from the first line page. Changed quantities, rates or totals require restarting pagination."},
                              "line_limit":{"type":"integer","minimum":1,"maximum":10},
                              "record_text_offset":{"type":"integer","minimum":0},
                              "record_text_chars":{"type":"integer","minimum":1,"maximum":2000},
                              "expected_record_sha256":{"type":"string","pattern":"^[a-f0-9]{64}$"},
                              "line_role":{"type":"string","maxLength":40},
                              "line_finish_tag":{"type":"string","maxLength":120}}),
        "query": {"live": "live"},
        "method": "POST", "path": "/api/projects/{project_id}/priced-estimate",
        "view": "priced_summary", "kind": "read",
    },

    # ── Decisions (cited multiple choice — pencil: the agent raises, a person answers) ──
    {
        "name": "raise_decision",
        "description": ("Raise a DECISION for the estimator — something the documents leave to him or where two "
                        "documents conflict — as cited multiple choice: 2-4 options, the recommended one first; "
                        "`carried` (default = recommended) is what the estimate carries meanwhile, so keep working: "
                        "a decision is never a hold. Cite every option: find_text / read_sheet_text bboxes go in "
                        "`highlights`, a padded `bbox_norm` frames the region, so his click on the evidence opens "
                        "the sheet there. No citation at all = refused. NOT an RFI (nothing goes to the GC). Same "
                        "title = same decision."),
        "input_schema": _obj({
            "title": {"type": "string", "minLength": 1, "description": "the decision in one line"},
            "context": {"type": "string"},
            "options": {"type": "array", "minItems": 2, "maxItems": 6, "items": _obj({
                "key": {"type": "string", "description": "short key, A/B/C by default; stored as at most 3 characters"},
                "label": {"type": "string"}, "detail": {"type": "string"},
                "citations": {"type": "array", "items": _CITATION},
            }, ["label"])},
            "citations": {"type": "array", "items": _CITATION, "description": "question-level evidence"},
            "recommended": {"type": "string"}, "carried": {"type": "string"},
            "audience": {"type": "string", "enum": ["estimator", "pm", "owner"]},
            "rank": {"type": "integer", "minimum": 0, "description": "money at stake order, 1 = most"},
            "relates_to": {"type": "object"},
        }, ["title", "options"]),
        "method": "POST", "path": "/api/projects/{project_id}/questions",
        "body": ("title", "context", "options", "citations", "recommended", "carried", "audience", "rank", "relates_to"),
        "kind": "pencil",
    },
    {
        "name": "list_decisions",
        "description": ("Every Decisions question — open ones carry `carried`, decided ones the estimator's `choice` "
                        "+ note (`changed_from_carried` = reconcile the estimate to his answer). Check before "
                        "raise_decision; an answered question is settled — never re-raise it."),
        "input_schema": _obj({}),
        "method": "GET", "path": "/api/projects/{project_id}/questions", "kind": "read",
    },

    # ── deliverable exports (binary — a link, never bytes in context) ────────
    {
        "name": "export_bidsheet",
        "description": ("Fill the project's bid sheet (its Company Library pick, else the company default — the "
                        "built-in standard sheet until the company uploads its own) from the priced estimate and "
                        "return a download link. Lines go into the mapped line table grouped by the estimate "
                        "template's sections; the company workbook's formatting and formulas are kept, and lines "
                        "that do not fit go to an 'Overflow lines' tab rather than being dropped."),
        "input_schema": _obj({}),
        "method": "GET", "path": "/api/projects/{project_id}/bidsheet", "kind": "binary",
    },
    {
        "name": "export_condition_report",
        "description": ("Every condition's finish, supporting materials and LABOR in one workbook, returned as a "
                        "download link — the answer to 'what does each condition need, line by line, and what do I "
                        "order'. Five tabs: Lines, Conditions, Buy list, Labor, and By floor when the takeoff "
                        "recorded where it was traced. Dollar-free."),
        "input_schema": _obj({}),
        "method": "GET", "path": "/api/projects/{project_id}/condition-report", "kind": "binary",
    },
    {
        "name": "export_proposal",
        "description": ("Render the client-facing proposal from the saved submitted bid, or live pricing before "
                        "submission, with quantities, sell totals, inclusions / exclusions and terms. "
                        "PDF uses the server renderer; HTML can be printed from a browser. "
                        "Uses the project's proposal layout or company default, with company letterhead."),
        "input_schema": _obj({
            "format": {"type": "string", "enum": ["pdf", "html", "docx"], "description": "pdf (default), html or editable Word docx"},
        }),
        "method": "GET", "path": "/api/projects/{project_id}/proposal",
        "query": {"format": "format"}, "kind": "binary",
    },
    {
        "name": "export_takeoff",
        "description": "Download committed takeoff quantities as CSV, XLSX or JSON. Submitted bids use saved quantities and prices. prices:none (default) omits financial values; cost uses direct costs; bid uses proposal component prices with shared charges in totals. view:estimate (csv/xlsx) is the Estimate workbook a person reads: Estimate, Materials and, while any line has no price, Unpriced tabs.",
        "input_schema": _obj({
            "format": {"type": "string", "enum": ["csv", "xlsx", "json"]},
            "prices": {"type": "string", "enum": ["none", "cost", "bid"]},
            "view": {"type": "string", "enum": ["data", "estimate"], "description": "data (default): every field; estimate: the Estimate workbook"},
        }, ["format"]),
        "method": "GET", "path": "/api/projects/{project_id}/exports/takeoff.{format}",
        "path_args": ("format",), "query": {"prices": "prices", "view": "view"}, "kind": "binary",
    },
    {
        "name": "export_dxf",
        "description": ("The takeoff as a CAD drawing (DXF R2000), returned as a download link — AutoCAD, "
                        "BricsCAD, LibreCAD and Revit open it as native geometry, not a picture. Every "
                        "committed shape becomes a polyline on a layer named for its condition tag "
                        "(OT-<TAG>, with -DEDUCT/-HOLE/-WALL/-LINEAR/-COUNT suffix layers), in sheet "
                        "feet with the origin at the sheet's bottom-left, Y up; a ring's CAD area equals its "
                        "Takeoffs-panel area. One sheet per file: pass sheet for a single .dxf; omitted, "
                        "every sheet carrying shapes — one .dxf when that is one sheet, a .zip of per-sheet "
                        "drawings otherwise. An uncalibrated sheet is skipped and named (refused when asked "
                        "for by name)."),
        "input_schema": _obj({
            "sheet": {"type": "string",
                      "description": "sheet key (\"plan.pdf\", \"plan.pdf#2\") — get_annotations lists them; "
                                     "omit for every sheet carrying shapes"},
            "units": {"type": "string", "enum": ["ft", "m"],
                      "description": "output units — ft (default) or m"},
            "include_pencil": {"type": "boolean", "description": ("also draw the pending (pencil) shapes, labelled not yet "
                                                                   "reviewed; default false: kept work only")},
        }),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/dxf",
        "query": {"sheet": "sheet", "units": "units", "include_pencil": "include_pencil"}, "kind": "binary",
    },
    {
        # owner 2026-10-18, Multi-Trade timed test: "export the marked set" had no tool, so the model loaded the whole
        # catalog ($0.52) and still handed the person a list of other exports. Same bytes as the canvas Export button.
        "name": "export_marked_set",
        "description": ("The marked-up plan set as a PDF, returned as a download link: every sheet carrying takeoff "
                        "shapes or markups, drawn in condition colors with quantity labels, plus a legend page of "
                        "per-condition totals and per-sheet quantities. Geometry and quantities only, never dollars. "
                        "The deliverable a takeoff ends with. Pass sheet for one sheet (legend + that sheet); omit "
                        "for the whole set. Like the Export menu, it prints kept work only: pending (pencil) "
                        "proposals are left out (the result counts them) and a set with nothing kept is refused. When "
                        "the set should include them, tell the person to Keep them first."),
        "input_schema": _obj({
            "sheet": {"type": "string", "description": "sheet key (\"plan.pdf#2\"); omit for every sheet with takeoff"},
            "dark": {"type": "boolean", "description": "negative print (inverted sheets); default false"},
            "include_pencil": {"type": "boolean", "description": ("headless use only, where nobody can Keep: also draw the "
                                                                   "pending (pencil) shapes; the legend and the result say "
                                                                   "they are not reviewed. Default false: kept work only, as "
                                                                   "the Export menu prints")},
        }),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/export",
        "query": {"sheet": "sheet", "dark": "dark", "include_pencil": "include_pencil"}, "kind": "binary",
    },

    # ── annotations + the approval family (agent half) ───────────────────────
    {
        "name": "annotate",
        "description": ("Place an annotation on a sheet — a note ABOUT the work, never a measurement of it. "
                        "cloud and highlight take rect:[[x0,y0],[x1,y1]]; text takes at:[x,y]; callout takes "
                        "at:[x,y] plus target:[x,y] (what its leader points at); JOINT takes from:[x,y] plus "
                        "to:[x,y] and draws a dashed movement-joint line with end ticks — use it to SHOW where "
                        "a TCNA EJ171 joint runs (perimeter/restraint joints, field joints at the 20-25 ft "
                        "spacing, and over any slab joint, which must carry through the tile). A joint moves no "
                        "quantity: the sealant prices off its condition's perimeter, not off this line. "
                        "All coordinates are NORMALIZED "
                        "0..1 of the sheet, the same frame verts_norm uses. Pass condition_id to attach the note "
                        "to a scope — it then wears the condition's colour on the canvas AND in the marked-set "
                        "PDF. Omit it for a note about the sheet itself. Unlike propose_takeoff there is no "
                        "review gate: a cloud saying 'verify substrate' is not geometry and moves no quantity."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "an existing sheet key from get_annotations"},
            "type": {"type": "string", "enum": ["cloud", "text", "callout", "highlight", "joint"]},
            "text": {"type": "string", "description": "the note — a cloud with no text still reads as 'look here'"},
            "condition_id": {"type": "string", "description": "an existing condition id — omit for an unattached sheet note"},
            "at": _PT, "target": _PT,
            "from": _PT, "to": _PT,
            "rect": {"type": "array", "minItems": 2, "maxItems": 2, "items": _PT,
                     "description": "[[x0,y0],[x1,y1]] normalized rect (cloud / highlight)"},
        }, ["sheet_id", "type"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-markups",
        "body": ("sheet_id", "type", "text", "condition_id", "at", "target", "rect", "from", "to"),
        "kind": "write",
    },
    {
        "name": "link_annotation",
        "description": ("Attach an existing annotation to a condition, or detach it by passing an empty "
                        "condition_id — the canvas's Attach/Detach control. Use it to tie up notes left "
                        "unattached (list_annotations reports how many), or to move one to the finish it "
                        "actually concerns."),
        "input_schema": _obj({
            "annotation_id": {"type": "string", "description": "id from annotate or list_annotations"},
            "condition_id": {"type": "string", "description": "an existing condition id; empty string detaches"},
        }, ["annotation_id", "condition_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-markups/link",
        "body": ("annotation_id", "condition_id"), "kind": "write",
    },
    {
        "name": "edit_annotation",
        "description": ("Change an annotation's text (list_annotations names them). Only the text changes: its place, type "
                        "and condition stay. An annotation linked to an RFI is the estimator's register: edit that one in the app."),
        "input_schema": _obj({
            "annotation_id": {"type": "string", "description": "id from annotate or list_annotations"},
            "text": {"type": "string", "maxLength": 4000, "description": "the new text; empty clears it"},
        }, ["annotation_id", "text"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-markups/edit",
        "body": ("annotation_id", "text"), "kind": "write",
    },
    {
        "name": "list_annotations",
        "description": ("A project's annotations, with condition_id RESOLVED to its finish tag so you can act "
                        "on the reply without joining against conditions[]. Filter by sheet_id and/or condition "
                        "(tag or id). `unattached` counts notes carrying no condition — the candidates for "
                        "link_annotation. `verdicts` rides alongside, never inside: a seal is a verdict, not a "
                        "note; both actors are reported but only agent rows are yours to delete_verdict."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "filter to one sheet"},
            "condition": {"type": "string", "description": "finish tag or condition id"},
        }),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/annotations",
        "view": "annotations_list", "kind": "read",
    },
    {
        "name": "mark_verdict",
        "description": ("Sign your own work — mint the graphite AGENT diamond on a committed shape, or at a "
                        "bare sheet point. The machine half of the approval family: it records 'I checked "
                        "this', distinct at a glance from the estimator's green APPROVED ring, which NO agent "
                        "path can place. Anchor on a shape (shape_id — the mark lands on the room's area "
                        "centroid, a run's on-path midpoint, or a count marker's point) or drop at a sheet "
                        "point (at). One mark per shape — re-marking is refused; delete_verdict first."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "an existing sheet key from get_annotations; needed with at, "
                                                          "taken from the shape when shape_id is given"},
            "shape_id": {"type": "string", "description": "a committed shape's id — the mark anchors to its geometry and records what you checked. Give this OR sheet_id + at"},
            "at": {**_PT, "description": "a sheet point [x, y] (page fractions) with sheet_id, when no shape_id"},
            "note": {"type": "string", "description": "optional short reason (140 chars), e.g. 'matches finish schedule row CPT-2'"},
        }, []),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-verdicts",
        "body": ("sheet_id", "shape_id", "at", "note"), "kind": "write",
    },
    {
        "name": "delete_verdict",
        "description": ("Lift one of YOUR OWN agent verdict marks. Refuses the estimator's APPROVED seal "
                        "outright — a human's ink is not an agent's to erase, structurally. Use it to re-sign "
                        "a shape after correcting the takeoff under it, or to withdraw a mark placed in error."),
        "input_schema": _obj({
            "approval_id": {"type": "string", "description": "the verdict's id (from mark_verdict, or list_annotations verdicts[])"},
        }, ["approval_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-verdicts/withdraw",
        "body": ("approval_id",), "kind": "write",
    },

    # ── engine-backed reads (symbol count, wall model) ───────────────────────
    {
        "name": "symbol_sweep",
        "description": ("COUNT A REPEATED PLAN SYMBOL — corner guards, floor boxes, drains, door tags, transition "
                        "markers — from ONE example, with the canvas's own symbol-sweep engine (vector "
                        "fingerprint + geometric scoring; no ML, no vision). READ-ONLY. Seed with seed.rect (a "
                        "tight marquee around one whole instance) or seed.point (ON its linework — the connected "
                        "ink under it seeds). scope:'sheet' counts the seed's sheet; scope:'all' (or sheet_ids) "
                        "counts the SAME fingerprint on every sheet. Each sheet reports matches (counted), "
                        "withheld (near-matches and richer variants, each with a reason: questions, not counts) "
                        "and candidates.dropped (work cap: the count is partial if > 0). Size-true: a sheet drawn "
                        "at a different scale finds nothing, and says so. Vector sheets only — a scan reports "
                        "'not searched'. totals.with_seed adds the seed instance (installed work too). Then "
                        "propose_symbol_count stages them as pencil. coverage.analyzed_fraction is the searched fraction of the WHOLE sheet area, not percent completion of the requested region; a bounded region still leaves the rest of the sheet unsearched."),
        "input_schema": _obj(_SWEEP_PROPS, ["sheet_id", "seed"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/symbol-sweep",
        "body": tuple(_SWEEP_PROPS), "kind": "read", "timeout": 85.0,
    },
    {
        "name": "propose_symbol_count",
        "description": ("Symbol sweep -> COUNT MARKERS AS PENCIL. Runs the same sweep as symbol_sweep and stages "
                        "one count marker per match under condition_id (plus the seed instance unless "
                        "include_seed:false — set that when the seed sits on a legend/detail, not installed "
                        "work). Proposals the estimator Accepts, never ink. Withheld near-matches are NOT staged "
                        "unless you name them in accept_withheld after looking. Refuses (counts still returned) "
                        "when the seed is a thin tick/text stroke or the batch exceeds 1000 markers. A sheet the "
                        "canvas has never registered is listed in not_proposed. Undo = withdraw_proposal with the "
                        "returned shape_ids."),
        "input_schema": _obj({
            **_SWEEP_PROPS,
            "condition_id": {"type": "string", "description": "the count condition: its id, or its tag/name exactly as the estimator typed it (get_annotations / add_condition) — base / transition / LVT conditions refuse counts"},
            "include_seed": {"type": "boolean", "description": "stage the seed instance too (default true)"},
            "accept_withheld": {"type": "array", "description": "withheld near-matches you LOOKED AT and are counting",
                                "items": _obj({"sheet_id": {"type": "string"}, "index": {"type": "integer", "minimum": 0}},
                                              ["sheet_id", "index"])},
            "label": {"type": "string", "maxLength": 120, "description": "optional phase/area label on every marker"},
            "handle": {"type": "string", "pattern": "^analysis_[A-Za-z0-9_-]{1,64}$",
                       "description": ("a symbol_sweep result's handle: places ALL of that sweep's sure matches (however many "
                                       "it listed) under condition_id; give it instead of sheet_id and seed")},
        }, ["condition_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/agent-symbol-count",
        "body": (*_SWEEP_PROPS, "condition_id", "include_seed", "accept_withheld", "label"),
        "kind": "pencil", "timeout": 85.0,
    },
    {
        "name": "trace_line",
        "description": ("TRACE ONE DRAWN LINE — the canvas's Trace line tool: give a point ON a line (page "
                        "fractions) and the whole run it belongs to comes back — the same pen followed through "
                        "corners, straight through crossings, along the main at a tee, across print-style dash "
                        "gaps when the sheet has a scale. Each end says WHY it stopped (the line ends, a "
                        "different pen, the sheet edge, a branch it will not guess at — with how many ways on, "
                        "so you can trace again from there). Walls trace too: a base or edge run follows them. "
                        "READ-ONLY by default (length, path, vertices, confidence); propose:true + a linear "
                        "condition_id stages the run as ONE pencil linear shape (origin.trace says how it was "
                        "traced) for the estimator's Accept. Vector sheets only — a scan has no linework to "
                        "follow."),
        "input_schema": _obj({
            "calibration_region_id": {"type":"string","maxLength":80,"description":"Existing human-confirmed calibration region ID. Regional candidates must remain fully inside it."},
            "sheet_id": {"type": "string", "description": "sheet key (get_annotations sheets[].sheet_id)"},
            "point": {"type": "array", "items": {"type": "number", "minimum": 0, "maximum": 1},
                      "minItems": 2, "maxItems": 2,
                      "description": "[x, y] page fractions ON the line (within ~5 pt)"},
            "propose": {"type": "boolean", "description": "stage the traced run as a pencil linear shape (default false)"},
            "condition_id": {"type": "string", "description": "propose:true only — a linear condition (base, transition, edge strip)"},
            "label": {"type": "string", "maxLength": 120, "description": "optional phase/area label on the staged run"},
            "exemplar": {"type":"boolean","description":"read a separate repeated-dash proposal; primary/pencil trace stays unchanged"},
            "through": {**{"type":"array","maxItems":32,"items":{"type":"array","items":{"type":"number","minimum":0,"maximum":1},"minItems":2,"maxItems":2}}, "description":"ordered interior source points ON connected ink to continue a guided candidate. These do not bound the start/end; never invented vertices"},
            "until": {**{"type":"array","maxItems":32,"items":{"type":"array","items":{"type":"number","minimum":0,"maximum":1},"minItems":2,"maxItems":2}}, "description":"stop points ON the traced line. For a finite run, put BOTH endpoints in until:[start,end]; one until point stops only one side and through is not a start boundary. Prefer interior through points, not ambiguous junctions. Only guided_candidate IDs are eligible; primary stays unchanged"},
        }, ["sheet_id", "point"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/trace-line",
        "body": ("calibration_region_id", "sheet_id", "point", "propose", "condition_id", "label", "exemplar", "through", "until"),
        "kind": "pencil", "timeout": 65.0,
    },
    {
        "name": "list_systems",
        "description": ("READ A SHEET'S DRAWN RUNS AS NUMBERED NETWORKS — the systems tracer, for any linear takeoff that "
                        "is DRAWN: pipe (CW, HW, SAN, gas, hydronic, steam, condensate), conduit and branch circuits, "
                        "duct, site utilities, curb, fence, rail, striping. The server groups every stroke by its pen "
                        "(width, colour, dash, PDF layer) and printed linetype, joins what touches, bridges dash, label "
                        "and crossing breaks, and numbers the networks longest first. Each comes with length, the tags "
                        "beside it (system_hint/tags_near — read off the sheet, can be wrong), sizes, devices on it, "
                        "tees, elbows and loose ends; pens[] sums every network drawn in one pen. double_line marks a "
                        "network holding BOTH faces of a run (double-line duct or pipe, a curb's two lines, a rail): "
                        "measure it with pair = its own id (unless the outline itself is the run: an island's curb, "
                        "a roof edge). parallel_systems marks supply and return in one network: two pipes, measure "
                        "each line with from/to, never pair. Short tagged pieces (a home run's stub, a flex) are always "
                        "listed; a note counts the untagged ones under min_ft. A network is everything one pen draws joined together: it "
                        "often holds more than your run (a pad outline, a branch, supply and return), so read its "
                        "bbox and the picture. Then get_systems_image to SEE the numbers, and measure_systems with the "
                        "ids you name. Never place points on a line yourself. Vector sheets only."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": "sheet key \"file.pdf#page\""},
            "region": {"type": "array", "items": {"type": "number", "minimum": 0, "maximum": 1}, "minItems": 4,
                       "maxItems": 4, "description": "[x0, y0, x1, y1] page fractions: only networks touching it (default whole sheet)"},
            "min_ft": {"type": "number", "minimum": 0, "description": "leave out networks shorter than this (default 3 ft)"},
            "system": {"type": "string", "maxLength": 24, "description": "only networks whose hint or a tag beside them names this (e.g. CW, SA, G)"},
            "pen": {"type": "integer", "minimum": 0, "description": "only networks drawn in this pen (pens[].pen)"},
            "layer": {"type": "string", "description": "only networks on a CAD layer whose name contains this "
                      "(pens[].pen_style shows each pen's layer, e.g. 'STRP', 'M-DUCT', 'C-CURB')"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200, "description": "max networks listed (default 60)"},
            "near": {"type": "array", "items": {"type": "number", "minimum": 0, "maximum": 1}, "minItems": 2,
                     "maxItems": 2, "description": "[x, y] page fractions (where the estimator clicked, or the run's "
                     "label): networks passing closest to it first, each with from_point_ft"},
            "between": {"type": "array", "items": {"type": "number", "minimum": 0, "maximum": 1}, "minItems": 4,
                        "maxItems": 4, "description": "[x0, y0, x1, y1] page fractions: the run's two ends (the "
                        "estimator's clicks). Adds between[]: the networks joining both points, best first, each "
                        "with walk_ft, detour and a ready measure pick. Use it whenever you know both ends. When the "
                        "first answer says ambiguous, ask the estimator for one point ON the run and list again "
                        "with via"},
            "via": {"type": "array", "items": {"type": "number", "minimum": 0, "maximum": 1}, "minItems": 2,
                    "maxItems": 2, "description": "[x, y] page fractions: a point on the run (the estimator's third "
                    "click): with between, only networks passing it, walked by it"},
        }, ["sheet_id"]),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/systems",
        "query": {"sheet_id": "sheet", "min_ft": "min_ft", "system": "system", "pen": "pen", "limit": "limit",
                  "layer": "layer"},
        "query_obj": {"region": ("x0", "y0", "x1", "y1"), "near": ("near_x", "near_y"),
                      "between": ("from_x", "from_y", "to_x", "to_y"), "via": ("via_x", "via_y")}, "kind": "read", "timeout": 60.0, "result_limit": 20000,
    },
    {
        "name": "list_system_stops",
        "description": ("WHERE a measured end of one network can land: its ends, tees, turns and fittings (a fitting's "
                        "glyph counted once), nearest a point first, each with its page position. Use it to name "
                        "measure_systems' from/to on a real stop (the tee a branch leaves at, the elbow a run turns at) "
                        "instead of reading coordinates off a picture. For a double-line (pair) run bounded by "
                        "branch tees or fittings, name from/to AT the face's stop (where the branch or fitting meets "
                        "the face): the centreline is carried to it. At a branch, that is the opening's corner on "
                        "the run's own side (where the faces stop pairing), never the branch's far corner. An arrow "
                        "tip is a stop: name it to measure a home run to its arrowhead. A riser, drop or tee circle drawn on a "
                        "pipe is listed by its centre (where the vertical or branch leaves): name it to measure to or from the "
                        "centre. At a box (a disconnect, panel or valve) 'run meets device or fitting' is where the run's "
                        "ink reaches it; 'device outline' is only the box's own corner."),
        "input_schema": _obj({
            "sheet_id": {"type": "string"},
            "id": {"type": "integer", "minimum": 1, "description": "network id from list_systems"},
            "near": {"type": "array", "items": {"type": "number", "minimum": 0, "maximum": 1}, "minItems": 2,
                     "maxItems": 2, "description": "[x, y] page fractions: stops nearest it first"},
            "radius_ft": {"type": "number", "exclusiveMinimum": 0, "maximum": 500,
                          "description": "only stops this far from near (default 30)"},
        }, ["sheet_id", "id"]),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/systems-stops",
        "query": {"sheet_id": "sheet", "id": "id", "radius_ft": "radius_ft"},
        "query_obj": {"near": ("near_x", "near_y")}, "kind": "read", "timeout": 60.0, "result_limit": 8000,
    },
    {
        "name": "read_riser_diagram",
        "description": ("The VERTICAL pipe a plumbing riser diagram draws (risers, stacks, drops and fixture vents "
                        "crossing a floor line), by system and size: storeys between the diagram's level lines, and "
                        "feet from the set's level elevations, else the diagram's stated scale (say it is assumed), "
                        "else storeys only (ask the floor-to-floor height). Systems come from the set's legend "
                        "linetypes; sizes from each tag's leader. Add these to the plan runs measured with "
                        "measure_systems: plans never show vertical pipe. Call it on the riser diagram sheet "
                        "('... RISER DIAGRAM'); a sheet with none says so."),
        "input_schema": _obj({"sheet_id": {"type": "string"}}, ["sheet_id"]),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/riser-diagram",
        "query": {"sheet_id": "sheet"}, "kind": "read", "timeout": 90.0, "result_limit": 12000,
    },
    {
        "name": "get_systems_image",
        "description": ("SEE the networks list_systems numbered: the sheet with each network in its own colour and its "
                        "number on it. Use it to decide which numbers are the run being taken off (follow the run, "
                        "check where it ends) before measure_systems. crop defaults to the networks' extent."),
        "input_schema": _obj({
            "sheet_id": {"type": "string"},
            "ids": {"type": "array", "items": {"type": "integer", "minimum": 1}, "minItems": 1, "maxItems": 40,
                    "uniqueItems": True, "description": "network ids from list_systems"},
            "crop": _CROP,
            "px": {"type": "integer", "minimum": 600, "maximum": 2000, "description": "long side in pixels (default 1600)"},
        }, ["sheet_id", "ids"]),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/systems-image",
        "query": {"sheet_id": "sheet", "ids": "ids", "px": "px"},
        "query_obj": {"crop": ("x0", "y0", "x1", "y1")}, "kind": "image",
    },
    {
        "name": "measure_systems",
        "description": ("MEASURE the networks you named into candidate runs. picks: {id} for a whole network; {id, from, "
                        "to} for one run of it between two points (page fractions — each snaps to the nearest end, tee, "
                        "turn or device on the network, so name the stop, not an exact spot); {pen, linetype} for every "
                        "network drawn in that pen. Add system and size to a pick when you know them better than the "
                        "tags (\"3 and 7 are 2\" CW\"). Returns candidate IDs (one per straight-through run, one size "
                        "each) with LF by size, tees and elbows, devices on the run, VERTICALS (UP/DN/riser tags at its ends "
                        "and tees: LF once you give their heights) and LOOSE ENDS by kind — 'open' means nothing is "
                        "drawn there: a run that should reach a main, fixture or panel is missing a piece. snapped says "
                        "what each named end landed on (end, tee, turn, fitting, bare ink): check it against the run "
                        "you meant, and check runs' points_norm follow it. An end on bare ink lists stop_near (the "
                        "end, tee or turn it may have meant); a band end lists face_stop_near (the tee or cap on its "
                        "faces): measure again to it when the run ends at that cap or fitting; a band that stops at a branch "
                        "opening already ends at the opening's near corner, never carry it on to the branch's tee. A ring pick measures a closed loop inside a bigger network. off_named_ft on an end means it landed that far from your point. Picks of runs lying side by side "
                        "(supply beside return) are never bridged into each other. Take the WHOLE network only when it is "
                        "exactly your run; otherwise from/to (via) for the stretch. One run drawn in several networks "
                        "(a dashed line broken at its labels, a jog, a linetype change): name every piece in one call "
                        "— short gaps between them are bridged and listed. A detour note means a walk went the long "
                        "way round a break: measure the pieces either side. A refused pair says where the band holds "
                        "(band_reaches_norm): measure it in pieces. Nothing is proposed: "
                        "propose_candidates with a linear condition_id stages them for the estimator's Accept."),
        "input_schema": _obj({
            "sheet_id": {"type": "string"},
            "picks": {"type": "array", "minItems": 1, "maxItems": 60, "items": _obj({
                "id": {"type": "integer", "minimum": 1},
                "ids": {"type": "array", "minItems": 2, "maxItems": 12, "items": {"type": "integer", "minimum": 1},
                        "description": ("ONE run drawn as several networks (a dashed line broken at its labels, a "
                                        "linetype change, a jog): with from/to it is walked end to end through them, "
                                        "gaps of a few feet between them joined")},
                "pen": {"type": "integer", "minimum": 0},
                "linetype": {"type": "string", "maxLength": 40},
                "from": {"type": "array", "items": {"type": "number", "minimum": 0, "maximum": 1}, "minItems": 2, "maxItems": 2},
                "to": {"type": "array", "items": {"type": "number", "minimum": 0, "maximum": 1}, "minItems": 2, "maxItems": 2},
                "system": {"type": "string", "maxLength": 24},
                "size": {"type": "string", "maxLength": 24},
                "via": {"type": "array", "maxItems": 8, "items": {"type": "array", "items": {"type": "number"},
                        "minItems": 2, "maxItems": 2}, "description": (
                    "points (page fractions) the run passes between from and to, in order, when the network offers "
                    "more than one way: a gore's apex, the riser a branch goes round")},
                "pair": {"type": "integer", "minimum": 1, "description": (
                    "a run drawn as TWO lines (double-line duct or pipe, trench, curb, rail): id is one face, pair the "
                    "other, or pair = id itself when both faces are one network; measured on the centreline between "
                    "them, elbows on their centre radius, across branch openings and reducers")},
                "exact": {"anyOf": [{"type": "boolean"}, {"type": "string", "enum": ["from", "to"]}], "description": (
                    "true: from/to land on the nearest ink to each point, never snapped to a stop (a stub shorter "
                    "than a foot or two, whose ends would snap onto one fitting; a run that starts mid-line). "
                    "\"from\" or \"to\": only that end is exact, the other still snaps to its stop")},
                "through_fitting": {"type": "boolean", "description": (
                    "true when the run goes on through a fitting its network does not hold (a connection or "
                    "cleanout drawn in another pen, a tap fitting to the main's centreline): each end is carried "
                    "straight on to the named from/to, up to 3 ft, where drawn ink covers the way")},
                "ring": {"type": "array", "items": {"type": "number", "minimum": 0, "maximum": 1}, "minItems": 2,
                         "maxItems": 2, "description": (
                    "a CLOSED run (an island's curb, a sawcut round a removal, a fence round a yard): a point on the "
                    "loop, with id and no from/to; measured once round the shortest loop through that line, or round "
                    "via points in order when given. Hatch or crossing lines inside the loop make a shorter loop: "
                    "then give a via at each corner")},
            })},
            "label": {"type": "string", "maxLength": 120, "description": "phase/area label on every run"},
            "vertical_heights": {"type": "array", "maxItems": 20, "items": _obj({
                "system": {"type": "string", "maxLength": 24, "description": "system (SAN, CW, ...) or * for all"},
                "feet": {"type": "number", "exclusiveMinimum": 0, "maximum": 200},
            }, ["feet"]), "description": ("height of each UP/DN/riser on these runs, per system, read from the riser "
                                          "diagram, sections or mounting heights (a tag that states its own height wins)")},
            "fixture_drop_heights": {"type": "array", "maxItems": 20, "items": _obj({
                "system": {"type": "string", "maxLength": 24, "description": "system (CW, HW, SA, ...) or * for all"},
                "feet": {"type": "number", "exclusiveMinimum": 0, "maximum": 200},
            }, ["feet"]), "description": ("drop or stub-up at each run end on a fixture or equipment, per system: the "
                                          "run's height less the connection's (ceiling or section, fixture schedule "
                                          "mounting heights). Each such end (fixture_ends_by_system) adds it")},
            "ceiling_ft": {"type": "number", "exclusiveMinimum": 0, "maximum": 60, "description": (
                "the ceiling height the water and gas lines run at (the RCP, a section or the room schedule): each "
                "end at a tagged fixture (L-1, WC-2, UR-1) adds an allowance drop to it. Read from the set's ceiling "
                "notes when omitted")},
            "to_structure_centres": {"type": "boolean", "description": (
                "true when the reaches are scheduled MH to MH (sewer, storm): a run ending on a manhole, inlet or "
                "box is carried to its centre. Off by default; structure_ends lists them either way")},
            "bridge_gaps": {"type": "boolean", "description": (
                "default true: gaps between separate picks of one run (a box, a manhole drawn in another pen) are "
                "measured across. false when a gap is no run (a curb stopped for a crosswalk or a flush ramp)")},
            "include_enlarged_areas": {"type": "boolean", "description": (
                "default false: pipe inside an enlarged-plan boundary on this sheet (a broken-line box with a callout "
                "to the enlarged plan) is left out and listed under left_to_enlarged_plans, so it is taken off once, "
                "on the enlarged plan. true only when the enlarged plan is not being taken off")},
        }, ["sheet_id", "picks"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/systems-measure",
        "body": ("sheet_id", "picks", "label", "vertical_heights", "fixture_drop_heights", "ceiling_ft",
                 "to_structure_centres", "bridge_gaps", "include_enlarged_areas"), "kind": "read", "timeout": 60.0, "result_limit": 20000,
    },
    {
        "name": "get_wall_model",
        "description": ("READ the job's shared WALL MODEL for explicit surface runs in any trade, including authored Drywall and Paint. Generic wall geometry is available without a specialist suite. Tile-specific profiles/products apply only to tile conditions, never infer them for other trades. Every wall is a developed elevation, the same model the "
                        "canvas's Wall elevations panel draws. Surface runs (a wall x a height) whose ends meet "
                        "are ONE wall; each wall is unwrapped into faces in feet (width x height, openings, "
                        "niches, benches, curbs, the tiled SF), every corner read inside / outside, and every "
                        "edge typed (trim edges vs sealant lines). Each trim edge carries a profile family read "
                        "from the documents with a citation, else it is a decision (cited multiple choice, "
                        "option A carried). profiles[] totals LF per family with the stick cut plan. Tub / "
                        "shower surrounds also come back as surround_parts (a bill of materials read off those "
                        "walls). Read-only; quantities only, no prices. Pass sheet to keep one sheet's walls."),
        "input_schema": _obj({"sheet": {"type": "string", "description": 'only the walls on this sheet key ("plan.pdf#3")'}}),
        "method": "GET", "path": "/api/projects/{project_id}/canvas/wall-model",
        "query": {"sheet": "sheet"}, "kind": "read", "timeout": 70.0, "result_limit": 16000,
    },
    {
        "name": "read_room_finish_schedule",
        "description": ("READ THE ROOM FINISH SCHEDULE — the drawing's own room -> finish table (ROOM / NAME / FLOOR / "
                        "BASE / walls N E S W or WALLS / CEILING / REMARKS), read DETERMINISTICALLY off the sheet's "
                        "text layer with the canvas's schedule engine: no model call, nothing guessed, every value "
                        "cited to its cell box (page fractions, the get_sheet_image frame). Several schedules on one "
                        "sheet are each read; a typical-room row ('PATIENT ROOMS') is kept; phrase cells (MATCH "
                        "EXIST, N/A) are kept as written and never read as tags. When the project has been parsed, "
                        "`check` compares the schedule against the parsed rooms per room and surface. `warnings` "
                        "names layouts the reader could not place — never ignore them. `finishes` lists every tag "
                        "with its surfaces and room count (add_condition the ones you will measure). crop narrows "
                        "to one schedule. Indexed results page with offset/limit; follow next_offset until has_more:false. "
                        "Source tables page complete room rows, including literal qualifiers and cell boxes. Keep the "
                        "same crop and expected_source_sha256 on continuation calls. READ-ONLY. Scanned sheets have no text layer."),
        "input_schema": _obj({
            "sheet_id": {"type": "string", "description": 'sheet key ("file.pdf#page") the schedule is printed on'},
            "offset": {"type": "integer", "minimum": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            "expected_source_sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$", "description": "source identity from the first page; refuses continuation after a source replacement"},
            "crop": _obj({k: {"type": "number", "minimum": 0, "maximum": 1} for k in ("x0", "y0", "x1", "y1")},
                         ["x0", "y0", "x1", "y1"]) | {"description": "page-fraction box around one schedule; omit to read every schedule on the sheet"},
        }, ["sheet_id"]),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/room-finish-schedule",
        "body": ("sheet_id", "crop", "expected_source_sha256"), "view": "room_finish_schedule",
        "kind": "read", "timeout": 70.0, "result_limit": 16000,
    },
    {
        "name": "reconcile_rooms",
        "description": ("RECONCILE EVERY ROOM ON THE PLANS AGAINST THE ROOM FINISH SCHEDULE — deterministically, each "
                        "answer cited. Reads every listed sheet's text (default: every page of the current source "
                        "PDFs, up to max_sheets), finds the schedule(s) and the room labels on the plans, and "
                        "returns resolved (room + where + finishes per surface, each cited to its schedule cell), "
                        "typical (covered by a typical row), unmatched (labels on the plans NO row answers for — "
                        "LOOK before pricing) and not_drawn (scheduled rooms no listed sheet shows). Bounded by a "
                        "20 s budget: sheets not reached come back in `remaining` — re-call with sheet_ids. "
                        "READ-ONLY."),
        "input_schema": _obj({
            "sheet_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 80,
                          "description": "sheets to read (plans AND the schedule sheet); omitted = every page of the current source PDFs"},
            "max_sheets": {"type": "integer", "minimum": 1, "maximum": 80, "description": "cap when sheet_ids is omitted (default 40)"},
            "offset": {"type": "integer", "minimum": 0, "description": "first resolved room of this page of the census (default 0); follow next_offset"},
        }),
        "method": "POST", "path": "/api/projects/{project_id}/canvas/reconcile-rooms",
        "body": ("sheet_ids", "max_sheets"), "kind": "read", "timeout": 85.0, "result_limit": 16000, "view": "room_census",
    },
    # ── library: the company's bid sheets and templates ──────────────────────
    {
        "name": "list_library",
        "description": ("The company library: bid-sheet workbooks and estimate / proposal / RFI templates the "
                        "company has set up, including assembly templates (id + name each), and which one is the company default for each. Read assembly_components with read_costbook_records before inferring formulas or materials from a template name. "
                        "READ-ONLY — only a company admin edits the library, in Settings. An empty list means the "
                        "company has not added any yet; say so and point to the Library page."),
        "input_schema": _obj({}),
        "method": "GET", "path": "/api/library", "scoped": False, "view": "library", "kind": "read",
    },
    {
        "name": "get_project_library",
        "description": ("Which bid sheet / estimate / proposal / RFI template THIS project uses now (its own pick, "
                        "else the company default)."),
        "input_schema": _obj({}),
        "method": "GET", "path": "/api/projects/{project_id}/library", "kind": "read",
    },
    {
        "name": "set_project_library",
        "description": ("Choose the bid sheet / templates this project uses (ids from list_library). A blank value "
                        "returns that kind to the company default. Changes which template exports and RFIs use — "
                        "it does not edit the library or the takeoff. Do it when the person names a choice."),
        "input_schema": _obj({k: {"type": "string", "description": f"{k} id from list_library; blank = company default"}
                              for k in ("bidsheet", "estimate", "proposal", "rfi")}),
        "method": "PUT", "path": "/api/projects/{project_id}/library",
        "body": ("bidsheet", "estimate", "proposal", "rfi"), "kind": "write",
    },
    {
        "name": "preview_estimate_template",
        "description": ("Show what applying an ESTIMATE template would change on this project's estimate — the "
                        "markups it would set and the default lines it would add — WITHOUT changing anything. "
                        "Always run this and tell the person in plain words what will change before "
                        "apply_estimate_template. Needs a built estimate (the takeoff read first). template_id "
                        "defaults to the project's chosen estimate template."),
        "input_schema": _obj({"template_id": {"type": "string", "description": "estimate template id from list_library"}}),
        "method": "POST", "path": "/api/projects/{project_id}/estimate-template/preview",
        "body": ("template_id",), "kind": "read",
    },
    {
        "name": "apply_estimate_template",
        "description": ("Apply an ESTIMATE template to this project: markups are set and missing default lines are "
                        "added as add-ons (nothing existing is removed). Written to the decision log, so it is "
                        "attributable and survives a re-read. ONLY after preview_estimate_template AND the person "
                        "said yes in this conversation. confirmed:true only requests a review card; it cannot authorize the write. After the signed-in user approves that exact card, use its approval_id. Never approve a request yourself."),
        "input_schema": _obj({
            "template_id": {"type": "string", "description": "estimate template id from list_library"},
            "confirmed": {"type": "boolean", "description": "legacy intent flag; never approval authority"},
            "approval_id": {"type": "string", "maxLength": 80, "description": "approved request ID from the signed-in review card; omit to request a preview"},
            "locked_ok": {"type": "boolean", "description": "request a submitted-bid override; a real manager must decide it"},
        }, ["confirmed"]),
        "method": "POST", "path": "/api/projects/{project_id}/estimate-template/apply",
        "body": ("template_id", "approval_id", "locked_ok"), "view": "template_applied", "kind": "write", "require": "confirmed",
    },
    # ── intake: plans in the chat become the project's plan set ──────────────
    {
        "name": "add_attachments_to_project",
        "description": ("For a SMALL PDF the person attached in the composer of THIS message (a real plan set is dropped "
                        "on the panel and uploaded by the app directly, never through you — if you were told plans "
                        "were added, they are already saved, do not call this). Saves the attached PDF files into the open project "
                        "as its documents — the same thing the Documents drop zone does (dedup by content; a "
                        "same-named sheet with new content is recorded as a revision). Only PDFs attached to the "
                        "current message are available; screenshots are never saved as plans. Returns the files "
                        "now on the project and the document summary (pages, size class). Explicitly classified specifications "
                        "queue local indexing automatically: check get_spec_index, then use bounded cited source reads. "
                        "Unclassified documents need the user's type selection before paid reading. For drawings, use "
                        "start_parse after the person requests reading. Never show AI usage or dollar estimates in chat."),
        "input_schema": _obj({}),
        "method": "POST", "path": "/api/projects/{project_id}/upload", "kind": "write", "handler": "attachments",
        "timeout": 120.0,
    },
    {
        "name": "start_parse",
        "description": ("Read the project's documents. mode:'index' builds the existing native-text index with "
                        "no paid extraction or trade derivation. mode:'auto' (default) reads the explicitly selected pages; "
                        "Empty selection is refused. Scanned/unsupported coverage remains explicit. "
                        "mode:'extract' uses the active general or suite reader to build the project model "
                        "(cited draft facts for any trade, or the specialized Flooring model). Returns AT ONCE; the job runs for "
                        "minutes in the background — the panel shows progress and tells the person when it is "
                        "done; use parse_status only to check. For paid extraction, the first call "
                        "(confirmed absent) returns the document summary and starts nothing. confirmed:true requests a server-owned review card, "
                        "never authorizes execution. After the signed-in user approves that exact card, supply "
                        "approval_id. Show the selected-page allowance and estimated reading cost; never disclose internal provider rates or budgets. "
                        "If the project's reader is switched off, pass enable_parser:true to switch it on."),
        "input_schema": _obj({
            "mode": {"type": "string", "enum": ["auto", "index", "extract"], "description": "index = native source index only; auto/extract = read selected pages"},
            "sheets": {"type": "array", "maxItems": 200, "items": {"type": "string"}, "description": "Explicit page keys from the person’s sheet picker; never choose pages for them"},
            "confirmed": {"type": "boolean", "description": "true requests a document-reading review card; never authorizes execution"},
            "large_set_ok": {"type": "boolean", "description": "compatibility flag; execution still requires the exact signed-in decision"},
            "enable_parser": {"type": "boolean", "description": "true = switch the project's Parser on if it is off, then start"},
            "approval_id": {"type": "string", "maxLength": 80, "description": "approved exact paid-job request from the signed-in review card"},
        }),
        "method": "POST", "path": "/api/projects/{project_id}/parse", "kind": "write", "handler": "start_parse",
        "timeout": 60.0,
    },
    {
        "name": "parse_status",
        "description": ("Where a parse stands: state running | done | error | idle, the progress message (on done, "
                        "a one-line result), and extraction_degraded — a non-empty list means a reader model "
                        "failed mid-parse and the result leaned on the others, which the person should hear "
                        "about. Free. After done, get_project_model is the parsed result."),
        "input_schema": _obj({}),
        "method": "GET", "path": "/api/projects/{project_id}/parse-status", "kind": "read", "handler": "parse_status",
    },
    # ── workspace: no project needed ─────────────────────────────────────────
    {
        "name": "list_projects",
        "description": ("The projects THIS person can open — id, name, GC, market, status, bid-due date. Use it to "
                        "find a job by name, or to see what is on their board. archived:true lists the archive."),
        "input_schema": _obj({"archived": {"type": "boolean", "description": "true = archived projects instead of active (default false)"}}),
        "method": "GET", "path": "/api/projects", "scoped": False, "query": {"archived": "archived"},
        "view": "projects", "kind": "read",
    },
    {
        "name": "create_project",
        "description": ("Create a project on the bid board — the New Project button. name is required; gc / market "
                        "(city, ST) / bid_due_date (YYYY-MM-DD) land on the board and calendar. The optional "
                        "header fields (address, architect, building_owner, plan_date, gc_attn, gc_address, "
                        "gc_email, gc_phone) print on the bid sheet, proposal and RFI emails: fill only what the "
                        "person told you or the invitation states, never guess one. IDEMPOTENT BY NAME: an active "
                        "project with the same name is returned as existing:true instead of a twin. The new "
                        "project becomes the OPEN project for the rest of this turn and the panel follows it. "
                        "Next: add_attachments_to_project (plans in this message), then start_parse."),
        "input_schema": _obj({
            "name": {"type": "string", "minLength": 1, "description": 'project name as the team will look for it, e.g. "Sample Office Building - Springfield, IL"'},
            "trades": {"type": "array", "minItems": 1, "maxItems": 50,
                       "items": {"type": "string", "minLength": 1, "maxLength": 80},
                       "description": "Project work-package defaults explicitly requested by the person, e.g. general, flooring, drywall or paint. General measurements remain available; a trade label does not grant specialist automation."},
            "gc": {"type": "string", "description": "general contractor / bid requestor"},
            "market": {"type": "string", "description": "city, ST"},
            "bid_due_date": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$", "description": "YYYY-MM-DD"},
            "address": {"type": "string", "description": "JOBSITE address"},
            "architect": {"type": "string"},
            "building_owner": {"type": "string", "description": "owner of the building — never the estimator"},
            "plan_date": {"type": "string", "description": 'as printed on the set, e.g. "09/14/2026 (Bid Set)"'},
            "gc_attn": {"type": "string", "description": "the person the proposal is addressed to"},
            "gc_address": {"type": "string"},
            "gc_email": {"type": "string", "description": "also where RFIs go"},
            "gc_phone": {"type": "string"},
            "allow_duplicate": {"type": "boolean", "description": "true = create even when an active project has this name"},
        }, ["name"]),
        "method": "POST", "path": "/api/projects", "scoped": False, "kind": "write", "handler": "create_project",
    },
    {
        "name": "open_project",
        "description": ("Open one of THIS person's projects by name or id — the rest of the turn works inside it and "
                        "the panel follows to it. Only projects on their own board can be opened; an unknown or "
                        "unavailable one comes back as not found. If several match, you get the list — ask which."),
        "input_schema": _obj({"project": {"type": "string", "description": "project name (or part of it) or id"}}, ["project"]),
        "method": "GET", "path": "/api/projects", "scoped": False, "kind": "read", "handler": "open_project",
    },
    {
        "name": "draft_company_setup",
        "description": ("Set up the company by chat: fill the company setup walk-through with what the person told you and "
                        "open it for them (company, trades they bid, first labor/material prices, margins and tax, proposal "
                        "terms). NOTHING is saved by this call: company settings are admin-only, so a company admin reviews "
                        "each step and presses Save. Pass only what they said; never invent a price, margin, tax rate or "
                        "license number. Use it when they describe their company or ask to set up the workspace, and when "
                        "THE COMPANY block says setup has not been run and they are starting out. For a person who is not "
                        "a company admin the walk-through does not open: tell them an admin runs it (Settings → Company)."),
        "input_schema": _obj({
            **{k: {"type": "string", "maxLength": 400} for k in (
                "company_name", "company_contact", "company_email", "company_phone", "company_address", "company_license",
                "service_area", "warranty_text", "terms_text")},
            "trades": {"type": "array", "maxItems": 30, "items": {"type": "string", "minLength": 1, "maxLength": 80},
                       "description": "trades the company bids, lower case: flooring, plumbing, electrical, doors and windows, drywall, paint, ..."},
            "standard_inclusions": {"type": "array", "maxItems": 40, "items": {"type": "string", "maxLength": 300}},
            "standard_exclusions": {"type": "array", "maxItems": 40, "items": {"type": "string", "maxLength": 300}},
            "proposal_valid_days": {"type": "number", "minimum": 0, "maximum": 365},
            "tax_basis": {"type": "string", "enum": ["sell", "cost_marked_up", "cost"],
                          "description": "what sales tax is figured on: sell = marked-up material price (tax after markup); "
                                         "cost_marked_up = material cost, marked up with it, no tax line (tax before markup); "
                                         "cost = material cost, passed through at cost. Ask; never assume."},
            "rounding_method": {"type": "string", "enum": ["per_line", "sheet", "sheet_rows"],
                                "description": "per_line = every line rounded to the cent; sheet = unrounded to the total like "
                                               "a spreadsheet; sheet_rows = line costs to the cent, bid = sum of printed rows"},
            "tile_waste_rule": {"type": "string", "enum": ["larger", "layout"],
                                "description": "a tile layout orders the larger of the layout and net x (1 + waste %), or the layout alone"},
            **{k: {"type": "number", "minimum": 0, "maximum": 95 if "margin" in k else 100, "description": "percent"} for k in (
                "default_labor_margin_pct", "default_material_margin_pct", "default_tax_rate_pct", "default_freight_rate_pct",
                "default_overhead_pct", "default_contingency_pct", "default_bond_pct", "default_waste_pct")},
            "prices": {"type": "array", "maxItems": 25, "description": "labor / material prices the person stated (their COST)",
                       "items": _obj({"name": {"type": "string", "minLength": 1, "maxLength": 120},
                                      "category": {"type": "string", "enum": ["labor", "material", "equipment", "subcontract"]},
                                      "unit": {"type": "string", "enum": ["ea", "sf", "sy", "lf", "hr", "day", "ls"]},
                                      "unit_cost": {"type": "number", "minimum": 0}}, ["name", "unit_cost"])},
        }),
        "method": "GET", "path": "/api/settings", "scoped": False, "kind": "read", "handler": "company_setup_draft",
    },
]



from reading.tool_specs import TOOLS as READING_TOOLS
TOOLS.extend(READING_TOOLS)
# A whole schedule fits one read (2026-10-25: the 8,000-character default cut a 40-row door schedule into pages, and the
# chat read it in up to 47 calls); result_projection.cited_table_json compacts rows before cutting any.
for _spec in READING_TOOLS:
    if _spec["name"] == "query_table":
        _spec["result_limit"] = 24000
# The multi-call primitives the record's answers replace for lookups stay available, marked as the fallback.
_FALLBACK = {
    "query_table": "FALLBACK for a mark or room lookup: lookup_mark / room_facts / door_facts answer from the record first; "
                   "use this to page a whole schedule. ",
    "find_schedule": "FALLBACK: the record (lookup_mark, search_record kinds=schedule) answers which schedule defines a "
                     "mark. ",
    "read_drawing_links": "FALLBACK: get_record / lookup_mark give a code's or note's links one hop with sources; use this "
                          "only for a note paragraph or a link the record lacks. ",
    "search_drawings": "FALLBACK after the record: answer marks, rooms, doors and status from lookup_mark / room_facts / "
                       "door_facts / project_status; search the drawings when they say not_in_record and the person "
                       "wants a look. ",
    "read_sheet_text": "FALLBACK after the record (lookup_mark / room_facts / door_facts): read a sheet's text when the "
                       "record says not_in_record or the question is about prose the record does not hold. ",
}
for _spec in TOOLS:
    if _spec["name"] in _FALLBACK and not _spec["description"].startswith("FALLBACK"):
        _spec["description"] = _FALLBACK[_spec["name"]] + _spec["description"]
from learning_agent_tools import TOOLS as LEARNING_TOOLS
TOOLS.extend(LEARNING_TOOLS)
from specifications.tool_specs import TOOLS as SPECIFICATION_TOOLS
TOOLS.extend(SPECIFICATION_TOOLS)
from estimating_workspace_tools import TOOLS as ESTIMATING_WORKSPACE_TOOLS
TOOLS.extend(ESTIMATING_WORKSPACE_TOOLS)
from library_intake_tools import TOOLS as LIBRARY_INTAKE_TOOLS
TOOLS.extend(LIBRARY_INTAKE_TOOLS)
from inbox_tools import TOOLS as INBOX_TOOLS
TOOLS.extend(INBOX_TOOLS)
from trade_suites_tools import TOOLS as TRADE_SUITE_TOOLS
TOOLS.extend(TRADE_SUITE_TOOLS)

bind_contracts(TOOLS)
BY_NAME: dict[str, dict[str, Any]] = {t["name"]: t for t in TOOLS}


# ── availability ─────────────────────────────────────────────────────────────

def enabled() -> bool:
    """The loop can act. Every turn authenticates with a turn token minted for the
    person who asked (``agent_tokens.mint_turn``), so no server-wide agent token is
    needed: the tools are on whenever a project is open and the asker is a seat."""
    return True


_SERVICE_GATES = {"get_estimate_proposals": "collaboration storage", "process_floor_sheet": "floor model"}


def _service_ready(spec: dict) -> bool:
    """A tool backed by an external service is offered only where that service is configured."""
    if spec.get("service") == "floor_model":
        import floor_model
        return floor_model.available()     # set up AND answering (a model taken out offers no model tools)
    if spec["name"] == "get_estimate_proposals":      # its route answers 404 without collaboration storage
        from collab import config as collab_config
        return collab_config.enabled()
    if spec["name"] == "process_floor_sheet":         # the cached floor-model path, on Kentucky AI hosted models
        import floor_model_cache
        try:
            return floor_model_cache.settings()[2]
        except Exception:   # noqa: BLE001 - a misconfigured endpoint is simply not offered
            return False
    return True


def suite_definitions():
    from suites.registry import DEFINITIONS
    return DEFINITIONS.values()


def suite_names(spec: dict) -> str:
    """The suite(s) a tool belongs to, for a message: spec["suite"] is one name or a list (any of them opens the tool)."""
    suite = spec.get("suite")
    return " or ".join([suite] if isinstance(suite, str) else list(suite or ()))


def suite_allows(spec: dict, project_id: str | None) -> bool:
    """A tool with a ``suite`` is offered when ANY of its suites is available to the project (suites.is_available).
    The count tools (trade_takeoff, doors_windows_takeoff) carry no suite: they stay available on every
    project (owner 2026-10-18, multi-trade); the suites add the package, conditions, guidance and booking."""
    suite = spec.get("suite")
    if not suite:
        return True
    return any(suites.is_available(name, project_id) for name in ([suite] if isinstance(suite, str) else suite))


def schemas(project_open: bool = True, *, include_legacy_geometry: bool = False, project_id: str | None = None,
            include_unavailable: bool = False) -> list[dict[str, Any]]:
    """Tool definitions for the Messages API — name/description/input_schema only.
    With no project open only the workspace tools (``scoped: False``) are offered:
    a project-scoped call would have nowhere to land. ``include_unavailable`` describes every tool whatever its
    suite, service or learning store (the MCP catalog: availability is reported separately, a call says why)."""
    out = []
    analyses = {"trace_room", "detect_rooms", "trace_line", "symbol_sweep"}
    for t in TOOLS:
        if t["name"] in GATED_TOOLS and gate_up():
            continue
        if include_unavailable:
            pass
        elif t in LEARNING_TOOLS:
            import learning_agent
            import learning_memory
            if not learning_agent.available() or t['name'] == 'get_workflow_memory' and not learning_memory.available():
                continue
        if not project_open and t.get("scoped", True):
            continue
        if not include_unavailable and not suite_allows(t, project_id):
            continue
        if not include_unavailable and not _service_ready(t):
            continue
        if not include_legacy_geometry and t["name"] in ("propose_takeoff", "propose_symbol_count"):
            continue
        schema = strict_schema(t["input_schema"])
        description = t["description"]
        if t["name"] in analyses:
            for key in ("propose", "condition_id"):
                schema["properties"].pop(key, None)
            description = ("Analyze the drawing and return compact scoped candidate IDs with quantity previews and coverage. "
                           "Geometry stays on the server. Inspect IDs with get_candidate_image; propose selected IDs using propose_candidates. "
                           "No proposal is made by this analysis. " + description.split("READ-ONLY")[0])
            from agent_runtime.analysis_failures import FALLBACKS
            description+=' Bounded analysis returns partial candidates, coverage and a specific reason when it stops. '+FALLBACKS[t['name']]+' Allow at most one retry per identical input; do not repeat a timed-out analysis.'
        # revise_proposal keeps verts_norm in the chat (owner 2026-10-19: "sonnet should be allowed to alter and
        # manipulate proposed shapes"): the server checks every new corner against the sheet's linework instead.
        out.append({"name": t["name"], "description": description, "input_schema": schema})
    return out


def self_base_url(request=None) -> str:
    """Where the loop calls ITSELF. Derived from the live request's server port
    (dev runs :8000, the Studio :8010) so nothing is hardcoded; SPLINE_SELF_URL
    overrides for odd deployments (a reverse proxy in front, a container)."""
    override = os.getenv("SPLINE_SELF_URL", "").strip()
    if override:
        return override.rstrip("/")
    port = 8000
    try:
        server = (request.scope or {}).get("server") if request is not None else None
        if server and server[1]:
            port = int(server[1])
    except Exception:  # noqa: BLE001 — a missing/odd scope just means the default port
        pass
    return f"http://127.0.0.1:{port}"


# ── request building ─────────────────────────────────────────────────────────

def _qs_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


FLOOR_WAIT_RESERVE_S = 20.0   # left in the turn after a status wait: the model's next round and its final answer


def floor_model_wait() -> int:
    """Seconds a floor_model_status call may wait server-side for a running job: up to 25, never eating into the time
    the turn needs to read the result and answer."""
    budget = current_budget()
    if budget is None:
        return 0
    return int(max(0.0, min(25.0, budget.remaining() - FLOOR_WAIT_RESERVE_S)))


FLOOR_TAKEOFF_AFTER_S = 15.0  # floor_takeoff's own work after the model answers: room check, splits, proposals


FLOOR_STREAM_WAIT_S = 540.0   # on the stream route floor_takeoff waits this long for the floor model, inside the turn
# ...and each call's own work after the model answers (room check, splits, finish reads, proposals): a dense sheet takes
# minutes (eval 2026-10-20, Delta #5: the first call outlived its 150 s limit, so the turn's takeoff showed as failed)
FLOOR_STREAM_AFTER_S = 240.0
FLOOR_WORK_MARGIN_S = 30.0    # of FLOOR_STREAM_AFTER_S, kept for the route's answer to come back before the call's timeout


def floor_takeoff_wait() -> float:
    """Seconds a floor_takeoff call may wait for the floor model before answering "running": what the turn has left,
    less the room check and proposals that follow and the model's next round. Live 2026-10-19 (Restaurant A120, a fresh
    trial upload): with 16 s left in the turn the call waited its full 55 s default, the request timed out, and the chat
    showed the takeoff as failed while the job was still running fine; the retry then ran it."""
    budget = current_budget()
    if budget is None:
        return 55.0
    if budget.streamed:
        return 55.0         # each call's wait; run_tool repeats it until the job is done (FLOOR_STREAM_WAIT_S)
    return round(max(0.0, min(55.0, budget.remaining() - FLOOR_WAIT_RESERVE_S - FLOOR_TAKEOFF_AFTER_S)), 1)


def _build(spec: dict, project_id: str, args: dict) -> tuple[str, dict, dict | None]:
    """(path, query params, json body) for one tool call."""
    if spec["name"] == "floor_model_status" and args.get("sheet_id"):
        if args.get("job_id"):
            raise ToolError("floor_model_status: supply sheet_id or job_id, not both")
        return (f"/api/projects/{quote(project_id, safe='')}/floor-model",
                {"sheet_id": str(args["sheet_id"])}, None)
    fmt: dict[str, str] = {}
    if spec.get("scoped", True):
        fmt["project_id"] = quote(project_id, safe="")
    for key in spec.get("path_args", ()):
        val = args.get(key)
        if not val:
            raise ToolError(f"{spec['name']}: {key} is required")
        fmt[key] = quote(str(val), safe="")
    path = spec["path"].format(**fmt)
    if spec["name"] in ("trace_room", "detect_rooms", "symbol_sweep", "trace_line"):
        path = f"/api/projects/{fmt['project_id']}/canvas/agent-candidates/analyze/{spec['name']}"
    if spec["name"] == "propose_symbol_count":
        if args.get("handle"):
            return (f"/api/projects/{fmt['project_id']}/canvas/agent-candidates/propose-analysis", {},
                    {"handle": str(args["handle"]), "condition_id": str(args.get("condition_id") or "")})

    params: dict[str, str] = {key:_qs_value(value) for key,value in spec.get("query_fixed",{}).items()}
    for arg, param in (spec.get("query") or {}).items():
        if args.get(arg) not in (None, ""):
            if spec["name"] == "get_candidate" and arg == "compare_candidate_ids":
                params[param] = ",".join(args[arg])
            else:
                params[param] = [_qs_value(value) for value in args[arg]] if isinstance(args[arg],list) else _qs_value(args[arg])
    for arg, subkeys in (spec.get("query_obj") or {}).items():
        obj = args.get(arg)
        if isinstance(obj, list) and len(obj) == len(subkeys):
            obj = dict(zip(subkeys, obj))        # [x0, y0, x1, y1] given as an array, as list_systems' region is
        if isinstance(obj, dict):
            for k in subkeys:
                if obj.get(k) is not None:
                    params[k] = _qs_value(obj[k])

    body: dict | None = None
    if spec.get("body"):
        body = {k: args[k] for k in spec["body"] if args.get(k) is not None}
    if spec["name"] == "floor_model_status":
        wait = floor_model_wait()
        if wait:
            params["wait_s"] = str(wait)
    if spec["name"] == "derive_base" and body is not None and "fills" not in body and not body.get("openings") \
            and not body.get("boundary_only"):
        body["fills"] = True        # door openings off the plan, never a width the person is asked for (2026-10-19)
    if spec["name"] == "floor_takeoff" and body is not None and current_budget() is not None:
        body["wait_s"] = floor_takeoff_wait()
        if getattr(current_budget(), "streamed", False):
            # the route's own work gets the time this call waits for it (FLOOR_STREAM_AFTER_S), less a margin for the
            # reply: it capped itself at 15 s, so a dense sheet's splits, gap and tag clicks ran "out of time"
            # (open-model eval 2026-10-21, Delta #5: 23 room tags left unclicked with the caller still waiting)
            body["work_s"] = FLOOR_STREAM_AFTER_S - FLOOR_WORK_MARGIN_S
    return path, params, body


# ── post-processors (mirror of the reshaping server.js does client-side) ─────


def _source_pages(project_id: str, sheets: list) -> list:
    """Each page of the project's plan documents: {sheet_id, file, page, on_canvas}, the canvas's own key spelling
    (page 1 of a one-page file bare). Capped at 400 pages; the reply says when there are more."""
    try:
        import page_tools
        import store
        rec = store.get_project(project_id) or {}
    except Exception:  # noqa: BLE001
        return []
    on = {page_tools.sheet_key(*page_tools.parse_key(x.get("sheet_id") or "")) for x in sheets if x.get("sheet_id")}
    out = []
    for f in rec.get("source_files") or []:
        if f.get("superseded_by") or (f.get("kind") not in (None, "plan", "drawing") and f.get("document_role") not in (None, "drawing")):
            continue
        n = int(f.get("pages") or 0)
        for pg in range(1, n + 1):
            key = page_tools.sheet_key(f["name"], pg)
            out.append({"sheet_id": key, "file": f["name"], "page": pg, "on_canvas": key in on})
            if len(out) >= 400:
                return out
    return out

def _view_annotations(data: Any, args: dict) -> Any:
    """get_annotations' summary/filter view — the same reshape server.js applies,
    and the reason it exists is context economy: a real project's full doc is
    hundreds of shapes of geometry that would be truncated into uselessness."""
    if not isinstance(data, dict):
        return data
    from agent_runtime.turn_context import shape_breakdown
    if any(key.startswith('_agent_') for key in data):
        # Analysis records/receipts have their own scoped inspection tools.
        # Including every old analysis can hide the requested eight shapes
        # behind generic context truncation, even after a condition filter.
        data = {key: value for key, value in data.items() if not key.startswith('_agent_')}
    summary = bool(args.get("summary"))
    sheet_id = args.get("sheet_id") or ""
    condition = args.get("condition") or ""
    if not (summary or sheet_id or condition or args.get("compact_shapes") or args.get("shape_ids")):
        return data
    shapes = list(data.get("shapes") or [])
    sheets = list(data.get("sheets") or [])
    conditions = list(data.get("conditions") or [])
    if condition:
        key = condition.lower()
        hit = [c for c in conditions
               if c.get("id") == condition
               or str(c.get("tag") or c.get("finish_tag") or "").lower() == key]
        if not hit:
            tags = ", ".join(str(c.get("tag") or c.get("finish_tag") or c.get("id")) for c in conditions)
            raise ToolError(f'no condition matched "{condition}" — tags: {tags}')
        ids = {c.get("id") for c in hit}
        conditions = hit
        shapes = [s for s in shapes if s.get("condition_id") in ids]
    if sheet_id:
        sheets = [s for s in sheets if s.get("sheet_id") == sheet_id]
        shapes = [s for s in shapes if s.get("sheet_id") == sheet_id]
    if args.get("shape_ids"):
        wanted = set(args["shape_ids"])
        shapes = [s for s in shapes if s.get("id") in wanted]
        if wanted - {s.get("id") for s in shapes}:
            raise ToolError("Requested shape IDs are missing from this filtered view; inspect the current IDs before changing anything")
    if args.get("compact_shapes"):
        offset, limit = int(args.get("offset", 0)), int(args.get("limit", 20))
        page = shapes[offset:offset + limit]
        ids = {s.get("condition_id") for s in page}
        def keep(value, keys):
            return {key: copy.deepcopy(value[key]) for key in keys if key in value}
        counts = lambda key: {v: sum(s.get(key) == v for s in shapes) for v in dict.fromkeys(s.get(key) for s in shapes)}
        reviewed = sum((s.get("origin") or {}).get("reviewed") is True for s in shapes)
        pending = sum((s.get("origin") or {}).get("reviewed") is False for s in shapes)
        return {"schema": data.get("schema"), "project_id": data.get("project_id"), **({"rev": data["rev"]} if "rev" in data else {}),
            "sheets": sheets, "compact_shapes": True, "history_omitted": True, "buildup_omitted": True,
            "conditions": [keep(c, ("id", "finish_tag", "tag", "trade", "measure_kind", "work_package_id", "height_ft", "params", "parameter_metadata", "multiplier")) for c in conditions if c.get("id") in ids],
            "shapes": [_bounded_vertices({**keep(s, ("id", "sheet_id", "condition_id", "measure_role", "cuts_shape_id", "verts_norm", "verts_norm_holes", "curved", "stair", "label", "computed", "height_ft", "height_override", "drywall_openings", "wall", "alternate")),
                "origin": keep(s.get("origin") or {}, ("method", "actor", "user", "reviewed", "proposed_ts", "accepted_ts", "candidate_id", "source_hash", "derived"))})
                       if len(args.get("shape_ids") or []) != 1 else
                       {**keep(s, ("id", "sheet_id", "condition_id", "measure_role", "cuts_shape_id", "verts_norm", "verts_norm_holes", "curved", "stair", "label", "computed", "height_ft", "height_override", "drywall_openings", "wall", "alternate")),
                        "origin": keep(s.get("origin") or {}, ("method", "actor", "user", "reviewed", "proposed_ts", "accepted_ts", "candidate_id", "source_hash", "derived"))} for s in page],
            "shape_counts": {"total": len(shapes), "pending_review": pending, "reviewed": reviewed,
                "unrecorded_review": len(shapes)-reviewed-pending, "by_sheet": counts("sheet_id"), "by_condition": counts("condition_id"),
                **shape_breakdown(shapes, conditions)},
            "coverage": {"total": len(shapes), "returned": len(page), "offset": offset, "complete": offset == 0 and len(page) == len(shapes),
                "has_more": offset+len(page)<len(shapes), "next_offset": offset+len(page) if offset+len(page)<len(shapes) else None},
            "note": "Current saved geometry/review evidence only; not semantic verification. Build-up and edit/rejection history deliberately omitted; use a standard filtered read for those. Follow next_offset before claiming complete coverage. Proposer is not the acceptor."}
    if summary:
        def by(key: str) -> dict:
            out: dict[str, int] = {}
            for s in shapes:
                out[s.get(key)] = out.get(s.get(key), 0) + 1
            return out
        pending = sum(1 for s in shapes if (s.get("origin") or {}).get("reviewed") is False)
        # Full build-ups only when one condition was asked for: ~2.4 KB each sampled every condition past the 8th
        # (and its work_package_id) out of an ordinary project's summary, so the agent could not find condition IDs.
        full = bool(condition)
        from agent_runtime.turn_context import package_view
        labels, hidden = package_view(str(data.get("project_id") or ""), conditions) if data.get("project_id") else ({}, "")
        return {
            "schema": data.get("schema"), "project_id": data.get("project_id"),
            **({"rev": data["rev"]} if "rev" in data else {}),
            # which package holds each condition, by name: the canvas panel lists the active package's only (A7)
            **({"work_packages": {k: v for k, v in labels.items()
                                  if any(c.get("work_package_id") == k for c in conditions)}} if labels else {}),
            **({"packages_note": hidden} if hidden else {}),
            "sheets": [_compact_sheet(x) for x in sheets],
            # every page of the project's documents, opened on the canvas or not (demo 2026-11-21: the sheet list
            # showed only page 13 of a set whose page 26 renders); open_sheet adds one to the canvas
            **({"source_pages": _source_pages(str(data.get("project_id") or ""), sheets)} if not sheet_id and data.get("project_id") else {}),
            "conditions": conditions if full else [_compact_condition(c) for c in conditions],
            **({} if full else {"conditions_note": "Compact rows (build-up rows counted, not listed). For one condition's "
                                                     "build-up rows and their keys: get_annotations summary:true condition:<id>."}),
            "shape_counts": {"total": len(shapes), "pending_review": pending,
                             "by_sheet": by("sheet_id"), "by_condition": by("condition_id"),
                             **shape_breakdown(shapes, conditions)},
            "note": "summary view — re-call with sheet_id/condition filters for geometry. Shape totals are not room counts; "
                    "cross-sheet scope has not been reconciled, so quantities on different sheets are not established as additive.",
            **(_shape_index(shapes, args) if (sheet_id or condition) else {}),
        }
    return {**data, "sheets": sheets, "conditions": conditions, "shapes": shapes}


FLOOR_MODEL_COLUMNS = "candidate_id|sf|room|verdict|tags|floor|condition_id|note|x0|y0|x1|y1"
FLOOR_MODEL_ROWS = 160


def _room_cells(r: dict) -> tuple[str, ...]:
    """(room label, room-check verdict, the tags inside, the schedule FLOOR code, the matching condition_id, a short
    note) for one floor-model room. sf is the canvas ruler's preview; when only the model's own figure exists it says
    so ("model:52.1") rather than mixing bases."""
    check = r.get("check") if isinstance(r.get("check"), dict) else {}
    floor = str((check.get("schedule") or {}).get("floor") or "").replace("|", "/")
    base = str((check.get("schedule") or {}).get("base") or "").replace("|", "/")
    tags = "+".join(str(t.get("tag")) for t in check.get("tags") or [] if isinstance(t, dict) and t.get("tag"))
    notes = [str(w) for w in r.get("warnings") or [] if w]
    if r.get("note") and r["note"] not in notes:
        notes.append(str(r["note"]))
    if base:
        notes.insert(0, f"base {base}")
    note = "; ".join(notes)[:160].replace("|", "/")
    room = str(r.get("room") or "")
    first = (check.get("tags") or [{}])[0] if check.get("verdict") == "room" else {}
    if room and isinstance(first, dict) and str(first.get("tag")) == room and first.get("name"):
        room = f"{room} {first['name']}"         # the label is the room number; the plan's name helps the reader
    return (room.replace("|", "/")[:60], str(check.get("verdict") or ""), tags.replace("|", "/"),
            floor, str(check.get("condition_id") or ""), note)


def _view_floor_model_status(data: Any, args: dict) -> Any:
    """A finished floor-model job as one compact line per room (box in the verts_norm frame), withheld rooms first and
    in full: ~250 chars of JSON per room overflows the result limit on a 50-room sheet and the withheld rooms are
    lost; one "a|b|c" string per room keeps a 138-room sheet within the result limit even with its room-check columns.
    Each row carries the room check (verdict room / merged / not_a_room / untagged and the room tags inside) and the
    room's tag as its label, so the chat can act per room without an extra call."""
    if not isinstance(data, dict) or not isinstance(data.get("rooms"), list):
        return data
    rooms = data["rooms"]
    withheld = []
    for r in rooms:
        if not r.get("withheld_reason"):
            continue
        room, verdict, tags, *_ = _room_cells(r)
        withheld.append({"index": r.get("index"), "model_sf": r.get("area_sf_model"), "reason": r.get("withheld_reason"),
                         **({"room": room} if room else {}), **({"verdict": verdict, "tags": tags} if verdict else {}),
                         **({"box": r["box"]} if r.get("box") else {})})
    rows = []
    for r in rooms:
        if r.get("withheld_reason"):
            continue
        sf = r.get("area_sf")
        if sf is None and r.get("area_sf_model") is not None:
            sf = f"model:{r['area_sf_model']}"
        rows.append("|".join("" if v is None else str(v) for v in (r.get("candidate_id"), sf, *_room_cells(r),
                                                                  *(r.get("box") or [None] * 4))))
    out = {**{k: v for k, v in data.items() if k != "rooms"}, "withheld_rooms": withheld,
           "candidates": {"columns": FLOOR_MODEL_COLUMNS, "rows": rows[:FLOOR_MODEL_ROWS]}}
    if len(rows) > FLOOR_MODEL_ROWS:
        out["candidates"]["more"] = (f"{len(rows) - FLOOR_MODEL_ROWS} more rooms: list_candidates with this analysis_id, "
                                     f"offset {FLOOR_MODEL_ROWS}")
    return out


SHAPE_INDEX_PAGE = 60
SHAPE_INDEX_COLUMNS = ["id", "condition_id", "role", "sf", "vertices", "pending", "x0", "y0", "x1", "y1", "label"]
_CONDITION_KEYS = ("id", "finish_tag", "tag", "trade", "flooring_type", "measure_kind", "work_package_id", "multiplier",
                   "unit_type", "params", "height_ft", "labor_class", "product", "color", "alternate")
_SHEET_KEYS = ("sheet_id", "label", "page_label", "units_per_px")
MAX_COMPACT_VERTICES = 64


INVALID_TAGS = ("", "undefined", "null", "none")
INVALID_TAG_FIX = ("made by an earlier client bug (a missing tag saved as text): nothing is deleted for you. Move its "
                   "shapes to the right condition (edit_shape condition), then the person deletes it in the Conditions "
                   "panel")


def _compact_condition(c: dict) -> dict:
    out = {k: c[k] for k in _CONDITION_KEYS if k in c and c[k] not in (None, "", [], {})}
    rows = c.get("buildup")
    if isinstance(rows, list):
        out["buildup_rows"] = len(rows)
    if str(c.get("finish_tag") or c.get("tag") or "").strip().lower() in INVALID_TAGS:
        # blank / "undefined" tags are refused at creation now; one made before stays the person's data, flagged
        # (review 2026-12-03: cnd-8b6bbc25 "undefined" listed among the real tags)
        out["invalid_tag"] = INVALID_TAG_FIX
    return out


def _compact_sheet(sheet: dict) -> dict:
    if not isinstance(sheet, dict):
        return sheet
    out = {k: sheet[k] for k in _SHEET_KEYS if k in sheet}
    origin = sheet.get("scale_origin")
    if isinstance(origin, dict):
        out["scale_origin"] = {k: origin[k] for k in ("confirmed", "selected_label", "source") if k in origin}
    for key in ("calibration_regions", "calibration_axes"):
        if sheet.get(key):
            out[key] = sheet[key]
    return out


def _bounded_vertices(shape: dict) -> dict:
    """A compact shape keeps its vertices unless there are many (a model room can carry ~2,000): then its box and
    count, so a 20-shape page still fits and every ID arrives. get_candidate_image / a single-shape read shows it."""
    pts = shape.get("verts_norm")
    if not isinstance(pts, list) or len(pts) <= MAX_COMPACT_VERTICES:
        return shape
    xy = [p for p in pts if isinstance(p, (list, tuple)) and len(p) == 2]
    out = {k: v for k, v in shape.items() if k not in ("verts_norm", "verts_norm_holes")}
    if xy:
        out["box_norm"] = [round(min(p[0] for p in xy), 4), round(min(p[1] for p in xy), 4),
                           round(max(p[0] for p in xy), 4), round(max(p[1] for p in xy), 4)]
    out["vertex_count"] = len(pts)
    out["vertices_omitted"] = "over 64 vertices: compare boxes and quantities, or read this one shape with shape_ids"
    return out


def _shape_index(shapes: list, args: dict) -> dict:
    """Shape ids without geometry for a filtered summary, one compact row per shape (bounding box in the
    verts_norm frame): a model room can carry ~2,000 vertices, so the geometry view overflows the result
    limit before the chat ever sees most ids."""
    start = max(0, int(args.get("offset") or 0))
    page = shapes[start:start + SHAPE_INDEX_PAGE]
    rows = []
    for s in page:
        pts = [p for p in (s.get("verts_norm") or []) if isinstance(p, (list, tuple)) and len(p) == 2]
        box = [round(min(p[0] for p in pts), 4), round(min(p[1] for p in pts), 4),
               round(max(p[0] for p in pts), 4), round(max(p[1] for p in pts), 4)] if pts else [None] * 4
        rows.append([s.get("id"), s.get("condition_id"), s.get("measure_role"), (s.get("computed") or {}).get("area_sf"),
                     len(pts), (s.get("origin") or {}).get("reviewed") is False, *box, str(s.get("label") or "")[:60]])
    nxt = start + len(page)
    return {"shape_index": {"columns": SHAPE_INDEX_COLUMNS, "rows": rows, "offset": start, "total": len(shapes),
                            **({"next_offset": nxt} if nxt < len(shapes) else {})}}


# Flag bits from sheet_image.extract_sheet_vectors (keep in lockstep).
_SEG_CURVE, _SEG_CLIP, _SEG_FILLONLY = 1, 2, 4
_SLIVER_PT = 0.6   # the thickest filled sliver read as a line (twin: mcp/vectors.js SLIVER_PT)


def _view_sheet_vectors(data: Any, args: dict) -> Any:
    """Distill raw segments into wall RUNS the model can build a polygon from.

    Presentation reduction ONLY — no mask, no flood, no ring, and every coordinate
    passes through untouched (merging happens on the fixed axis in point space; the
    emitted numbers are the same normalized fractions the endpoint returned). A
    truncated payload is REFUSED, never partially used — a partial wall set is a
    leaking polygon (same rule the MCP tracer follows).

    Emits compact CSV-style rows because result_text json.dumps's a nested array at
    ~10 chars per number: `axis,fixed,from,to,len_ft,w_pt` — `h` means constant
    y=fixed with x running from→to, `v` is the transpose; diagonals carry their own
    x1,y1,x2,y2 columns."""
    if not isinstance(data, dict):
        return data
    if data.get("truncated"):
        raise ToolError(
            f"get_sheet_vectors: {data.get('seg_total', '?')} segments in this crop exceed the "
            f"{data.get('seg_count', '?')}-segment budget — the payload is truncated and a partial "
            "wall set is a leaking polygon. Halve the crop (one room, not one wing) and re-call.")

    W, H = (list(data.get("page_pt") or [0, 0]) + [0, 0])[:2]
    if not (W and H):
        return data
    segs = list(data.get("segs") or [])
    flags = list(data.get("flags") or [])
    widths = list(data.get("widths") or [])
    ft_per_pt = float(data.get("ft_per_pt") or 0)
    min_w = float(args.get("min_width_pt") or 0)
    min_len_ft = float(args.get("min_len_ft") if args.get("min_len_ft") is not None else 1.0)
    max_runs = max(20, min(600, int(args.get("max_runs") or 240)))
    # length floor in POINTS: from feet when calibrated, else a fixed 8-pt floor so
    # hatch spam doesn't flood an uncalibrated read
    min_len_pt = (min_len_ft / ft_per_pt) if ft_per_pt else 8.0

    hbuf: dict[float, list] = {}   # fixed_y_pt(0.5-rounded) → [x0_pt, x1_pt, w]
    vbuf: dict[float, list] = {}
    diags: list[list] = []
    counts = {"curve": 0, "dropped_thin": 0, "dropped_short": 0, "dropped_nonstroke": 0, "from_fill": 0}
    thin_max = 0.0     # the heaviest stroke min_width_pt dropped
    fills_h: list[tuple] = []   # (fixed_pt, from_pt, to_pt) of filled, never-stroked axis edges
    fills_v: list[tuple] = []

    for i in range(0, len(segs) - 3, 4):
        j = i // 4
        fl = flags[j] if j < len(flags) else 0
        w = float(widths[j]) if j < len(widths) else 0.0
        if fl & _SEG_CLIP:
            counts["dropped_nonstroke"] += 1
            continue
        if fl & _SEG_CURVE:
            counts["curve"] += 1        # curve chunks don't merge into runs — see note
            continue
        if fl & _SEG_FILLONLY:
            # a filled, never-stroked outline: held back, then paired into a sliver line below
            x1p, y1p, x2p, y2p = segs[i] * W, segs[i + 1] * H, segs[i + 2] * W, segs[i + 3] * H
            if abs(y2p - y1p) < 0.5:
                fills_h.append(((y1p + y2p) / 2, min(x1p, x2p), max(x1p, x2p)))
            elif abs(x2p - x1p) < 0.5:
                fills_v.append(((x1p + x2p) / 2, min(y1p, y2p), max(y1p, y2p)))
            else:
                counts["dropped_nonstroke"] += 1
            continue
        if min_w and w < min_w:
            counts["dropped_thin"] += 1
            thin_max = max(thin_max, w)
            continue
        x1p, y1p, x2p, y2p = segs[i] * W, segs[i + 1] * H, segs[i + 2] * W, segs[i + 3] * H
        dx, dy = abs(x2p - x1p), abs(y2p - y1p)
        if max(dx, dy) < min_len_pt:
            counts["dropped_short"] += 1
            continue
        if dy < 0.5:      # horizontal: constant y — 0.5-pt bucket via ×2 rounding.
            # int(x + 0.5), not round(): Python rounds half-to-even, JS Math.round
            # rounds half-up, and the twin in mcp/vectors.js must bucket identically.
            key = int(y1p + y2p + 0.5)
            hbuf.setdefault(key, []).append([min(x1p, x2p), max(x1p, x2p), w])
        elif dx < 0.5:    # vertical: constant x
            key = int(x1p + x2p + 0.5)
            vbuf.setdefault(key, []).append([min(y1p, y2p), max(y1p, y2p), w])
        else:
            diags.append([segs[i], segs[i + 1], segs[i + 2], segs[i + 3],
                          (dx * dx + dy * dy) ** 0.5, w])

    # Revit-style sliver lines (roofing trade check 2026-11-21: a roof plan's eaves, ridge and gable ends were 0.24-pt
    # FILLED paths, so the agent saw no roof at all). Two filled edges at most SLIVER_PT apart that overlap, and run at
    # least 4x that gap, are one line: their centerline, with the gap as its width. Exempt from the stroke-width floor
    # (a fill has no stroke). Any other fill edge is poché or a glyph outline and stays out, as before.
    def _slivers(fills: list, buf: dict) -> None:
        fills.sort()
        used = [False] * len(fills)
        for a in range(len(fills)):
            if used[a]:
                continue
            fa, a0, a1 = fills[a]
            for b in range(a + 1, len(fills)):
                fb, b0, b1 = fills[b]
                if fb - fa > _SLIVER_PT:
                    break
                lo, hi = max(a0, b0), min(a1, b1)
                shorter = min(a1 - a0, b1 - b0)
                if used[b] or shorter <= 0 or hi - lo < 0.75 * shorter:
                    continue
                gap, length = fb - fa, max(a1, b1) - min(a0, b0)
                if length < max(min_len_pt, 4 * gap):
                    continue
                used[a] = used[b] = True
                counts["from_fill"] += 1
                mid = (fa + fb) / 2
                buf.setdefault(int(2 * mid + 0.5), []).append([min(a0, b0), max(a1, b1), gap])
                break
        counts["dropped_nonstroke"] += used.count(False)

    _slivers(fills_h, hbuf)
    _slivers(fills_v, vbuf)

    def _merge(buf: dict) -> list[list]:
        out = []
        for key, spans in buf.items():
            spans.sort()
            cur = spans[0][:]
            for s in spans[1:]:
                if s[0] <= cur[1] + 0.5:                     # overlapping / abutting
                    cur[1] = max(cur[1], s[1])
                    cur[2] = max(cur[2], s[2])               # keep the heaviest stroke
                else:
                    out.append([key / 2.0, *cur])
                    cur = s[:]
            out.append([key / 2.0, *cur])
        return out

    def _ft(length_pt: float) -> str:
        return f"{length_pt * ft_per_pt:.1f}" if ft_per_pt else ""

    rows = []   # (len_pt, csv_line, axis)
    for fixed_pt, a, b, w in _merge(hbuf):
        if b - a < min_len_pt:
            counts["dropped_short"] += 1
            continue
        rows.append((b - a, f"h,{fixed_pt / H:.5f},{a / W:.5f},{b / W:.5f},{_ft(b - a)},{w:.2f}", "h"))
    for fixed_pt, a, b, w in _merge(vbuf):
        if b - a < min_len_pt:
            counts["dropped_short"] += 1
            continue
        rows.append((b - a, f"v,{fixed_pt / W:.5f},{a / H:.5f},{b / H:.5f},{_ft(b - a)},{w:.2f}", "v"))
    drows = [(ln, f"{x1:.5f},{y1:.5f},{x2:.5f},{y2:.5f},{_ft(ln)},{w:.2f}")
             for x1, y1, x2, y2, ln, w in diags]

    capped = len(rows) + len(drows) > max_runs
    if capped:                                   # longest-first survives the cap
        rows.sort(key=lambda r: -r[0])
        dshare = max(0, max_runs - len(rows))
        rows, drows = rows[:max_runs], sorted(drows, key=lambda r: -r[0])[:dshare]
    rows.sort(key=lambda r: (r[2], r[1]))        # back to axis+position for readability
    counts.update(h=sum(1 for r in rows if r[2] == "h"),
                  v=sum(1 for r in rows if r[2] == "v"), d=len(drows))

    out = {
        "sheet": data.get("sheet"), "crop": data.get("crop"),
        "page_pt": [W, H], "units_per_px": data.get("units_per_px"),
        "ft_per_pt": ft_per_pt or None,
        "frame": ("normalized 0..1 of the visual page, origin top-left, y down — the SAME frame "
                  "verts_norm uses. Copy these numbers straight into a polygon."),
        "columns": "axis,fixed,from,to,len_ft,w_pt",
        "runs": "\n".join(r[1] for r in rows),
        "counts": counts, "capped": capped,
    }
    if drows:
        out["diagonal_columns"] = "x1,y1,x2,y2,len_ft,w_pt"
        out["diagonals"] = "\n".join(r[1] for r in drows)
    if not ft_per_pt:
        out["note"] = "sheet not calibrated — len_ft is empty; geometry is still exact"
    if counts["curve"]:
        out["curve_note"] = (f"{counts['curve']} curved segment(s) in this window are not merged into "
                             "runs — verify curved walls against a get_sheet_image render and place "
                             "vertices along the curve from that render")
    if min_w and thin_max >= 0.8 * min_w:
        # flooring trade check 2026-11-21: set 011 draws its walls at 0.48 pt, the guidance's 0.5 dropped every wall and
        # the model read "no plan in this window"
        out["thin_note"] = (f"strokes up to {thin_max:.2f} pt were dropped as thinner than min_width_pt {min_w:g}: walls on "
                            f"this sheet may be drawn that thin. Call again with min_width_pt {thin_max:.2f}.")
    if not segs:
        out["note"] = "no vector layer in this window — the page is likely a scan; use get_sheet_image with grid"
    return out


def _view_annotations_list(data: Any, args: dict) -> Any:
    """list_annotations' reshape — the same join server.js does client-side:
    condition_id resolved to its finish tag, verdicts split OUT of the note list
    (a seal is a verdict, not a note), filters applied server-side of the model.
    Only ever returns the reshaped view — never the raw doc, which on a real
    project is hundreds of shapes of geometry."""
    if not isinstance(data, dict):
        return data
    conds = list(data.get("conditions") or [])
    tag_of = lambda c: c.get("finish_tag") or c.get("tag") or ""  # noqa: E731
    by_id = {c.get("id"): tag_of(c) for c in conds}
    shape_cond = {s.get("id"): s.get("condition_id") for s in data.get("shapes") or []}
    rows = list(data.get("markups") or [])
    # sanitizeApprovals' contract, mirrored: safe to key on and render
    verdicts = [a for a in (data.get("approvals") or [])
                if isinstance(a, dict) and a.get("id") and a.get("sheet_id")
                and a.get("actor") in ("estimator", "agent")
                and isinstance(a.get("at"), (list, tuple)) and len(a["at"]) == 2]
    sheet_id = args.get("sheet_id") or ""
    condition = args.get("condition") or ""
    if sheet_id:
        rows = [m for m in rows if m.get("sheet_id") == sheet_id]
        verdicts = [a for a in verdicts if a.get("sheet_id") == sheet_id]
    if condition:
        key = condition.lower()
        hit = [c for c in conds if c.get("id") == condition or tag_of(c).lower() == key]
        if not hit:
            tags = ", ".join(filter(None, (tag_of(c) for c in conds))) or "(none)"
            raise ToolError(f'no condition matched "{condition}" — tags: {tags}')
        ids = {c.get("id") for c in hit}
        rows = [m for m in rows if m.get("condition_id") in ids]
        verdicts = [a for a in verdicts if shape_cond.get(a.get("shape_id")) in ids]
    return {
        "annotations": [{
            "id": m.get("id"), "sheet_id": m.get("sheet_id"), "type": m.get("type"),
            "text": m.get("text") or "", "condition_id": m.get("condition_id") or "",
            "condition": by_id.get(m.get("condition_id")) or "",
            **({"at": m["at"]} if m.get("at") else {}),
            **({"target": m["target"]} if m.get("target") else {}),
            **({"rect": m["rect"]} if m.get("rect") else {}),
        } for m in rows],
        "count": len(rows),
        "unattached": sum(1 for m in rows if not m.get("condition_id")),
        "verdicts": [{
            "id": a["id"], "actor": a["actor"], "sheet_id": a["sheet_id"],
            "at": a["at"], "ts": a.get("ts", ""),
            **({"shape_id": a["shape_id"]} if a.get("shape_id") else {}),
            **({"note": a["note"]} if a.get("note") else {}),
            "condition": by_id.get(shape_cond.get(a.get("shape_id"))) or "",
            "mine": a["actor"] == "agent",
        } for a in verdicts],
        "verdict_count": {"estimator": sum(1 for a in verdicts if a["actor"] == "estimator"),
                          "agent": sum(1 for a in verdicts if a["actor"] == "agent")},
    }


def _view_estimate_lines(data: Any, args: dict) -> Any:
    """build_estimate's reply, condensed per finish tag: a real job is hundreds of
    exploded lines and the model needs the shape of the estimate, not every row."""
    if not isinstance(data, dict):
        return data
    lines = [ln for ln in (data.get("estimate_lines") or []) if isinstance(ln, dict)]
    by_tag: dict[str, list[dict]] = {}
    by_scope: dict[str, dict] = {}
    scope_trades = {scope.get("id"): scope.get("trade") or "flooring"
                    for scope in data.get("scope_items", []) if isinstance(scope, dict)}
    for ln in lines:
        scope_id = ln.get("scope_item_ref") or ""
        trade = ln.get("trade") or scope_trades.get(scope_id, "")
        row = {"item": ln.get("item"), "role": ln.get("role"), "qty": ln.get("qty"), "unit": ln.get("unit"),
               "scope_item_ref": scope_id, "trade": trade,
               **({"needs_qty": True} if ln.get("needs_qty") else {}),
               **({"price_tbd": True} if ln.get("price_tbd") else {})}
        by_tag.setdefault(ln.get("finish_tag") or "(untagged)", []).append(
            row)
        if scope_id:
            by_scope.setdefault(scope_id, {"finish_tag": ln.get("finish_tag"), "trade": trade, "lines": []})["lines"].append(row)
    out = {
        "line_count": len(lines),
        "needs_qty": sum(1 for ln in lines if ln.get("needs_qty")),
        "rev": data.get("rev"),
        "by_finish_counts": {tag: len(rows) for tag, rows in by_tag.items()},
        "by_scope_counts": {key: len(scope["lines"]) for key, scope in by_scope.items()},
        "line_lists_truncated": any(len(rows)>25 for rows in by_tag.values()) or any(len(scope["lines"])>25 for scope in by_scope.values()),
        "next_tool": {"name":"read_project_records", "arguments":{"section":"estimate_lines","offset":0}},
        "price_tbd": sum(1 for ln in lines if ln.get("price_tbd")),
        "by_finish": {tag: rows[:25] for tag, rows in by_tag.items()},
        "by_scope": {scope_id: {**scope, "lines": scope["lines"][:25]} for scope_id, scope in by_scope.items()},
        "note": "quantities only — call estimate_summary for prices",
    }
    if len(json.dumps(out, default=str)) > 7500:
        # Every line sat in BOTH groupings, so a 12-tag estimate overflowed and was sampled. by_scope keeps the lines
        # (it separates trades sharing one finish tag); by_finish names which scope items carry each tag.
        out["by_finish"] = {tag: {"lines": len(rows), "scope_item_refs": sorted({r["scope_item_ref"] for r in rows if r["scope_item_ref"]})}
                            for tag, rows in by_tag.items()}
        out["by_finish_note"] = "Lines are listed once, under by_scope."
    return out


_TOTAL_KEYS = ("bid_total", "cost", "labor_bid", "material_bid", "labor_cost", "material_cost",
               "hard_material_cost", "hard_material_bid", "labor_margin_pct", "material_margin_pct",
               "tax_rate_pct", "freight_rate_pct", "overhead_pct", "overhead", "contingency_pct", "contingency",
               "bond_pct", "bond", "round_to", "rounding_adj",
               "tax", "freight", "travel_cost", "blended_margin_pct", "margin_excl_tax_pct", "lm_margin_pct", "line_count", "labor_only",
               "labor_hours", "crew_days", "by_category", "by_cost_code", "profit", "escalation", "markup_steps")


def _view_rfq_drafts(data: Any, args: dict) -> Any:
    """draft_rfqs' reply: the drafts (vendor, email, subject, line count, body) and the withheld lines, not the model."""
    if not isinstance(data, dict):
        return data
    rfq = data.get("vendor_rfq") or {}
    drafts = [{"vendor": d.get("vendor_name", ""), "vendor_key": d.get("vendor_key", ""),
               "email": d.get("vendor_email", "") or "(needs an email)", "subject": d.get("subject", ""),
               "lines": d.get("item_count", 0), "body": (d.get("body") or "")[:3000]} for d in rfq.get("drafts") or []]
    return {"drafts": drafts, "withheld": [{"material": o.get("material", ""), "reason": o.get("reason", "")}
                                            for o in rfq.get("omitted") or []][:40],
            "next": "Drafts only. The person reviews them on the project's RFQ section and sends each one themselves."}


def _view_price_edit(data: Any, args: dict) -> Any:
    """Report the saved override separately from costs held by scope policy."""
    if not isinstance(data,dict):
        return data
    target=args.get('target')
    field={'finish_price':'finish_price_overrides','labor_override':'labor_rate_overrides',
           'installed_price':'installed_prices'}.get(target,'labor_rate_overrides')
    if field not in data:
        return data
    label=' '.join(str((args.get('fields') or {}).get('label','')).lower().split())
    value=data[field].get(label)
    return {'state':'applied','target':target,'label':label,'value':value,
            'cleared':label not in data[field],'rev':data.get('rev'),
            'note':'Project override saved. Quantities are unchanged. Use estimate_summary to check whether scope responsibility or other holds prevent pricing.'}


def _view_estimate_write(data: Any, args: dict) -> Any:
    """set_bid_terms / add_bid_terms / set_estimating_rule / set_alternate: what changed, never the whole project document
    (review 2026-12-03: each replied with the ~80 KB model and set_bid_terms' exclusions still read [], with no word that
    the write was held for a person's review)."""
    if not isinstance(data, dict):
        return data
    target = str(args.get("target") or "")
    fields = args.get("fields") if isinstance(args.get("fields"), dict) else {}
    lst = "exclusions" if target.startswith("exclusion") else "inclusions" if target.startswith("inclusion") else ""
    if lst:
        asked = {"target": target, **({"text": fields.get("text")} if target.endswith("_add") else {lst: fields.get(lst)})}
        current = {lst: list(data.get(lst) or [])} if isinstance(data.get(lst), list) else {}
    elif "rule" in args:
        asked = {"rule": args.get("rule"), "mode": args.get("mode")}
        rules = data.get("rules") if isinstance(data.get("rules"), dict) else {}
        current = {"modes": rules.get("modes")} if rules else {}
    else:
        asked = {k: args[k] for k in ("id", "label", "description", "kind") if args.get(k) is not None}
        alts = data.get("alternates") if isinstance(data.get("alternates"), list) else []
        aid = data.get("id")
        current = {"alternate": next((a for a in alts if isinstance(a, dict) and a.get("id") == aid), None),
                   "alternates": len(alts)} if alts else {}
    if data.get("proposal_saved"):
        return {"state": "awaiting_review", "applied": False, "requested": asked,
                "proposal_ids": list(data.get("pending_proposals") or []), "pending_count": data.get("pending_count"),
                **({"current_" + k: v for k, v in current.items()}),
                "note": ("Saved as a suggestion for a person's Keep or Dismiss in the app (the project's estimate changes "
                         "waiting for review); nothing is applied until they keep it. Tell the person it is waiting for "
                         "their review; never say it was changed.")}
    out = {"state": "applied", "applied": True, "requested": asked, **current}
    for k in ("rev", "pattern_decisions", "id"):
        if k in data:
            out[k] = data[k]
    return out


def _view_priced_summary(data: Any, args: dict) -> Any:
    """estimate_summary's reply without the per-line table: totals, per-finish and
    per-role subtotals, alternates, and the lines that need a person's attention."""
    if not isinstance(data, dict):
        return data
    totals = data.get("totals") or {}
    lines = [ln for ln in (data.get("lines") or []) if isinstance(ln, dict)]
    if any(k in args for k in ('line_offset','line_limit','line_role','line_finish_tag',
                               'record_text_offset','record_text_chars','expected_record_sha256')):
        from agent_runtime import record_text
        try:
            record_text.validate(args.get('record_text_offset'), args.get('record_text_chars',2000),
                                 args.get('expected_record_sha256'))
        except ValueError as error:
            raise ToolError(str(error)) from error
        project_total=len(lines)
        filters={k:args[k] for k in ('line_role','line_finish_tag') if k in args}
        if any(not isinstance(v,str) for v in filters.values()):raise ToolError('Pricing source filters must be text')
        if 'line_role' in args:lines=[ln for ln in lines if ln.get('role')==args['line_role']]
        if 'line_finish_tag' in args:lines=[ln for ln in lines if ln.get('finish_tag')==args['line_finish_tag']]
        offset=args.get('line_offset',0);limit=args.get('line_limit',5)
        if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=10:
            raise ToolError('Pricing source pages require line_offset>=0 and line_limit1–10')
        revision = hashlib.sha256(json.dumps(
            {'pricing':{k:data[k] for k in ('lines','totals','rev','source','currency','freeze','stub','stub_lines') if k in data}, 'filters':filters},
            sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()
        expected = args.get('expected_pricing_revision')
        if (offset or args.get('record_text_offset') is not None) and expected is None:
            raise ToolError('Continuation requires expected_pricing_revision from the first line page')
        if expected is not None and expected != revision:
            raise ToolError('Pricing evidence changed; restart at line_offset0 before combining source rows')
        if offset > len(lines):
            raise ToolError('Line offset exceeds this pricing source scope; restart at line_offset0')
        keys=('id','scope_item_ref','finish_tag','item','role','trade','work_package_id','unit','qty',
              'unit_price','extended','matched_by','needs_qty','price_tbd','by_owner','cost_category','cost_code',
              'hours','crew_id','crew_rate','units_per_hour','production_unit','crew_hours','worker_hours',
              'scope_ownership','by_others','responsibility_pending','rate_issue')
        selected=[{k:ln[k] for k in keys if k in ln} for ln in lines[offset:offset+limit]]
        for row,ln in zip(selected,lines[offset:offset+limit]):
            if isinstance(ln.get('quantity_path'),dict):
                row['quantity_path']={k:ln['quantity_path'][k] for k in
                    ('basis','net_basis','waste_pct','coverage','purchase_quantity','purchase_unit') if k in ln['quantity_path']}
        end=offset+len(selected)
        result = {'schema':'opentakeoff.priced_line_sources.v1','lines':selected,'offset':offset,'limit':limit,
                'live':bool(args.get('live',False)),
                'pricing_revision':revision,
                'total':len(lines),'has_more':end<len(lines),'next_offset':end if end<len(lines) else None,
                'filters':filters,'project_lines_total':project_total,
                'available_line_roles':sorted({ln['role'] for ln in data.get('lines',[]) if isinstance(ln,dict) and isinstance(ln.get('role'),str)}),
                'totals':{k:totals[k] for k in _TOTAL_KEYS if k in totals},
                'totals_precision':'Display-rounded monetary totals; use bid_total directly rather than summing rounded components.',
                **{k:data[k] for k in ('source','currency','rev','freeze','stub','stub_lines') if k in data},
                # stub says whether any line carries a sample rate, as the summary says it (Michael 2026-12-03: stub:true
                # beside stub_lines 0); the price source being the sample book is said apart
                **({'stub':bool(data.get('stub_lines', data.get('stub')))} if 'stub' in data or 'stub_lines' in data else {}),
                **({'price_source_is_sample':True} if data.get('stub') and not data.get('stub_lines', True) else {}),
                'note':'Exact priced line evidence; continue with expected_pricing_revision. Sample rates and missing quantities are not quotations or complete scope. No estimate was changed.'}
        if args.get('record_text_offset') is not None:
            if not selected:
                raise ToolError('Record offset is outside the pricing source scope')
            arguments = {'line_offset':offset, 'line_limit':limit, **filters,
                         'expected_pricing_revision':revision, 'live':result['live']}
            try:
                return record_text.page(selected[0], {**result,'lines':[]}, 'estimate_summary', arguments,
                    offset=args['record_text_offset'], max_chars=args.get('record_text_chars',2000),
                    expected_sha256=args.get('expected_record_sha256'), offset_argument='line_offset')
            except (ValueError, RuntimeError) as error:
                raise ToolError(str(error)) from error
        return result
    mixed_stub = bool(data.get("stub_lines") and any(ln.get("matched_by") not in (None, "stub") for ln in lines))
    attention = [{"finish_tag": ln.get("finish_tag"), **({"scope_item_ref": ln.get("scope_item_ref"),
                  "trade": ln.get("trade"), "work_package_id": ln.get("work_package_id")} if "by_scope" in totals else {}), "item": ln.get("item"), "qty": ln.get("qty"),
                  "unit": ln.get("unit"),
                  "why": "resolve scope responsibility" if ln.get("responsibility_pending") else "price TBD" if ln.get("price_tbd") else "needs quantity" if ln.get("needs_qty") else "unpriced",
                  **({key: ln[key] for key in ("matched_by", "scope_issue", "responsibility_pending", "scope_ownership", "work_package_id", "rate_issue") if key in ln}
                     if ln.get("responsibility_pending") or ln.get("rate_issue") else {})}
                 for ln in lines
                 if ln.get("price_tbd") or ln.get("needs_qty") or (ln.get("extended") is None and not ln.get("by_owner"))]
    result = {
        "stub": bool(data.get("stub_lines", data.get("stub"))),
        **({"stub_lines": data["stub_lines"]} if isinstance(data.get("stub_lines"), int) else {}),
        "currency": data.get("currency", "USD"),
        **({"source": data.get("source")} if data.get("stub_lines", data.get("stub")) else {
        "pricing_feed_source": data.get("source")}),
        **({
        "line_price_sources": [{"item": ln.get("item"), "role": ln.get("role"),
                                "matched_by": ln.get("matched_by"), "unit_price": ln.get("unit_price"),
                                "unit": ln.get("unit"), "qty": ln.get("qty"),
                                "needs_qty": bool(ln.get("needs_qty")),
                                **({"quantity_path": {key: ln["quantity_path"].get(key) for key in
                                    ("basis", "net_basis", "waste_pct", "coverage", "purchase_quantity", "purchase_unit")}}
                                   if isinstance(ln.get("quantity_path"), dict) and ln["quantity_path"].get("basis") == "formula" else {})} for ln in lines[:30]],
        "line_price_sources_total": len(lines), "line_price_source_limit": 30,
        } if mixed_stub or not data.get("stub_lines", data.get("stub")) else {}),
        "line_status_counts": {
            "non_sample_rows_with_cost_extension": sum(ln.get("matched_by") != "stub" and ln.get("extended") is not None for ln in lines),
            "sample_rows_with_cost_extension": sum(ln.get("matched_by") == "stub" and ln.get("extended") is not None for ln in lines),
            "sample_rows_without_cost_extension": sum(ln.get("matched_by") == "stub" and ln.get("extended") is None for ln in lines),
            "non_sample_rows_without_cost_extension": sum(ln.get("matched_by") != "stub" and ln.get("extended") is None for ln in lines),
            "needs_attention_rows": len(attention),
            "note": "The four extension/sample groups are disjoint. Needs-attention overlaps them; do not subtract it again.",
        },
        **({"sample_rate_rows": sum(ln.get("matched_by") == "stub" for ln in lines),
            "sample_rate_rows_contributing_cost": sum(ln.get("matched_by") == "stub" and ln.get("extended") is not None for ln in lines)} if mixed_stub else {}),
        "totals_precision": "Monetary summary fields are rounded for display. Rounded component sums may differ by a cent from the engine's once-rounded bid total; these fields do not expose exact internal intermediate values.",
        "display_total_reconciliation": data.get("display_total_reconciliation"),
        "note": (f"{data['stub_lines']} row(s) still carry sample rates; other rows use their stated price sources. Missing quantities remain unresolved and do not contribute costs. Sample rates are not quotations."
                 if mixed_stub else "No sample prices were used. Explicit project/company rates are applied where available; unresolved lines remain unpriced."
                 if data.get("stub") and data.get("stub_lines") == 0 else data.get("note", "")),
        **({"freeze": data["freeze"]} if "freeze" in data else {}),
        "totals": {k: totals.get(k) for k in _TOTAL_KEYS if k in totals},
        "by_finish": totals.get("by_finish"), **({"by_scope": totals["by_scope"]} if "by_scope" in totals else {}), "by_role": totals.get("by_role"),
        "alternates": [{k: a.get(k) for k in ("id", "label", "description", "kind", "amount", "total", "delta") if k in a}
                       for a in (data.get("alternates") or []) if isinstance(a, dict)],
        "needs_attention": attention[:30], "needs_attention_count": len(attention),
    }

    # Retain the historical all-sample summary contract, including its explicit
    # placeholder warning. Mixed/real pricing and opt-in source pages expose
    # the expanded audit facts; no quantities or money are recalculated here.
    if data.get("stub") and lines and all(ln.get("matched_by") == "stub" for ln in lines):
        for key in ("line_status_counts", "totals_precision", "display_total_reconciliation"):
            result.pop(key, None)
        for key in ("hard_material_cost", "hard_material_bid", "labor_margin_pct", "material_margin_pct",
                    "tax_rate_pct", "freight_rate_pct", "overhead_pct", "overhead", "contingency_pct",
                    "contingency", "bond_pct", "bond", "round_to", "rounding_adj"):
            result["totals"].pop(key, None)
    return result


def _view_projects(data: Any, args: dict) -> Any:
    """The board rows, trimmed to what a chat needs (a record carries the whole
    source manifest and bid state — noise the model does not need)."""
    rows = data if isinstance(data, list) else []
    keep = ("id", "name", "gc", "market", "status", "bid_due_date", "archived")
    return {"projects": [{k: r.get(k) for k in keep if r.get(k) not in (None, "")} for r in rows if isinstance(r, dict)],
            "count": len(rows)}


def _view_library(data: Any, args: dict) -> Any:
    """Names and ids only — what the model needs to pick a template by."""
    if not isinstance(data, dict):
        return data
    brief = lambda rows: [{"id": r.get("id"), "name": r.get("name") or r.get("title") or r.get("filename") or r.get("id")}  # noqa: E731
                          for r in (rows or []) if isinstance(r, dict)]
    templates={k:brief(v) for k,v in (data.get('templates') or {}).items()}
    assembly_rows=[row for row in (data.get('templates') or {}).get('assembly') or [] if isinstance(row,dict)]
    for raw,entry in zip(assembly_rows,templates.get('assembly',[])):
        if isinstance(raw.get('components'),list):entry['component_count']=len(raw['components'])
        entry['details_omitted']=True
        entry['next_tool']={'name':'read_costbook_records','arguments':{'kind':'assembly_components','template_id':entry['id']}}
    return {"bidsheets": brief(data.get("bidsheets")),
            "templates": templates,
            "totals": {'bidsheets':len(data.get('bidsheets') or []),'templates':{k:len(v) for k,v in templates.items()}},
            "note": "Discovery names and IDs only; template contents, formulas, rates and workbook mappings are omitted. A name does not establish materials, costs or scope. Inspect assembly components with the supplied recovery tool; inspect other template contents in the Library UI.",
            "defaults": data.get("defaults") or {}}


def _view_template_applied(data: Any, args: dict) -> Any:
    """The apply reply carries the whole re-projected model; the plan + count is
    all the model (and the person) needs."""
    if not isinstance(data, dict):
        return data
    return {"applied": data.get("applied", 0), "plan": data.get("plan")}


def _view_room_finish_schedule(data: Any, args: dict) -> Any:
    """Page complete compatibility rows before the generic result limiter can sample them.

    Offsets count room rows across tables, never characters or clipped cells.
    Indexed fallbacks already supply their own paging and retain their shape.
    """
    if not isinstance(data, dict) or "tables" not in data:
        return data
    rows = [(i, room) for i, table in enumerate(data["tables"]) for room in table.get("rooms", [])]
    offset = max(0, int(args.get("offset", 0)))
    # every row that fits the reply (the loop below trims to the limit): a 13-room schedule in one call, not three
    # (live 2026-10-25, "walk me through the flooring scope": 5 rows a page, then legend lookups one code a round)
    limit = min(100, max(1, int(args.get("limit", 100))))
    source = data.get("source_identity", {}).get("source_sha256")
    continuation = {k: args[k] for k in ("sheet_id", "crop") if k in args}
    if source:
        continuation["expected_source_sha256"] = source

    def page(count):
        selected = rows[offset:offset + count]
        tables = []
        for i, table in enumerate(data["tables"]):
            rooms = [room for table_i, room in selected if i == table_i]
            if rooms:
                tables.append({**table, "table_index": i, "rooms": rooms})
        more = offset + len(selected) < len(rows)
        out = {**data, "tables": tables, "offset": offset, "total_rooms": len(rows),
               "has_more": more, "next_offset": offset + len(selected) if more else None,
               "source_note": data.get("note", ""),
               "note": f"{len(selected)} of {len(rows)} room row(s) shown from this source crop; "
                       "follow next_tool for remaining rows. Schedule membership is not measured quantity or whole-project coverage."}
        if more:
            out["next_tool"] = {"name": "read_room_finish_schedule", "args": {
                **continuation, "offset": offset + len(selected), "limit": limit}}
        return out

    count = min(limit, max(0, len(rows) - offset))
    out = page(count)
    # Leave headroom inside result_limit=16000; strings and cell boxes stay whole.
    while count and len(json.dumps(out)) > 15000:
        count -= 1
        out = page(count)
    if not count and offset < len(rows):
        out["blocked_room_offset"] = offset
        out["next_offset"] = None
        out["next_tool"] = {"name": "read_sheet_text", "args": continuation | {"sheet_id": args["sheet_id"]}}
        out["note"] = "A complete room row exceeds the model result budget. No row was skipped. Read its original source text; this census is incomplete."
        boxes = list(rows[offset][1].get("cells_norm", {}).values())
        boxes = [b for b in boxes if isinstance(b, list) and len(b) == 4]
        # read_sheet_text does not accept the schedule's version argument.
        out["next_tool"]["args"].pop("expected_source_sha256", None)
        if boxes:
            out["next_tool"]["args"]["crop"] = dict(zip(("x0", "y0", "x1", "y1"),
                (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))))
    return out


PROJECT_MODEL_BUDGET = 15000


def _short(value, chars: int = 200):
    if isinstance(value, str) and len(value) > chars:
        return value[:chars] + "…"
    return value


def _view_project_model(data: Any, args: dict) -> Any:
    """get_project_model as the model needs it. Small projects pass through whole. A large one keeps every finish tag
    and every neutral scope row with its typed measurements (value, unit, state, usability, verification) but drops
    long evidence/spec text and per-page reading rows, which made the generic limiter keep 8 rows of each list and
    hide the rest (with no way to page this tool). rev always survives; read_project_records pages the full records."""
    if not isinstance(data, dict) or len(json.dumps(data, default=str)) <= PROJECT_MODEL_BUDGET:
        return data
    out = dict(data)
    tags = data.get("tags")
    if isinstance(tags, list):
        out["tags"] = [{**{k: (len(v) if isinstance(v, list) else _short(v, 160)) for k, v in t.items()
                           if not isinstance(v, dict)},
                        # the canvas join's counts survive: reviewed and pencil shapes apart (review 2026-12-03)
                        **({"canvas": {k: t["canvas"].get(k) for k in ("shape_count", "pencil_shape_count", "room_count")}}
                           if isinstance(t.get("canvas"), dict) else {})}
                       if isinstance(t, dict) else t for t in tags]
    reading = data.get("document_reading")
    if isinstance(reading, dict) and isinstance(reading.get("pages"), list):
        by: dict = {}
        for row in reading["pages"]:
            by[str((row or {}).get("status"))] = by.get(str((row or {}).get("status")), 0) + 1
        out["document_reading"] = {"pages_by_status": by, "note": reading.get("note", "")}
    scope = data.get("neutral_scope")
    if isinstance(scope, dict) and isinstance(scope.get("scopes"), list):
        keep_m = ("dimension", "field", "value", "unit", "basis", "state", "usable", "reason", "verification")
        rows = []
        for row in scope["scopes"]:
            if not isinstance(row, dict):
                continue
            compact = {k: _short(v) for k, v in row.items() if not isinstance(v, (list, dict))}
            if isinstance(row.get("measurements"), list):
                compact["measurements"] = [{k: _short(m[k]) for k in keep_m if k in m}
                                           for m in row["measurements"] if isinstance(m, dict)]
            for k, v in row.items():
                if isinstance(v, list) and k != "measurements":
                    compact[k + "_count"] = len(v)
            rows.append(compact)
        out["neutral_scope"] = {**{k: v for k, v in scope.items() if k != "scopes" and not isinstance(v, (list, dict))},
                                "scopes": rows, "scopes_note": "Evidence text, parameters and spec excerpts omitted from "
                                "this view; read_project_records(section) pages the full saved records."}
    out["view"] = "compact project model"
    return out


PLAN_INDEX_BUDGET = 14500


def _view_plan_index(data: Any, args: dict) -> Any:
    """The plan index as one compact row per sheet, paged: a per-sheet reading-diagnostics block (kept only when a
    reader failed on that page) made 50 sheets overflow to an 8-sheet sample that looked complete."""
    if not isinstance(data, dict) or not isinstance(data.get("sheets"), list):
        return data
    import sheet_order
    order = args.get("order") if args.get("order") in sheet_order.ORDERS else "sheet_number"
    rows = []
    for s in sheet_order.order_rows([s for s in data["sheets"] if isinstance(s, dict)], lambda s: s.get("sheet_no"), order):
        row = {k: s[k] for k in ("sheet_id", "sheet_no", "title", "page_index", "has_text", "superseded_by") if k in s}
        if s.get("discipline"):
            row["discipline"] = s["discipline"]
        note = (s.get("identity") or {}).get("note")
        if note and s.get("sheet_no"):
            # a number the drawing index gave the page (its printed number was not read): said with the number
            row["identity"] = note + ("; read as " + repr(s["sheet_no_read"] or "no number") if "sheet_no_read" in s else "") \
                + ("; title read as " + repr(s["title_read"]) if s.get("title_read") else "")
        scale = s.get("scale")
        if isinstance(scale, dict):
            label = str(scale.get("label") or "")
            row["scale"] = label + (" (several scales on the sheet)" if scale.get("multi") else "") if label or scale.get("multi") else ""
        elif scale:
            row["scale"] = scale
        if s.get("shx_labels"):
            row["shx_labels"] = s["shx_labels"]
        failed = [e for e in (s.get("reading") or {}).get("engines", []) if isinstance(e, dict) and e.get("status") in ("failed", "partial")]
        if failed:
            row["reading_failures"] = [{k: e[k] for k in ("engine", "status", "reason") if k in e} for e in failed][:4]
        rows.append(row)
    offset = max(0, int(args.get("offset") or 0))
    limit = min(200, max(1, int(args.get("limit") or 120)))
    out = {k: v for k, v in data.items() if k != "sheets"}
    page = rows[offset:offset + limit]
    while page and len(json.dumps({**out, "sheets": page}, default=str)) > PLAN_INDEX_BUDGET:
        page = page[:max(1, len(page) * 3 // 4)] if len(page) > 1 else []
    more = offset + len(page) < len(rows)
    out.update(sheets=page, sheets_total=len(rows), offset=offset, has_more=more,
               next_offset=offset + len(page) if more else None, order=order)
    if more:
        out["next_tool"] = {"name": "get_plan_index", "args": {"offset": offset + len(page), "limit": limit,
                                                               **({"order": order} if order != "sheet_number" else {})}}
    return out


ROOM_CENSUS_BUDGET = 14500


def _view_room_census(data: Any, args: dict) -> Any:
    """reconcile_rooms as a ROOM -> FINISH census: one line per resolved room with the schedule code for each surface
    (and the product the schedule names), so a whole floor's rooms map to conditions in one call. The JSON per room
    (a cited cell box per surface) cut a 40-room result to an 8-room sample; the cells stay with query_table
    (row_key = the room number) when a value must be quoted with its cited cell."""
    if not isinstance(data, dict) or not isinstance(data.get("resolved"), list):
        return data
    surfaces: list[str] = []
    for room in data["resolved"]:
        for f in room.get("finishes") or []:
            name = str(f.get("surface") or "").upper()
            if name and name not in surfaces:
                surfaces.append(name)
    surfaces = surfaces[:8]

    def cell(v):
        return str(v or "").replace("|", "/").replace("\n", " ")

    rows = []
    for room in data["resolved"]:
        codes = {str(f.get("surface") or "").upper(): cell(f.get("code")) + (f" ({cell(f.get('product'))[:40]})" if f.get("product") else "")
                 for f in room.get("finishes") or []}
        box = room.get("bbox_norm") or []
        rows.append("|".join([cell(room.get("room")), cell(room.get("name"))[:40], cell(room.get("sheet_id")),
                              cell(room.get("status")), *(codes.get(name, "") for name in surfaces),
                              ",".join(str(v) for v in box)]))
    offset = max(0, int(args.get("offset") or 0))
    head = {k: v for k, v in data.items() if k not in ("resolved",)}
    head["typical"] = [{k: t[k] for k in ("room", "name", "sheet_id", "typical_row") if k in t}
                       for t in data.get("typical") or [] if isinstance(t, dict)][:80]
    head["unmatched"] = [{k: t[k] for k in ("room", "name", "sheet_id", "reason") if k in t}
                         for t in data.get("unmatched") or [] if isinstance(t, dict)][:80]
    head["not_drawn"] = [cell(t.get("room")) for t in data.get("not_drawn") or []][:120]
    page = rows[offset:]
    while page and len(json.dumps({**head, "census": page})) > ROOM_CENSUS_BUDGET:
        page = page[:max(1, len(page) * 3 // 4)] if len(page) > 1 else []
    more = offset + len(page) < len(rows)
    head.update(census={"columns": "room|name|sheet_id|status|" + "|".join(surfaces) + "|tag_box_norm", "rows": page},
                resolved_total=len(rows), offset=offset, has_more=more, next_offset=offset + len(page) if more else None,
                census_note="Codes are read from the schedule cells; quote a value with its cited cell via query_table "
                            "(row_key = room number). Expand abbreviations only from a legend.")
    if more:
        head["next_tool"] = {"name": "reconcile_rooms", "args": {**{k: args[k] for k in ("sheet_ids", "max_sheets") if k in args},
                                                                   "offset": offset + len(page)}}
    return head


PLAN_SEARCH_BUDGET = 11000


def _view_plan_search(data: Any, args: dict) -> Any:
    """search_drawings with the per-sheet distribution kept whole (sheet, number, title, hit count) and the hits
    sampled evenly across sheets when they overflow: "which sheets show CPT-2, and how often" survives a large set."""
    if (not isinstance(data, dict) or not isinstance(data.get("hits"), list) or data.get("indexed_rows")
            or len(json.dumps(data, default=str)) <= PLAN_SEARCH_BUDGET):
        return data
    out = dict(data)
    out["sheets"] = [{k: r[k] for k in ("sheet_id", "sheet_no", "title", "count", "shown", "superseded_by") if k in r}
                     for r in data.get("sheets") or [] if isinstance(r, dict)][:150]
    per: dict = {}
    for hit in data["hits"]:
        per.setdefault(hit.get("sheet_id") if isinstance(hit, dict) else None, []).append(hit)
    take = 3
    while True:
        hits = [h for rows in per.values() for h in rows[:take]]
        out.update(hits=hits, hits_shown=len(hits), hits_total=len(data["hits"]),
                   hits_note="Hits sampled evenly per sheet (sheets lists every sheet's count). Narrow q or search one sheet "
                             "with find_text for every occurrence there.")
        if take == 1 or len(json.dumps(out, default=str)) <= PLAN_SEARCH_BUDGET:
            break
        take -= 1
    if len(json.dumps(out, default=str)) > PLAN_SEARCH_BUDGET:
        out["hits"] = out["hits"][:40]
        out["hits_shown"] = len(out["hits"])
    return out


# what compare_sheets leaves out of each region: the hull polygon and the canvas-px box (bounds_norm says the same box),
# and the ink the carry reads (never sent anyway). Every other key passes through, so a field the compare adds later
# (hints, words, …) reaches the agent without a change here.
_COMPARE_REGION_DROP = ("hull", "bounds", "segments", "cells")
_COMPARE_TOP_DROP = ("segments", "_regions", "_refit", "regions", "ledger", "hits")
_COMPARE_LEDGER_SHARE = 0.35     # of _COMPARE_BUDGET: the ledger entries that touch a takeoff
_COMPARE_WORDS_SHARE = 0.1      # of _COMPARE_BUDGET: changes_in_words
_COMPARE_TEXT_CAP = 8           # text changes per region (the rest counted)
_COMPARE_LIST_CAP = 20          # any other list a region carries
_COMPARE_BUDGET = 15000         # the tool's result_limit is 16000: room for the summary


def _compare_value(v: Any, depth: int = 0) -> Any:
    """A passed-through value, bounded: long lists cut (with a count), nested canvas-px boxes and hulls dropped."""
    if isinstance(v, dict):
        return {k: _compare_value(x, depth + 1) for k, x in v.items() if k not in _COMPARE_REGION_DROP}
    if isinstance(v, list):
        return [_compare_value(x, depth + 1) for x in v[:_COMPARE_LIST_CAP]]
    if isinstance(v, str) and len(v) > 400:
        return v[:400] + "…"
    return v


def _compare_region(r: dict, text_cap: int = _COMPARE_TEXT_CAP) -> dict:
    out = {}
    for k, v in r.items():
        if k in _COMPARE_REGION_DROP:
            continue
        if k == "text_changes" and isinstance(v, list):
            out[k] = [{kk: vv for kk, vv in t.items() if kk != "bounds"} if isinstance(t, dict) else t for t in v[:text_cap]]
            if len(v) > text_cap:
                out["text_changes_omitted"] = len(v) - text_cap
        else:
            out[k] = _compare_value(v)
    return out


def _view_sheet_compare(data: Any, args: dict) -> Any:
    """compare_sheets: every region (biggest first, at most 60) with what it says changed — its text changes (capped) and
    any other field the compare gives it, without hull polygons or canvas-px boxes; both sides' sheet numbers and the
    lineage warnings; every hit; the ledger entries that touch a takeoff. An agent reports what changed on a sheet with
    no takeoff from the text changes (audit B16: a dimension 20'-0" → 26'-0" was dropped before)."""
    if not isinstance(data, dict):
        return data
    # the compare's own order (worded, uncovered changes first); a region it could not word keeps its line count as rank
    raw = list(data.get("regions") or [])
    pos = {id(r): i for i, r in enumerate(raw)}
    regions = sorted(raw, key=lambda r: (0 if (r.get("summary") or r.get("words") or r.get("text_changes") or r.get("schedule")) else 1,
                                         -int(bool(r.get("outside_cloud"))), pos[id(r)] if r.get("summary") or r.get("words")
                                         else -int(r.get("segment_count") or 0)))
    out = {k: _compare_value(v) for k, v in data.items() if k not in _COMPARE_TOP_DROP and v is not None}
    if "hits" in data:
        out["hits"] = data.get("hits")
    size = lambda v: len(json.dumps(v, default=str))   # noqa: E731
    # the ledger and the changes in words have fixed shares of the budget, so the regions shrink to what is left and
    # the answer never outgrows the budget because of them
    led = data.get("ledger")
    if isinstance(led, dict):   # which change moved which quantity (OpenTakeoff #677): the entries that touch a takeoff
        entries = [e for e in led.get("entries") or [] if e.get("lines")]
        def rows(n, lcap):
            return [{"id": e.get("id"), "kind": e.get("kind"), "status": e.get("status"),
                     "reasons": e.get("reasons"), "text_changes": e.get("text_changes"),
                     "summary": e.get("summary"),
                     "quantities": e.get("quantities"),
                     "lines": [{k: l.get(k) for k in ("shape_id", "condition", "unit", "before", "after", "delta", "state", "proposed", "fit")}
                               for l in (e.get("lines") or [])[:lcap]],
                     **({"lines_omitted": len(e.get("lines") or []) - lcap} if len(e.get("lines") or []) > lcap else {})}
                    for e in entries[:n]]
        n, lcap = min(30, len(entries)), 20
        ledger = {"measured": led.get("measured"), "pending": led.get("pending"),
                  "reconciliation": led.get("reconciliation"), "entries": rows(n, lcap)}
        while size(ledger) > _COMPARE_BUDGET * _COMPARE_LEDGER_SHARE:
            if n > 3:
                n = max(3, n * 2 // 3)
            elif lcap > 2:
                lcap = max(2, lcap // 3)
            elif n > 1:
                n = 1
            else:
                break
            ledger["entries"] = rows(n, lcap)
        if len(entries) > len(ledger["entries"]):
            ledger["entries_omitted"] = len(entries) - len(ledger["entries"])
        out["ledger"] = ledger
    worded = [r.get("summary") for r in regions if r.get("summary")][:30]
    while len(worded) > 5 and size(worded) > _COMPARE_BUDGET * _COMPARE_WORDS_SHARE:
        worded = worded[:max(5, len(worded) * 2 // 3)]
    keep_n, text_cap = 60, _COMPARE_TEXT_CAP
    while True:
        out["regions"] = [_compare_region(r, text_cap) for r in regions[:keep_n]]
        kept_words = [w for w in worded if w in {r.get("summary") for r in regions[:keep_n]}]
        if kept_words:
            out["changes_in_words"] = kept_words
        else:
            out.pop("changes_in_words", None)
        if size(out) <= _COMPARE_BUDGET or keep_n <= 10:
            break
        keep_n, text_cap = max(10, keep_n * 2 // 3), max(3, text_cap - 2)
    if len(regions) > keep_n:
        out["regions_omitted"] = len(regions) - keep_n
    texts = sum(len(r.get("text_changes") or []) for r in regions)
    names = data.get("sheets") or {}
    a = (names.get("base") or {}).get("sheet_no") or data.get("base")
    b = (names.get("incoming") or {}).get("sheet_no") or data.get("incoming")
    sched = int((data.get("stats") or {}).get("schedule_changes") or 0)
    out["summary"] = (f"{a} → {b}: {len(regions)} changed region(s), {texts} text change(s)"
                      + (f", {sched} schedule row change(s)" if sched else "")
                      + f"; {len(data.get('hits') or [])} of "
                      f"{data.get('shapes_on_base', 0)} takeoff shape(s) on {data.get('base')} cross changed linework"
                      + (f". WARNING: {'; '.join(w.get('message', '') for w in data.get('warnings') or [] if isinstance(w, dict))}"
                         if data.get("warnings") else "")
                      + (f". ALIGNMENT: {(data.get('alignment') or {}).get('warning')}" if (data.get("alignment") or {}).get("warning") else ""))
    return out


_VIEWS = {"room_finish_schedule": _view_room_finish_schedule, "project_model": _view_project_model, "plan_index": _view_plan_index,
          "plan_search": _view_plan_search,
          "room_census": _view_room_census,
          "price_edit": _view_price_edit, "rfq_drafts": _view_rfq_drafts, "projects": _view_projects, "library": _view_library, "template_applied": _view_template_applied,
          "annotations": _view_annotations, "sheet_vectors": _view_sheet_vectors, "sheet_compare": _view_sheet_compare, "floor_model_status": _view_floor_model_status,
          "annotations_list": _view_annotations_list, "estimate_lines": _view_estimate_lines,
          "priced_summary": _view_priced_summary, "estimate_write": _view_estimate_write}


# ── the executor ─────────────────────────────────────────────────────────────

def _loopback(name: str, method: str, path: str, base_url: str, token: str, *, params: dict | None = None,
              body: dict | None = None, files: list | None = None, timeout: float = API_TIMEOUT_S,
              headers: dict | None = None):
    """One authenticated request to THIS backend. Returns the httpx response for a
    2xx/3xx; raises ToolError (with the status line the model reads) otherwise — or
    ModelConflict for an estimate write the backend refused as stale (409), whose
    structured detail the caller hands to the model intact."""
    import httpx

    budget = current_budget()
    if budget is not None:
        try:
            timeout = budget.begin_operation(timeout)
        except BudgetExceeded as e:
            raise ToolError(f"{name}: {e}; earlier effects in this composite call may have completed") from e
    headers = {**(headers or {}), AGENT_TOKEN_HEADER: token or getattr(config, "AGENT_TOKEN", "")}
    approval = MODEL_APPROVAL.get()
    if isinstance(approval, dict):   # the person's OK for paid models this turn reaches the routes that run one
        headers.setdefault("X-OTP-Model-Ok", "1" if approval.get("approved") else "0")
        headers.setdefault("X-OTP-Model-Auto-Usd", str(float(approval.get("auto_usd") or 0)))
    if method == "POST" and path.endswith("/canvas/agent-shapes"):
        headers.setdefault("X-Agent-Operation-ID", uuid.uuid4().hex)
    if method in ("POST", "PATCH", "DELETE"):
        # Phase 5: every agent write carries its own operation receipt id, so a lost response replays instead of re-applying.
        headers.setdefault("X-OTP-Client-Op-Id", str(uuid.uuid4()))
    if method == "POST" and path.endswith("/canvas/agent-candidates/propose") and body:
        from agent_runtime.receipts import digest
        payload = {"candidate_ids": sorted(body["candidate_ids"]), "condition_id": body["condition_id"]}
        headers.setdefault("X-Agent-Operation-ID", body.get("operation_id") or "candop_" + digest(payload)[:48])
    started = time.monotonic()
    try:
        from agent_runtime.transport import client_factory
        factory = client_factory() or httpx.Client
        with factory(timeout=timeout, follow_redirects=False) as client:
            for attempt in range(ADMISSION_RETRIES + 1):
                resp = client.request(method, base_url + path, params=params or None,
                                      json=body if files is None else None, files=files, headers=headers)
                # The control-plane gateway admits a few calls per company at once and refuses the rest with 429
                # too_many_requests before the workspace sees them (live 2026-11-01, Kamai sheet 01: 22 of 25 Decisions
                # "not saved"). Nothing ran, so the same request is sent again after its Retry-After.
                if resp.status_code != 429 or attempt == ADMISSION_RETRIES or time.monotonic() - started > timeout:
                    break
                try:
                    wait = min(10.0, max(0.5, float(resp.headers.get("Retry-After") or 2)))
                except ValueError:
                    wait = 2.0
                time.sleep(wait)
    except httpx.TimeoutException:
        if method in ("GET", "HEAD"):
            recovery = "the read timed out; retry with a tighter crop or lower px"
        elif "/canvas/agent-candidates/analyze/" in path:
            recovery = ("read-only candidate analysis timed out; no takeoff placements were requested. "
                        "Use a smaller region or simpler matching options; do not repeat identical input")
        elif headers.get("X-Agent-Operation-ID"):
            recovery = (f"outcome unknown; operation_id={headers['X-Agent-Operation-ID']}; read get_agent_operation first. "
                        "Retry only the identical request with this same operation ID; never generate a new ID to retry")
        else:
            recovery = "outcome unknown; earlier effects may have committed. Verify current state before retrying any write"
        # the real wait, not the nominal limit (eval 2026-10-20, Delta: a derive_base that ran 149 s, and reads behind it,
        # all said "within 30s"); the server may still be working on a write
        waited = time.monotonic() - started
        raise ToolError(f"{name}: the backend did not answer after {waited:.0f}s (this call's limit was {timeout:.0f}s; "
                        f"the server may still be working on it) — {recovery}")
    except httpx.HTTPError as e:  # noqa: BLE001
        recovery = "read may be retried" if method in ("GET", "HEAD") else "outcome unknown; verify committed state before retrying a write"
        if headers.get("X-Agent-Operation-ID"):
            recovery += f"; operation_id={headers['X-Agent-Operation-ID']} (get_agent_operation)"
        raise ToolError(f"{name}: backend connection failed ({type(e).__name__}); {recovery}")
    if resp.status_code >= 400:
        detail: Any = resp.text
        try:
            detail = resp.json().get("detail", detail)
        except Exception:  # noqa: BLE001 — a non-JSON error body is still the message
            pass
        if resp.status_code == 409 and isinstance(detail, dict) and detail.get("error") in ("field_conflict", "stale_model_rev"):
            raise ModelConflict({"status": 409, "detail": detail, "message": conflict_message(detail)})
        if isinstance(detail, dict) and detail.get("code") == "approval_required":
            raise ApprovalRequired(detail)
        code, sheets = (detail.get("code"), detail.get("sheets")) if isinstance(detail, dict) else (None, None)
        if isinstance(detail, dict):
            detail = detail.get("message") or json.dumps(detail)
        if resp.status_code == 409:
            # A 409 is an answer: the server refused this write and said why. The chat told a person "the server never
            # answered either time" over two 409s (live 2026-11-05, Coffee Shop derive-base): say it was refused, and why.
            detail = (f"the server answered and refused it (409 Conflict): {detail}. Nothing was written. Tell the person "
                      "this reason in plain words; never say the server did not answer")
        error = ToolError(f"{name}: {resp.status_code} {method} {path} — {detail}"[:1000])
        # the loop remembers a floor-lock refusal for the rest of the turn (assistant._LockMemory)
        error.code, error.sheets = code, (sheets if isinstance(sheets, list) else None)
        raise error
    return resp


def conflict_message(detail: dict) -> str:
    """What the model is told when an estimate write comes back 409. Nothing was written;
    it must re-read before anything else, and it never retries on its own."""
    seen, now = detail.get("base_rev"), detail.get("current_rev")
    if detail.get("error") == "field_conflict":
        return (f"The estimate changed since you read it (you read revision {seen}; it is now {now}) and "
                "someone changed a value you are writing. Nothing was written. Re-read the estimate, show the "
                "person both values and who changed it, and do not retry automatically: retry only with the "
                "value they choose.")
    return (f"The estimate changed since you read it (you read revision {seen}; it is now {now}). Nothing was "
            "written. Re-read the estimate and tell the person what changed; do not retry automatically: retry "
            "only if the request still holds on the current estimate.")


# The estimate reads an agent bases a change on. Each answers with the revision it read
# (``rev``); the session keeps it, and an estimate write is sent with THAT revision, never
# with whatever the estimate happens to be at the moment of writing (which would wave
# through any change a person made after the agent looked).
_ESTIMATE_READS = frozenset({"/model-records", "/model", "/rfis", "/cross-reference", "/alternates", "/questions", "/scope/duplicates"})
_ESTIMATE_POST_READS = frozenset({"/priced-estimate", "/estimate-template/preview"})
ESTIMATE_READ_TOOLS = ("read_project_records", "get_project_model", "list_rfis", "list_alternates", "list_decisions",
                       "estimate_summary", "scope_duplicates", "preview_estimate_template")


def _estimate_read(method: str, path: str) -> bool:
    route = "/" + path.split("/api/projects/", 1)[-1].partition("/")[2]
    return (method == "GET" and route in _ESTIMATE_READS) or (method == "POST" and route in _ESTIMATE_POST_READS)


def _own_revisions(resp, project_id: str) -> set[int]:
    """The revisions THIS request saved (the X-Model-Revs header main.py sets)."""
    revs = set()
    for item in (resp.headers.get("x-model-revs") or "").split(","):
        pid, _, rev = item.rpartition(":")
        if pid == project_id and rev.isdigit():
            revs.add(int(rev))
    return revs


# An estimate write that only APPENDS a record (a question raised with option A carried) cannot overwrite what someone
# else changed, so the server reads the current revision for it instead of refusing (open-model eval: 28 of
# raise_decision's 60 failures in v3, 4 of 24 pilot failures in v4). Every other estimate write keeps the contract: the
# model's own read (tests/test_agent_model_revision.py).
# Sending the accepted takeoff and rebuilding the lines from it recompute the estimate from the canvas (the canvas's own
# Send to estimate), they overwrite no value a person typed: a tester's sandbox 2026-10-22, every estimate turn spent a
# round on "not sent ... Read the estimate first" before its first send.
SELF_READ_WRITES = frozenset({"raise_decision", "send_takeoff_to_estimate", "build_estimate",
                              # one additive, de-duplicated terms line (live UI run 2026-10-25: the refused first call
                              # cost two rounds before "moisture testing" landed)
                              "add_bid_terms"})


def _read_revision(project_id: str, base_url: str, token: str, revisions: dict) -> int | None:
    """The estimate's current revision, recorded as this turn's read; None when it cannot be read."""
    try:
        resp = _loopback("get_project_model", "GET", f"/api/projects/{quote(project_id, safe='')}/cross-reference",
                         base_url, token)
        rev = (_json_of(resp) or {}).get("rev")
    except ToolError:
        return None
    if type(rev) is int:
        revisions[project_id] = rev
        return rev
    return None


def _open_refused_sheets(name: str, refused: ToolError, project_id: str, base_url: str, token: str) -> bool:
    """A write refused because its sheet is not in this run ("Open each sheet ... with open_sheet, then retry") is
    retried once after opening those sheets, the call the refusal names. a tester's sandbox 2026-10-22: DeepSeek sent
    derive_base four times with the identical refusal before it opened the sheet, then derive_base and
    derive_transitions four more times each. Opening a sheet is the assistant's own read (open_sheet); the floor lock
    on the person's picked sheets is a different refusal and is never opened around."""
    sheets = getattr(refused, "sheets", None)
    if name == "open_sheet" or getattr(refused, "code", None) not in ("sheets_not_picked", "sheet_not_picked") or not sheets:
        return False
    try:
        for sheet in sheets[:6]:
            _loopback("open_sheet", "POST", f"/api/projects/{quote(project_id, safe='')}/canvas/agent-open-sheet",
                      base_url, token, body={"sheet_id": str(sheet)})
    except ToolError:
        return False
    return True


def _not_read(name: str) -> ToolError:
    # name the ONE call to make (FLOOR demo 2026-11-21 item 7: the list of eight read tools left the agent guessing;
    # it got through with an unrelated list_rfis); any of ESTIMATE_READ_TOOLS still counts as the read
    return ToolError(f"{name}: not sent — it changes the estimate, and estimate changes are checked against the "
                     f"revision you last read in this turn. Read the estimate first: call estimate_summary, then call "
                     f"{name} again.")


def _json_of(resp) -> Any:
    try:
        return resp.json() if resp.content else None
    except Exception:  # noqa: BLE001
        return {"raw": resp.text[:2000]}


def _is_room_finish_match(match):
    """A printed room matrix may carry a generic finish classification."""
    if match.get('kind') == 'room-finish':
        return True
    headers = {re.sub(r'[^A-Z0-9]', '', str(header).upper()) for header in match.get('headers', [])}
    return (bool(headers & {'ROOM', 'ROOMNO', 'ROOMNUMBER', 'ROOMNAME', 'NUMBER', 'NAME'})
            and any(header in {'BASE', 'BASEFINISH', 'BASEMATERIAL'} or header.startswith('BASEBASE') for header in headers)
            and any(header == 'FLOOR' or 'FLOORFINISH' in header or header.startswith('FLOORING') for header in headers))


_READ_NOTE_TOOLS = frozenset({"floor_takeoff", "wall_finish_takeoff", "count_takeoff", "trade_takeoff", "derive_base", "derive_transitions"})


SLOW_TOOL_S = 60.0       # a tool whose own timeout is this long does real work (a whole sheet's devices, framing, doors)
SLOW_TOOL_NEED_S = 45.0  # ...and is not started with less of the turn left than this: it would time out half done
_OWN_WAIT = frozenset({"floor_takeoff", "floor_model_status", "floor_model_start"})   # these bound their own wait


# Background jobs the server collects for the model on the stream route: a "running" answer is called again inside the
# same tool call instead of costing the model a round per poll (2026-10-22 audit: "Count the receptacles and switches"
# was 4 electrical_takeoff calls and 113 s, 8 s of it model time; that tool is gone since 2026-10-29).
SERVER_COLLECTED = frozenset({"floor_takeoff"})


@contextmanager
def _floor_wait_free(name: str):
    """On the stream route, floor_takeoff's wait for the floor model spends none of the segment's tool time: the segment
    clock stops for the call (long enough for every collect call, FLOOR_STREAM_WAIT_S), then resumes with what it had."""
    budget = current_budget()
    if name not in SERVER_COLLECTED or budget is None or not budget.streamed:
        yield
        return
    left = budget.remaining()
    wait = FLOOR_STREAM_WAIT_S
    budget.floor_until = budget.clock() + wait
    budget.deadline = budget.clock() + max(left, wait + FLOOR_STREAM_AFTER_S + 60.0)
    try:
        yield
    finally:
        budget.floor_until = 0.0
        budget.deadline = budget.clock() + left


def _floor_still_running(name: str, resp) -> bool:
    """floor_takeoff answered "running" on the stream route, the turn is not stopped and FLOOR_STREAM_WAIT_S is not spent:
    collect the same job again."""
    budget = current_budget()
    if name not in SERVER_COLLECTED or budget is None or not budget.streamed or budget.stopped() \
            or budget.clock() >= getattr(budget, "floor_until", 0.0):
        return False
    try:
        return (resp.json() or {}).get("status") == "running"
    except ValueError:
        return False


def _defer_if_too_late(name: str, timeout: float) -> None:
    """Live 2026-10-19, Restaurant: electrical_takeoff started with 13 s of the turn left, timed out ("outcome
    unknown") and showed the person a red step; the same call ran clean next round. A slow tool that cannot finish in the
    turn is deferred (shown as not run, never red) and the model is told to leave it for the person's next message."""
    from agent_runtime.budget import BudgetDeferred
    budget = current_budget()
    if budget is None or name in _OWN_WAIT or timeout < SLOW_TOOL_S:
        return
    left = budget.remaining()
    if left < min(timeout, SLOW_TOOL_NEED_S):
        # End this time segment now: the turn's loop starts a fresh one (CONTINUATION_SEGMENTS) and the tool runs there,
        # in the same turn (live 2026-10-19, Bank general takeoff: drywall and ceilings deferred with 13 s left
        # and the reply asked the person to say "continue").
        budget.deadline = budget.clock()
        budget.deferred_tool = name
        raise BudgetDeferred(f"only {left:.0f}s of this time segment left and {name} can take up to {timeout:.0f}s, so it "
                             "did not start. A fresh time budget starts with your next round: call it again then, with the "
                             "same arguments. Only if this turn has no budget left, say it runs on the person's next message.")


def _clamp_limits(schema: dict, args):
    """A page size (``limit``) over its maximum is clamped to it instead of refusing the call (live 2026-10-19:
    read_project_records "limit: does not satisfy maximum" was a red step for a page size the tool could simply cap).
    Other bounds (max_rooms ...) are contract and still refuse (test_agent_contract_validation)."""
    if not isinstance(args, dict):
        return args
    out = dict(args)
    for key, prop in ((schema or {}).get("properties") or {}).items():
        if key == "limit" and prop.get("type") == "integer" and isinstance(out.get(key), int) \
                and isinstance(prop.get("maximum"), int) and out[key] > prop["maximum"]:
            out[key] = prop["maximum"]
    return out


_MORE_QUOTE_KEYS = ("verified_quote", "context_clause_ids", "context_clause_count", "required_context_omitted",
                    "context_clauses_complete", "referenced_sections_not_fully_read")


# The previous agent reads seeded results for the turn from here (assistant._claim_evidence); nothing sets it in the app.
V2_HOOK: ContextVar = ContextVar("agent_v2_tool_hook", default=None)
# the turn's approval of paid model reads, set by the agent's registry around each tool call (never a tool argument):
# {"approved": the person approved model costs this turn, "auto_usd": the owner's per-call auto-approve amount}
MODEL_APPROVAL: ContextVar = ContextVar("model_approval", default=None)


def run_tool(project_id: str, name: str, args: dict | None, base_url: str, token: str = "",
             attachments: list[dict] | None = None, revisions: dict | None = None) -> dict:
    return run_tool_v1(project_id, name, args, base_url, token, attachments=attachments, revisions=revisions)


# The one-call trade tools and the schedule readers run without the Plan Indexer on the free readers (owner 2026-12-03:
# "the Plan Indexer is the upgrade, not the gate"). Each reply names the reader that produced it; a free one comes with
# a line on what the Plan Indexer would add. tool -> (free reader, what it read)
FREE_READER_TOOLS = {
    "doors_windows_takeoff": ("free_text_layer", "Door and window schedules and their tags read from the sheets' own "
                                                 "text layer."),
    "count_takeoff": ("free_text_layer", "Tags read as whole words on the sheet's own text layer; marks drawn as "
                                         "linework (SHX) or on a scan are not read."),
    "trade_takeoff": ("free_text_layer", "The trade's schedules and tags read from the sheets' own text layer."),
    "painter_trim_takeoff": ("free_text_layer", "Door and window schedules and door tags read from the sheets' own "
                                                "text layer."),
    "plan_finishes": ("free_text_layer", "Finish codes read from the sheets' own text layer."),
    "wall_finish_takeoff": ("free_text_layer", "Room finish schedule rows read from the sheets' own text layer; the "
                                               "rooms are the shapes on the canvas."),
    "ceiling_takeoff": ("free_text_layer", "Ceiling types and heights read from the sheets' own text layer; the rooms "
                                           "are the shapes on the canvas."),
    "query_table": ("free_text_layer", "Schedules read from the sheets' own text layer."),
    "find_schedule": ("free_text_layer", "Schedules read from the sheets' own text layer."),
    "read_room_finish_schedule": ("free_text_layer", "Read from the sheet's own text layer."),
    "schedule_plan_match": ("free_text_layer", "Schedules and tags read from the sheets' own text layer."),
    "lookup_mark": ("free_text_layer", ""), "schedule_facts": ("free_text_layer", ""),
    "sheet_facts": ("free_text_layer", ""), "room_facts": ("free_text_layer", ""),
    "roof_takeoff": ("free_linework", "Roof outlines and slopes read from the sheet's linework and printed notes."),
    "list_systems": ("free_linework", "Networks read from the sheet's linework; system hints from its text layer."),
}
_RECORD_TOOLS = frozenset({"lookup_mark", "schedule_facts", "sheet_facts", "room_facts"})


def _with_reader(project_id: str, name: str, body: dict) -> dict:
    """The reply with "reader" (and, when free, "reader_note") first. A reply that already names its reader keeps it."""
    free, what = FREE_READER_TOOLS[name]
    if body.get("reader"):
        reader = body["reader"]
    elif name in _RECORD_TOOLS:
        reader = "plan_indexer"        # a record answer: the free path names itself (free_reading.record_answer)
    else:
        try:
            import served_reading
            reader = served_reading.reader_for(project_id, free)
        except Exception:  # noqa: BLE001 - unknown: say nothing rather than guess
            return body
    head = {"reader": reader}
    if reader != "plan_indexer" and not body.get("reader_note"):
        from free_reading import INDEXER_ADDS
        head["reader_note"] = (what + " " if what else "") + INDEXER_ADDS
    return {**head, **{k: v for k, v in body.items() if k not in head}}


def confirm_first_refusal(name: str, args) -> str | None:
    """Why a confirm-first tool (``require``) must not run yet, or None. Checked before anything else, also before
    schema validation (agent_core.registry): a missing flag must read "ask the person first", never as a schema error an
    agent fixes by setting the flag itself."""
    spec = BY_NAME.get(name) or {}
    if spec.get("require") and (not isinstance(args, dict) or args.get(spec["require"]) is not True):
        return (f"{name}: not run — it changes the project, so ask the person first (say in plain words "
                f"what will change), then call again with {spec['require']}:true once they say yes")
    return None


def run_tool_v1(project_id: str, name: str, args: dict | None, base_url: str, token: str = "",
                attachments: list[dict] | None = None, revisions: dict | None = None) -> dict:
    """Validate before every handler, HTTP call and successful result delivery."""
    spec = BY_NAME.get(name)
    if spec is None:
        raise ToolError(f"unknown tool {name!r}")
    if name in GATED_TOOLS and gate_up():
        raise ToolError(GATE_MESSAGE)
    refusal = confirm_first_refusal(name, args)
    if refusal:
        raise ToolError(refusal)
    args = _clamp_limits(spec["input_schema"], args)
    if name == "quote_spec_clause" and isinstance(args, dict):
        # a quote and its fixed provenance cannot shrink: a budget the model picked below what it needs only failed the
        # call and cost a round to retry the same quote (held-out set 5, 2026-10-26: five of ten quotes refused); the
        # endpoint's own ceiling (12000) applies
        args = {k: v for k, v in args.items() if k != "budget"}
        _source_spacing(project_id, args)
    try:
        arguments = validate_arguments(spec["input_schema"], args)
    except ContractViolation as e:
        raise ToolError(f"{name}: invalid {e}") from e
    more = arguments.pop("more", None) if name == "quote_spec_clause" else None
    if project_id and isinstance(arguments, dict):
        _canvas_sheet_keys(project_id, arguments)
        _sheet_refs(project_id, arguments)
    result = _run_tool(project_id, name, arguments, base_url, token,
                       attachments=attachments, revisions=revisions)
    if more and isinstance(result.get("json"), dict):
        # the same verification per extra quote, same source and generation; each answers on its own (one refused quote
        # does not fail the others)
        shared = {k: arguments[k] for k in ("source_sha256", "generation_id")}
        seen = {c.get("clause_id") for c in result["json"].get("context_clauses") or [] if isinstance(c, dict)}
        extra = []
        for item in more:
            one = _run_tool(project_id, name, {**shared, **item}, base_url, token, attachments=attachments, revisions=revisions)
            body = one.get("json")
            if one.get("is_error") or not isinstance(body, dict):
                extra.append({"error": body, "clause_id": item["clause_id"]})
                continue
            # the source, coverage and method fields repeat the first quote's; a governing clause shown once is not shown again
            context = [c for c in body.get("context_clauses") or [] if isinstance(c, dict) and c.get("clause_id") not in seen]
            seen.update(c.get("clause_id") for c in context)
            extra.append({k: body[k] for k in _MORE_QUOTE_KEYS if k in body} | ({"context_clauses": context} if context else {}))
        result = {**result, "json": {**result["json"], "more_quotes": extra}}
    try:
        validate_result(result)
        if not result.get("is_error"):
            validate_domain(name, result["json"])
    except ContractViolation as e:
        raise ToolError(f"{name}: invalid backend {e}; execution may have completed, do not retry a write blindly") from e
    if name in _READ_NOTE_TOOLS and not result.get("is_error") and isinstance(result.get("json"), dict):
        import takeoff_read
        import store
        # what the server read, so the model does not re-read it (takeoff_read.py)
        read = takeoff_read.note(store.PROJECTS_DIR / project_id, name, arguments, result["json"])
        if read:
            result["json"] = {"read": read, **takeoff_read.soften(name, result["json"])}
    if name == "query_table" and not result.get("is_error") and isinstance(result.get("json"), dict):
        _two_sided_rows(result["json"])
    if name in FREE_READER_TOOLS and project_id and not result.get("is_error") and isinstance(result.get("json"), dict):
        result["json"] = _with_reader(project_id, name, result["json"])
    if project_id and not result.get("is_error") and isinstance(result.get("json"), (dict, list)):
        try:
            # every sheet the result names, by the record's resolved identity (a page whose number the reader missed
            # carries the number the drawing index gives it, said so in sheet_label)
            from project_record import api as record_api
            record_api.relabel(project_id, result["json"])
        except Exception:   # noqa: BLE001 - the result stands with the reader's own labels
            pass
    if name in _ROOM_NUMBER_TOOLS and not result.get("is_error") and isinstance(result.get("json"), dict):
        try:
            import room_numbers
            import store
            plans = room_numbers.plan_rooms(store.PROJECTS_DIR / project_id)
            off = room_numbers.mismatches(json.dumps(result["json"]), *plans)
            if off:
                result["json"] = {**room_numbers.annotate(result["json"], *plans), "room_numbers_differ": off}
        except Exception:   # noqa: BLE001 - the read stands without the note
            pass
    return result


_SHEET_ARGS = ("sheet_id", "sheet", "target_sheet")
_SHEET_LIST_ARGS = ("sheet_ids", "sheets")
_PAGE_ID = re.compile(r"\.[A-Za-z0-9]{2,5}#\d+$")


def _canvas_sheet_keys(project_id: str, args: dict) -> None:
    """One key per page at the MCP/API boundary (HVAC demo 2026-11-21 item 7): "file.pdf#1" and "file.pdf" are the same
    page, but set_scale stored the scale under one spelling, measure_line asked with the other and said "no scale",
    get_sheet_vectors kept saying "not calibrated" and propose_takeoff filed shapes under the first. Every sheet
    argument (also inside shapes[] / changes[]) becomes the spelling the canvas doc already uses for that page: the
    sheet row carrying a scale first, then any sheet row, then any shape's. A page the doc does not know yet takes the
    canvas's own spelling (page 1 is the bare file name), which is what the canvas opens."""
    try:
        import main
        ann = main._read_annotations(project_id)
    except Exception:  # noqa: BLE001 - no canvas yet: the keys go as given
        return
    rows = [s for s in ann.get("sheets") or [] if isinstance(s, dict) and isinstance(s.get("sheet_id"), str)]
    order = ([s["sheet_id"] for s in rows if s.get("units_per_px")] + [s["sheet_id"] for s in rows]
             + [s.get("sheet_id") for s in ann.get("shapes") or [] if isinstance(s, dict) and isinstance(s.get("sheet_id"), str)])

    def canon(v):
        if not isinstance(v, str) or not v.strip():
            return v
        for k in order:
            if main._same_sheet(k, v):
                return k
        try:                                   # a page the doc does not know yet: the canvas's own spelling (page 1 bare)
            import page_tools
            return page_tools.sheet_key(*page_tools.parse_key(v)) if _PAGE_ID.search(v) else v
        except Exception:  # noqa: BLE001
            return v
    for k in _SHEET_ARGS:
        if k in args:
            args[k] = canon(args[k])
    for k in _SHEET_LIST_ARGS:
        if isinstance(args.get(k), list):
            args[k] = [canon(x) for x in args[k]]
    for k in ("shapes", "changes", "items"):
        if isinstance(args.get(k), list):
            for item in args[k]:
                if isinstance(item, dict) and "sheet_id" in item:
                    item["sheet_id"] = canon(item["sheet_id"])


def _sheet_refs(project_id: str, args: dict) -> None:
    """A sheet named by its number where a page id is asked ("C2.0", the number the drawing index gives page 9 of a
    file) becomes that page id (project_record.api.sheet_ref); a page id, or a value naming no single sheet, is left
    as it is."""
    try:
        from project_record import api as record_api
        if record_api.sheet_identities(project_id):
            lookup = lambda v: record_api.sheet_ref(project_id, v)  # noqa: E731
        else:
            # no project record (no Plan Indexer): the sheet numbers the open-source reader reads off each title block
            # (os_reading.sheet_numbers, free) — an agent that says "A-101" reaches the same page either way (audit
            # 2026-12-02: read_sheet_text, roof_takeoff and reconcile_rooms answered "source sheet not found")
            lookup = _os_sheet_number_lookup(project_id)
            if lookup is None:
                return
        def ref(v):
            # a canvas page id ("file.pdf#1") stays as it is: the record keys a one-page file without "#1", and that
            # key is not one the canvas routes know (export_dxf answered "unknown sheet 'file.pdf'")
            if _PAGE_ID.search(v):
                return v
            return lookup(v) or v
        for k in _SHEET_ARGS:
            v = args.get(k)
            if isinstance(v, str) and v.strip():
                args[k] = ref(v)
        for k in _SHEET_LIST_ARGS:
            v = args.get(k)
            if isinstance(v, list):
                args[k] = [ref(x) if isinstance(x, str) and x.strip() else x for x in v]
    except Exception:   # noqa: BLE001 - the arguments go as given
        pass


def _os_sheet_number_lookup(project_id: str):
    """number -> page key from the open-source title-block reads, or None when there is nothing to read. A number
    matches exactly (case-insensitive), else with spaces, dashes and dots ignored ("A101" for "A-101"); a number two
    pages share resolves to neither."""
    try:
        import os_reading
        if not os_reading.use(project_id):      # the Plan Indexer reads this project: its record answers, not this
            return None
        nums = os_reading.sheet_numbers(project_id)
    except Exception:  # noqa: BLE001 - no reads: the arguments go as given
        return None
    if not nums:
        return None
    squash = lambda t: re.sub(r"[\s.\-_]", "", str(t)).upper()  # noqa: E731
    exact: dict[str, set] = {}
    loose: dict[str, set] = {}
    for key, num in nums.items():
        exact.setdefault(str(num).strip().upper(), set()).add(key)
        loose.setdefault(squash(num), set()).add(key)

    def lookup(v: str):
        for table, k in ((exact, v.strip().upper()), (loose, squash(v))):
            hit = table.get(k)
            if hit:
                return next(iter(hit)) if len(hit) == 1 else None
        return None
    return lookup


def _source_spacing(project_id: str, args: dict) -> None:
    """A quote whose only difference from its clause is the spacing (a line break copied as a space) is replaced by the
    clause's own characters for that span, so verification still checks every character against the source (held-out
    set 41: the wall-panel clause breaks mid-sentence; both quotes were refused and the reply said nothing was found).
    Anything else, and a span that occurs more than once, is left for the endpoint to refuse."""
    sha = args.get("source_sha256")
    more = args.get("more")    # runs before validation: a wrong-typed argument is the validator's to refuse
    items = [args, *(m for m in more if isinstance(m, dict))] if isinstance(more, list) else [args]
    if not isinstance(sha, str) or not any(isinstance(i.get("quote"), str) for i in items):
        return
    try:
        from specifications import storage
        generation = storage.load(project_id, sha)
    except Exception:   # noqa: BLE001 - the endpoint answers as before
        return
    clauses = {c.id: c.text_raw for c in getattr(generation, "clauses", None) or []}
    for item in items:
        text, quote = clauses.get(item.get("clause_id")), item.get("quote")
        if not isinstance(text, str) or not isinstance(quote, str) or not quote.strip() or quote in text \
                or item.get("start_offset") is not None:
            continue
        found = list(re.finditer(r"\s+".join(map(re.escape, quote.split())), text))
        if len(found) == 1:
            item["quote"] = found[0].group(0)


_PANEL_TABLE = re.compile(r"\bPANEL|\bMCB\b|\bMLO\b|\bCKTS?\b", re.I)


def _two_sided_rows(payload: dict) -> None:
    """A two-sided panel schedule row holds two circuits: the left one is the row's number, the right one is printed in
    its last column (held-out set 24, Panel C row "5": ERV-01 on circuit 5 and "LTG INV UTILITIES 110" on circuit 6; the
    chat read the inverter as circuit 5). Each such row says which circuit each side is."""
    for match in payload.get("matches") or []:
        row = match.get("row") if isinstance(match, dict) else None
        headers = match.get("headers") if isinstance(match, dict) else None
        if not isinstance(row, dict) or not isinstance(headers, list) or len(headers) < 6:
            continue
        title = match.get("title")
        title = title.get("text") if isinstance(title, dict) else title
        if not _PANEL_TABLE.search(" ".join([str(title or ""), *map(str, headers)])):
            continue
        cells = row.get("all_cells") or row.get("cells") or {}
        text = lambda h: str((cells.get(h) or {}).get("text") or "").strip() if isinstance(cells.get(h), dict) else ""  # noqa: E731
        order = [h for h in headers if text(h)] + [h for h in cells if h not in headers and text(h)]
        if len(order) < 4 or not text(order[0]).isdigit() or not text(order[-1]).isdigit():
            continue
        left, right = int(text(order[0])), int(text(order[-1]))
        if right != left + 1:
            continue
        # each side's own cells, in printed order (held-out set 34: "what's circuit C-11 feeding" read 1800 VA, the
        # right side's load, for circuit 11's 611 VA)
        xs = [((cells.get(h) or {}).get("bbox") or [None])[0] for h in order]
        if all(isinstance(x, (int, float)) for x in xs):
            # the two load cells sit side by side in the panel's middle (Panel C: 360 VA | 648 VA); the split is between
            # them, else halfway across the row
            loads = [x for h, x in zip(order, xs) if re.fullmatch(r"[\d,.]+\s*VA", text(h), re.I)]
            loads = sorted(set(loads))
            mid = (loads[0] + loads[1]) / 2 if len(loads) == 2 else (xs[0] + xs[-1]) / 2
            left_cells = list(dict.fromkeys(text(h) for h, x in zip(order, xs) if x < mid))
            right_cells = list(dict.fromkeys(text(h) for h, x in zip(order, xs) if x >= mid))
        else:
            half = len(order) // 2
            left_cells, right_cells = [text(h) for h in order[:half]], [text(h) for h in order[half:]]
        row["circuits"] = (f"two circuits on this row. Left side, circuit {left}: {' | '.join(left_cells)}. Right side, "
                           f"circuit {right}: {' | '.join(right_cells)}. The row key is the left circuit only; each value "
                           "belongs to its own side")


# Reads whose schedule cells name rooms by number (room_numbers.py)
_ROOM_NUMBER_TOOLS = frozenset({"query_table", "find_schedule", "read_sheet_text", "search_drawings"})


def _run_tool(project_id: str, name: str, args: dict | None, base_url: str, token: str = "",
              attachments: list[dict] | None = None, revisions: dict | None = None) -> dict:
    """Run one registered tool against THIS backend over loopback.

    ``token`` is the turn token of the person who asked: the request authenticates
    as the agent principal acting for THEM, so each route applies the same
    authorization it applies to that person's own browser session. With no token
    the shared ``SPLINE_AGENT_TOKEN`` is used (the MCP-server path).

    ``attachments`` are the validated files of THIS turn's message (only
    ``add_attachments_to_project`` reads them).

    ``revisions`` is the calling session's ``{project_id: estimate revision it read}``
    (the assistant keeps one per turn). An estimate read records the revision it
    returned; an estimate write is sent with it (If-Match + base_rev) and refused here,
    unsent, when nothing was read; a successful write moves it only across the
    revisions that write itself saved, so a person's change in between still conflicts.

    Returns ``{"json": <payload>}`` for a normal tool, plus ``"image"`` for
    get_sheet_image (base64 PNG the loop turns into an image content block), plus
    ``"project_id"`` when the tool changed which project is open.
    Raises ToolError on anything the model should see and react to.
    """
    spec = BY_NAME.get(name)
    if spec is None:
        raise ToolError(f"unknown tool {name!r}")
    if not suite_allows(spec, project_id):
        raise ToolError(f"{name} is not available: the {suite_names(spec)} suite is off or not selected for this project")
    if not _service_ready(spec):
        # get_estimate_proposals and process_floor_sheet are gated by name, not by a "service" key
        service = spec.get('service') or _SERVICE_GATES.get(name, 'required')
        if service in ("floor_model", "floor model"):
            # MCP audit 2026-12-02: "floor_model service not set up" named no way forward
            raise ToolError(f"{name} needs the floor model, a Kentucky AI drawing model this app is not connected to. Without "
                            "it, take off floors by hand: measure_polygon around each room (the wall faces get_sheet_vectors reads)")
        raise ToolError(f"{name} is not available: the {service} service is not set up on this workspace")
    if spec.get("scoped", True) and not project_id:
        raise ToolError(f"{name} needs an open project — none is open in this conversation")
    args = dict(args or {})
    if spec.get("require") and args.get(spec["require"]) is not True:
        raise ToolError(f"{name}: not run — it changes the project, so ask the person first (say in plain words "
                        f"what will change), then call again with {spec['require']}:true once they say yes")
    handler = _HANDLERS.get(spec.get("handler") or "")
    if handler is not None:
        return handler(project_id, args, base_url, token, attachments or [])
    path, params, body = _build(spec, project_id, args)

    kind = spec["kind"]
    # a registry entry may carry its own client timeout (the trace/detect pair:
    # their endpoints drive a node engine and legitimately outrun the 30s API
    # default — but every figure here must keep the WHOLE chat request under
    # the ~100s Cloudflare ceiling)
    timeout = (spec.get("timeout")
               or (IMAGE_TIMEOUT_S if kind == "image" else DOC_TIMEOUT_S if kind == "binary" else API_TIMEOUT_S))
    if kind in ("pencil", "write") and spec.get("timeout"):
        # only a tool that declares its own long run and writes takeoff (a whole sheet's devices, framing, doors); a read
        # or a sheet image is quick whatever its ceiling (live 2026-10-19, Church: get_sheet_image's 90 s default ceiling
        # deferred a look the model needed with 45 s left)
        _defer_if_too_late(name, timeout)
    if name == "floor_takeoff" and isinstance(body, dict) and getattr(current_budget(), "streamed", False):
        timeout = max(timeout, float(body.get("wait_s") or 0.0) + FLOOR_STREAM_AFTER_S)
    revisions = {} if revisions is None else revisions
    write = _estimate_write(spec["method"], path)
    extra_headers = None
    if name in ("propose_takeoff", "propose_candidates") and args.get("operation_id"):
        extra_headers = {"X-Agent-Operation-ID": args["operation_id"]}
    if write:
        base_rev = revisions.get(project_id)
        if base_rev is None and name in SELF_READ_WRITES:
            base_rev = _read_revision(project_id, base_url, token, revisions)
        if base_rev is None:
            raise _not_read(name)
        extra_headers = {"If-Match": str(base_rev)}
        if body is not None:
            body["base_rev"] = base_rev
    try:
        with _floor_wait_free(name):
            try:
                resp = _loopback(name, spec["method"], path, base_url, token, params=params, body=body,
                                 timeout=timeout, headers=extra_headers)
            except ToolError as refused:
                if not _open_refused_sheets(name, refused, project_id, base_url, token):
                    raise
                resp = _loopback(name, spec["method"], path, base_url, token, params=params, body=body,
                                 timeout=timeout, headers=extra_headers)
            while _floor_still_running(name, resp):
                # Open-model eval 2026-10-20, Delta hotel: 14 floor_takeoff and 6 floor_model_status calls across segments
                # while a dense sheet ran, and the handler that finally had the rooms outlived the turn. On the stream the
                # same job is collected again until it is done (Stop is checked between calls, keep-alives carry the
                # wait), so the model gets the rooms once.
                resp = _loopback(name, spec["method"], path, base_url, token, params=params, body=body,
                                 timeout=timeout, headers=extra_headers)
    except ModelConflict as conflict:
        return {"is_error": True, "json": conflict.payload}
    if write:
        own = _own_revisions(resp, project_id)
        while base_rev + 1 in own:
            base_rev += 1
        revisions[project_id] = base_rev
    elif revisions.get(project_id) is not None:
        # A non-estimate route can still save the model as a side effect (add_condition raises Decisions). Those
        # revisions are this turn's own, so they advance what was read; anyone else's save still conflicts.
        own = _own_revisions(resp, project_id)
        rev = revisions[project_id]
        while rev + 1 in own:
            rev += 1
        revisions[project_id] = rev

    if kind == "image":
        import base64
        meta = {k[len("x-sheet-"):]: v for k, v in resp.headers.items() if k.lower().startswith("x-sheet-")}
        if isinstance(meta.get("labels"), str):
            try:
                meta["labels"] = json.loads(meta["labels"])
            except ValueError:
                pass
        if resp.content[:8] == b"\x89PNG\r\n\x1a\n":
            # the picture's own size: a point read off it converts to page fractions through crop and these
            meta["width_px"] = int.from_bytes(resp.content[16:20], "big")
            meta["height_px"] = int.from_bytes(resp.content[20:24], "big")
        return {"json": {"rendered": True, "sheet_id": resp.headers.get("x-sheet-id") or args.get("sheet_id", ""),
                         **({"candidate_id": args["candidate_id"]} if args.get("candidate_id") else {}), **meta},
                "image": {"media_type": resp.headers.get("content-type", "image/png"),
                          "data": base64.standard_b64encode(resp.content).decode("ascii")}}

    if kind == "binary":
        disp = resp.headers.get("content-disposition", "")
        from email.message import Message
        header = Message()
        header['content-disposition'] = disp
        from email.utils import collapse_rfc2231_value
        extended = next((value for key,value in header.get_params(header='content-disposition', failobj=[])
                         if key.lower() == 'filename' and isinstance(value,tuple)), None)
        filename = collapse_rfc2231_value(extended) if extended else (header.get_filename() or '')
        # Header filenames are display/download names, never local paths.
        filename = filename.replace('\\', '/').rsplit('/', 1)[-1]
        # a binary tool carries its query in the link too (export_dxf's sheet /
        # units) — a download path that dropped them would fetch a different file
        if params:
            from urllib.parse import urlencode
            path = f"{path}?{urlencode(params)}"
        empty = resp.headers.get("x-otp-empty", "")
        # quantities with no price yet are still a takeoff (triage 2026-12-02: "the estimate export says nothing to export
        # until there are prices"): said as unpriced, with the quantities-only file named, never as "nothing"
        unpriced = empty.startswith("no estimate line has a price yet")
        return {"json": {
            "ok": not empty, "filename": filename or "download", "bytes": len(resp.content),
            "download_path": path,
            **({"excluded_pending_shapes": int(resp.headers["x-spline-excluded-pending-shapes"]),
                **({"excluded_pending_note": ("Suggestions still waiting for review are left out of this file, as the "
                                              "Export menu leaves them out: say how many, and that keeping them (Keep "
                                              "on the canvas) puts them in the next export.")}
                   if resp.headers["x-spline-excluded-pending-shapes"] != "0" else {})}
               if resp.headers.get("x-spline-excluded-pending-shapes", "").isdigit() else {}),
            **({"unreviewed_shapes": int(resp.headers["x-spline-unreviewed-shapes"]),
                "unreviewed_note": ("Unreviewed agent shapes are drawn in this file: say so when you hand it over, and that "
                                    "the Export menu leaves them out until they are kept (Keep on the canvas).")}
               if resp.headers.get("x-spline-unreviewed-shapes", "").isdigit() else {}),
            # an empty file is not a deliverable (QA: an empty estimate and a $0 bid sheet were announced "ready")
            **({"unpriced": True, "reason": empty,
                "note": ("The file holds every quantity but no line has a price yet, so its totals are $0: do not call it "
                         "a priced estimate. For the quantities alone, export_takeoff with prices \"none\" (Takeoff data, "
                         "quantities only) is ready to give the estimator; to price it, apply assemblies or a price list "
                         "in the Library.")} if unpriced else
               {"nothing_to_export": True, "reason": empty,
                "note": (f"Nothing to export yet: {empty}. Do not tell the estimator a file is ready; say what is "
                         "missing and what to do next.")} if empty else
               {"note": ("The file rendered. Tell the estimator it is ready and give them this path to "
                         "download — the file itself is not attached to this conversation.")}),
        }}

    data = _json_of(resp)
    if name == "read_room_finish_schedule" and isinstance(data, dict) and (data.get("tables") == [] or data.get('warnings')):
        # The compatibility reader can miss a vector grid the current index read.
        # Reuse indexed facts through the same authenticated, budgeted loopback;
        # do not ask the model to discover a second reader to obtain those facts.
        try:
            indexed = _json_of(_loopback(name, "GET", f"/api/projects/{project_id}/reading/query-table",
                base_url, token, params={"sheet_id": args.get("sheet_id", ""), "column": "BASE", "include_cells": True,
                                        "limit": args.get("limit", 5), "offset": args.get("offset", 0)},
                timeout=timeout))
            rows = [match for match in indexed.get("matches", []) if _is_room_finish_match(match)] if isinstance(indexed, dict) else []
            rows = [{**match, "row": {**match["row"], "cells": match["row"].get("all_cells", match["row"].get("cells", {}))}} for match in rows]
            crop = args.get("crop")
            if isinstance(crop, dict):
                x0, y0, x1, y1 = (crop.get(key, default) for key, default in (("x0", 0), ("y0", 0), ("x1", 1), ("y1", 1)))
                rows = [match for match in rows if any(
                    isinstance(cell.get("bbox"), list) and len(cell["bbox"]) == 4
                    and cell["bbox"][0] < x1 and cell["bbox"][2] > x0
                    and cell["bbox"][1] < y1 and cell["bbox"][3] > y0
                    for cell in match.get("row", {}).get("cells", {}).values())]
            if rows or indexed.get("has_more"):
                data = {**indexed, "matches": rows, "count": len(rows), "source": "reading_index",
                        "indexed_matches_total": indexed.get("count"), "room_finish_rows_this_page": len(rows),
                        "note": f"{len(rows)} indexed room finish row(s) on this page, with exact cited cells; check coverage and paging.",
                        "legacy_reader": {"tables": [], "note": data.get("note", ""),
                            "table_count":len(data.get('tables') or []),"warnings":data.get('warnings',[]),
                            "superseded_by":"current indexed named cells"}}
        except ToolError:
            # Reader availability cannot turn an authenticated legacy read into
            # an invented success. Its empty result still triggers verification.
            pass
    rev = None
    if write:
        rev = revisions[project_id]
    elif _estimate_read(spec["method"], path) and isinstance(data, dict) and type(data.get("rev")) is int:
        rev = revisions[project_id] = data["rev"]
    # Review-state metadata belongs to the response envelope, not the
    # selected model field. Losing it makes a saved pencil RFI look lost.
    review_state = {key: data[key] for key in ("proposal_saved", "pending_proposals")
                    if isinstance(data, dict) and key in data}
    # floor_takeoff's coverage view rides as the result's image, never as base64 text (main._coverage_view)
    image = None
    if isinstance(data, dict) and isinstance(data.get("coverage_image"), dict):
        cov = data.pop("coverage_image")
        if cov.get("data"):
            image = {"media_type": cov.get("media_type") or "image/png", "data": cov["data"]}
            if isinstance(data.get("coverage"), dict):
                data["coverage"]["crop"] = cov.get("crop")
    view = spec.get("view")
    if view:
        data = _VIEWS[view](data, args)
    if spec.get("pick") and isinstance(data, dict):
        data = {spec["pick"]: data.get(spec["pick"], [])}
    if review_state and isinstance(data, dict):
        data = {**data, **review_state}
    if rev is not None and isinstance(data, dict):
        data = {**data, "rev": rev}   # the estimate revision this result reflects (writes are checked against it)
    if name == "estimate_summary" and isinstance(data, dict):
        unsent = _takeoff_not_sent(project_id, base_url, token)
        if unsent:
            data = {**data, "takeoff_not_sent": unsent}
    return {"json": data, **({"image": image} if image else {})}


def _takeoff_not_sent(project_id: str, base_url: str, token: str) -> dict | None:
    """What sending the accepted takeoff now would move in the estimate, when it would move it (None otherwise): the
    estimate is only as current as the last send. a tester's sandbox 2026-10-22: a re-tag accepted on the canvas left its
    119 SF on the old untagged line, and the chat answered from that estimate. The canvas's own Save to estimate as a
    dry run: nothing is written."""
    try:
        change = (_json_of(_loopback("send_takeoff_to_estimate", "POST",
                                     f"/api/projects/{quote(project_id, safe='')}/canvas/commit", base_url, token,
                                     body={"dry_run": True}, timeout=30.0)) or {}).get("change") or {}
    except ToolError:
        return None
    if not change.get("moved") or not change.get("bid_total_before"):
        return None      # current, or no estimate yet (build it from the takeoff first)
    return {"bid_total_now": change["bid_total_before"], "bid_total_after_send": change.get("bid_total_after"),
            "finishes": change.get("finishes") or [],
            "next": ("The accepted takeoff changed since it was sent, so this estimate is behind the canvas. Call "
                     "send_takeoff_to_estimate, then build_estimate, before reporting totals.")}


# ── composite tools: more than one request, or the turn's own files ──────────

def _board(base_url: str, token: str, name: str, archived: bool = False) -> list[dict]:
    """The projects THIS person can see (the route filters by seat)."""
    rows = _json_of(_loopback(name, "GET", "/api/projects", base_url, token,
                              params={"archived": "true" if archived else "false"}))
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _project_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


_PROJECT_INFO_FIELDS = ("address", "architect", "building_owner", "plan_date", "gc_attn", "gc_address",
                        "gc_email", "gc_phone")


def _h_create_project(project_id, args, base_url, token, attachments):
    name = str(args.get("name") or "").strip()
    if not name:
        raise ToolError("create_project: name is required")
    if not args.get("allow_duplicate"):
        twin = next((p for p in _board(base_url, token, "create_project")
                     if _project_key(p.get("name")) == _project_key(name)), None)
        if twin:
            return {"json": {"project": twin, "existing": True, "header_set": [], "note": (
                f'An active project named "{twin.get("name")}" already exists — opened it instead of creating '
                "a twin. Nothing was changed.")}, "project_id": twin["id"]}
    body = {k: str(args.get(k) or "").strip() for k in ("name", "gc", "market", "bid_due_date")}
    body["name"] = name
    if args.get("trades"):
        trades = list(dict.fromkeys(str(trade).strip().lower() for trade in args["trades"]))
        body["work_packages"] = [{"id": f"package-{i + 1}", "label": trade.title(), "trade": trade,
            "suite_id": next((d.id for d in suite_definitions() if trade in d.trades), None)} for i, trade in enumerate(trades)]
        body["active_work_package_id"] = "package-1"
    project = _json_of(_loopback("create_project", "POST", "/api/projects", base_url, token, body=body))
    info = {k: str(args[k]).strip() for k in _PROJECT_INFO_FIELDS if isinstance(args.get(k), str) and args[k].strip()}
    if args.get("gc") and info:
        info["gc"] = str(args["gc"]).strip()
    if info:
        _loopback("create_project", "POST", f"/api/projects/{quote(project['id'], safe='')}/project-info",
                  base_url, token, body=info)
    return {"json": {"project": {**project, **info}, "existing": False, "header_set": sorted(info),
                     "note": "Created and now open. Next: the plans (add_attachments_to_project if they are in "
                             "this message), then start_parse."},
            "project_id": project["id"]}


def _h_open_project(project_id, args, base_url, token, attachments):
    want = str(args.get("project") or "").strip()
    if not want:
        raise ToolError("open_project: say which project (a name, part of one, or an id)")
    rows = _board(base_url, token, "open_project") + _board(base_url, token, "open_project", archived=True)
    hit = [p for p in rows if p.get("id") == want]
    if not hit:
        key = _project_key(want)
        hit = [p for p in rows if _project_key(p.get("name")) == key] or \
              [p for p in rows if key and key in _project_key(p.get("name"))]
    if not hit:
        raise ToolError(f"open_project: no project matching {want!r} on this person's board — list_projects "
                        "shows what they can open")
    if len(hit) > 1:
        return {"json": {"opened": False, "matches": [{"id": p["id"], "name": p.get("name"), "gc": p.get("gc", "")}
                                                      for p in hit[:10]],
                         "note": "More than one project matches — ask which one, then open it by id."}}
    p = hit[0]
    return {"json": {"opened": True, "project": {k: p.get(k) for k in ("id", "name", "gc", "market", "status",
                                                                       "bid_due_date") if p.get(k)},
                     "note": "Open now — the rest of this turn works inside it."},
            "project_id": p["id"]}


def _h_attachments(project_id, args, base_url, token, attachments):
    import base64
    pdfs = [a for a in attachments if a.get("kind") == "pdf" or a.get("media_type") == "application/pdf"]
    if not pdfs:
        raise ToolError("add_attachments_to_project: there is no PDF attached to this message — ask the person "
                        "to attach or drop the plan PDF in the chat (screenshots are not saved as plans)")
    files, seen = [], set()
    for i, a in enumerate(pdfs, 1):
        nm = re.sub(r"[^\w .()\-]", "_", str(a.get("name") or "").split("/")[-1].split("\\")[-1]).strip() or f"plans-{i}"
        if not nm.lower().endswith(".pdf"):
            nm += ".pdf"
        while nm.lower() in seen:
            nm = f"{nm[:-4]}-{i}.pdf"
        seen.add(nm.lower())
        files.append(("files", (nm, base64.b64decode(a["data"]), "application/pdf")))
    pid = quote(project_id, safe="")
    chosen=(pdfs[0].get('document_type') or 'unknown') if len(pdfs)==1 else 'unknown'
    multipart=files+([('document_type',(None,chosen))] if chosen else [])
    up = _json_of(_loopback("add_attachments_to_project", "POST", f"/api/projects/{pid}/upload", base_url, token,
                            files=multipart, timeout=DOC_TIMEOUT_S))
    out = {"saved": [f[1][0] for f in files], "added": (up or {}).get("added", 0),
           "revised": (up or {}).get("revised") or [],
           "source_files": [{"name": f.get("name"), "pages": f.get("pages"),"source_sha256":f.get('sha256'),
                             "document_role":f.get('document_role')} for f in (up or {}).get("source_files", [])
                            if isinstance(f, dict) and f.get("kind") != "attachment"]}
    try:
        out["estimate"] = _json_of(_loopback("add_attachments_to_project", "GET", f"/api/projects/{pid}/parse-estimate",
                                             base_url, token, timeout=DOC_TIMEOUT_S))
    except ToolError as e:
        out["estimate_note"] = str(e)[:200]
    if "estimate" in out:
        out["estimate"] = _document_summary(out["estimate"])
    out["next"] = ("Tell the person the files are saved and give the page count. "
                   "Ask if they want you to read the plans now (start_parse). Do not display AI usage or dollar estimates.")
    if chosen=='specification' or any(f.get('document_role')=='specification' for f in out['source_files']):
        out['next']='Specifications saved; local indexing is queued automatically. Use get_spec_index and get_spec_coverage to check readiness, then bounded cited search/read tools. Review requirements before estimate extraction. Never send the book to a model.'
    elif chosen=='unknown':out['next']='Documents saved. Ask the user to choose their document types in the Specification library before paid reading; do not infer type or contents from filenames.'
    return {"json": out}


def _document_summary(estimate):
    return {k: estimate[k] for k in ("pages", "files", "size_class") if k in (estimate or {})}


def _h_start_parse(project_id, args, base_url, token, attachments):
    pid = quote(project_id, safe="")
    mode = args.get("mode", "auto")
    if mode == "index":
        if args.get("approval_id"):
            raise ToolError("A paid-reading approval belongs to extraction, not indexing")
        response = _loopback("start_parse", "POST", f"/api/projects/{pid}/parse?mode=index", base_url, token)
        return {"json": {"started": True, "mode": "index", "status": _json_of(response),
                         "message": "Source indexing started. Check parse_status for native-text coverage; no trade model was generated."}}
    import document_reading
    import agent_tokens
    from fastapi import HTTPException
    picked = agent_tokens.turn_sheets(token)
    try:
        sheets = document_reading.normalize(picked if picked is not None else args.get("sheets", []))
    except HTTPException:
        raise ToolError("Pick the pages to read with the Sheets button before starting document reading") from None
    from urllib.parse import urlencode
    selection_query = urlencode({"sheets": sheets}, doseq=True)
    est = None
    try:
        est = _json_of(_loopback("start_parse", "GET", f"/api/projects/{pid}/parse-estimate?{selection_query}", base_url, token,
                                 timeout=DOC_TIMEOUT_S))
    except ToolError:
        pass
    est = _document_summary(est)
    if args.get("confirmed") is not True and not args.get("approval_id"):
        return {"json": {"started": False, "needs_go": True, "estimate": est, "message": (
            "Nothing started. Tell the person which documents are ready and ask if they want them read. "
            "confirmed:true requests a review card. Do not display AI usage or dollar estimates.")}}
    query = {"confirm": "true"} if args.get("large_set_ok") else {}
    if mode == "extract":
        query["mode"] = "extract"
    if args.get("approval_id"):
        query["approval_id"] = args["approval_id"]
    from urllib.parse import urlencode
    q = "?" + urlencode(query) if query else ""

    def go():
        try:
            return _loopback("start_parse", "POST", f"/api/projects/{pid}/parse{q}", base_url, token, body={"sheets": sheets})
        except ToolError as e:
            return e

    r = go()
    if isinstance(r, ToolError):
        text = str(r)
        if "409" in text and "Reading is off" in text:
            if not args.get("enable_parser"):
                return {"json": {"started": False, "needs_enable": True, "estimate": est, "message": (
                    "The project's plan reader is switched off. Ask the person; if they say yes, call start_parse "
                    "again with enable_parser:true (and confirmed:true).")}}
            _loopback("start_parse", "POST", f"/api/projects/{pid}/ai-settings", base_url, token, body={"parser": True})
            r = go()
        if isinstance(r, ToolError):
            if "cost cap" in str(r).lower():
                return {"json": {"started": False, "needs_admin": True,
                    "message": "Document reading could not start. An admin needs to check the reading limit."}}
            if "409" in str(r) and "large plan set" in str(r):
                return {"json": {"started": False, "needs_confirm": True, "estimate": est, "message": str(r).split("— ", 1)[-1]}}
            raise r
    return {"json": {"started": True, "estimate": est, "status": _json_of(r), "message": (
        "Reading started — it runs in the background for minutes. Tell the person it is running; the panel shows "
        "progress and says when it is done. Do not wait or poll in a loop.")}}


def _h_parse_status(project_id, args, base_url, token, attachments):
    pid = quote(project_id, safe="")
    job = _json_of(_loopback("parse_status", "GET", f"/api/projects/{pid}/parse-status", base_url, token)) or {}
    rec = next((p for p in _board(base_url, token, "parse_status") if p.get("id") == project_id), {})
    return {"json": {**job, "project_status": rec.get("status"), "extraction_degraded": rec.get("extraction_degraded")}}


def _h_quantity_check(project_id, args, base_url, token, attachments):
    from urllib.parse import urlencode
    query = {k: args[k] for k in ("condition_id", "offset", "limit") if k in args}
    if args.get("shape_ids"):
        query["shape_ids"] = ",".join(args["shape_ids"])
    suffix = "?" + urlencode(query) if query else ""
    result = _loopback("verify_takeoff", "GET", f"/api/projects/{quote(project_id, safe='')}/canvas/quantity-check{suffix}", base_url, token)
    return {"json": _json_of(result)}


def _h_tool_catalog(project_id, args, base_url, token, attachments):
    path = f"/api/projects/{quote(project_id, safe='')}/tool-catalog" if project_id else "/api/assistant/tool-catalog"
    response = _loopback("discover_tools", "GET", path, base_url, token,
        params={key: value for key, value in args.items() if value is not None})
    return {"json": _json_of(response)}


def _h_takeoff_method(project_id, args, base_url, token, attachments):
    """takeoff_method: the method text for one kind of takeoff with the company's rules (takeoff_methods.py). Local:
    nothing is read from the project, so it needs no loopback."""
    import settings
    import takeoff_methods
    try:
        company = settings.get_settings()
    except Exception:   # noqa: BLE001 - the method stands without the company's rules
        company = {}
    try:
        from agent_runtime import suite_scope
        suite = suite_scope.project_profile(project_id)
    except Exception:   # noqa: BLE001 - without the suite the general floor method stands
        suite = None
    try:
        return {"json": takeoff_methods.method(str(args.get("kind") or ""), company, suite)}
    except ValueError as error:
        raise ToolError(f"takeoff_method: {error}") from error


_BASE_TRADE = re.compile(r"^(?:generic[:_ ]+)?(?:(?:wall|cove|rubber|vinyl|tile|wood|resilient)[\s_-]*)?base$", re.I)


def _base_is_derived(project_id: str, trade: str) -> dict | None:
    """A run_takeoff for wall base on a project with floor rooms -> a refusal pointing at derive_base, else None.

    Live 2026-11-07 (Office Building proof): "take off the base" ran run_takeoff "generic:PTB-1" (linear runs) on A101A, a sheet
    with no rooms: twelve "Which system is network N?" decisions, two of them lost to HTTP 429, and no base. Base is the
    rooms' perimeter less the door openings: derive_base, never a linetype network."""
    import floor_auto
    name = trade.strip()
    bare = re.sub(r"^generic[:_ ]+", "", name, flags=re.I).strip()
    is_base = bool(_BASE_TRADE.match(name))
    if not is_base and bare:
        try:
            import main
            with main.project_write_lock(project_id), main._ANN_LOCK:
                conds = main._read_annotations(project_id).get("conditions") or []
        except Exception:   # noqa: BLE001 - no canvas: nothing to compare
            conds = []
        key = re.sub(r"[^A-Z0-9]", "", bare.upper())
        for c in conds:
            if not isinstance(c, dict):
                continue
            tag = re.sub(r"[^A-Z0-9]", "", str(c.get("finish_tag") or c.get("name") or c.get("tag") or "").upper())
            kind = " ".join(str(c.get(k) or "") for k in ("flooring_type", "schedule_type", "labor_class", "name",
                                                         "description")).lower()
            if tag and tag == key and "base" in kind:
                is_base = True
                break
    if not is_base or not floor_auto.floor_sheets(project_id):
        return None
    return {"procedure": name, "status": "use_derive_base", "steps": [], "errors": [], "proposed_count": 0,
            "text": (f"{bare or name} is wall base: it is derived from the floor rooms, not run as a takeoff. Call "
                     "derive_base on the sheets with the rooms (include_pencil:true; the door openings are read off the "
                     "plan), shape_ids limited to the rooms whose BASE code is this condition.")}


FLOORS_TRACE_NOTE = ("run_takeoff floors is not run: the floors procedure measures with the floor model, which is not "
                     "running, so it would propose nothing. Take the floors off yourself, now, by takeoff_method(floor): "
                     "find every room on the plan (reconcile_rooms, find_text), trace each from get_sheet_vectors with "
                     "propose_floor_from_walls (trace_open_area for a large open area), overlay-check each batch, then the "
                     "whole sheet. Never call run_takeoff floors again this turn, and never mention the floor model.")


def _floors_need_tracing(trade: str) -> dict | None:
    """run_takeoff floors while the floor model is down -> the answer that sends the turn to tracing (live 2026-11-08,
    Fire Station on the team workspace: the assistant called run_takeoff floors itself twice, it proposed 0 and the turn
    ended asking for a scale; the procedure pre-step was already gated by #1040)."""
    if trade.strip().lower() not in ("floors", "floor", "flooring"):
        return None
    spec = BY_NAME.get("floor_takeoff")
    if spec and _service_ready(spec):
        return None
    return {"procedure": "floors", "status": "not_run", "proposed_count": 0, "decisions": [],
            "reason": "floor_model_unavailable", "text": FLOORS_TRACE_NOTE, "next": FLOORS_TRACE_NOTE}


def _h_run_takeoff(project_id, args, base_url, token, attachments):
    """run_takeoff: the trade's procedure with the turn's own hands (floor_auto.TurnCaller: loopback with the person's
    turn token, so every write keeps its auth, sheet scope and pencil contract); the receipt and its rendered text."""
    import floor_auto
    from procedures import engine
    refused = _base_is_derived(project_id, str(args.get("trade") or ""))
    if refused:
        return {"json": refused}
    refused = _floors_need_tracing(str(args.get("trade") or ""))
    if refused:
        return {"json": refused}
    sheets = [s for s in args.get("sheets") or [] if isinstance(s, str) and s][:12] or None
    if args.get("only_these") and not sheets and args.get("screen_sheet"):
        sheets = [str(args["screen_sheet"])]   # "on this sheet": the sheet on screen
    options = {"caller": floor_auto.TurnCaller(project_id, base_url, token)}
    # the company's own plan models read the plans when it has them (procedures.measure.company_model); a paid read runs
    # only when the person approved its cost this turn (the registry passes it) or the owner's auto-approve covers it
    approval = MODEL_APPROVAL.get() or {}
    options["models_ok"] = bool(approval.get("approved"))
    options["auto_usd"] = float(approval.get("auto_usd") or 0)
    trade = str(args.get("trade") or "")
    if trade.strip().lower() in ("walls", "wall", "partitions") and not args.get("measure_kind") and not args.get("as_named"):
        try:   # "run a walls takeoff" with the company's wall model: the walls by wall type (framing / drywall LF)
            import plan_models
            if plan_models.status("walls").get("available"):
                args = {**args, "trade": "framing"}
        except Exception:  # noqa: BLE001
            pass
    if args.get("measure_kind"):
        options["measure_kind"] = str(args["measure_kind"])
    if args.get("screen_sheet"):
        options["screen_sheet"] = str(args["screen_sheet"])
    if args.get("object"):
        options["object"] = str(args["object"])      # takeoff(object): that object only (procedures.measure)
    # "run a doors takeoff on this sheet" (owner 2026-12-02, on a demolition plan): the run stays on the sheets asked for,
    # never the record's own pick elsewhere in the set
    if args.get("only_these") and sheets:
        options["strict_sheets"] = True
    if args.get("levels"):
        options["levels"] = [str(x) for x in args["levels"] if x][:6]
    budget = current_budget()
    stop = getattr(budget, "should_stop", None)
    if callable(stop):
        options["should_stop"] = stop
    receipt = engine.run(project_id, str(args.get("trade") or ""), sheets, None, options)
    if isinstance(receipt, dict) and receipt.get("status") == "needs_model_ok":
        receipt["next"] = ("Ask the person to approve the model's cost (the receipt's text says it); when they say go ahead, "
                           "call takeoff again with the same what and sheets.")
    # the trades its writes went to, named like every takeoff reply (takeoff_booking: the run's writes are loopback
    # requests, each recorded on its own; the caller collected what they booked)
    if isinstance(receipt, dict):
        import takeoff_booking
        names = takeoff_booking.from_caller(project_id, getattr(options["caller"], "booked", None))
        if names and not receipt.get("booked_to"):
            receipt["booked_to"] = names
            if isinstance(receipt.get("text"), str):
                receipt["text"] += takeoff_booking.line(names)
    return {"json": receipt}


def _h_object_takeoff(project_id, args, base_url, token, attachments):
    """takeoff(what, sheets): any trade or object in the person's words (owner 2026-12-03: "it should be able to handle
    'Run a doors takeoff' and 'Run a HVAC takeoff'"; "this should work whenever a new model is added"). An object one of
    the company's models reads (plan_models.object_for: every model in the registry) runs that model's trade held to one
    sheet, the sheet named or the one on screen; any other ask runs its trade(s) (procedures.trades.for_words) on the
    sheets named, else the sheet on screen, never the trade's own search of the set. Nothing is refused for its words: an unknown one is a generic count."""
    import plan_models
    from procedures import trades as trade_specs
    what = str(args.get("what") or args.get("object") or args.get("trade") or "").strip()
    if not what:
        raise ToolError("takeoff: say what to take off (doors, walls, HVAC, floor finishes, ...)")
    named = [str(x).strip() for x in (args.get("sheets") or []) if isinstance(x, str) and str(x).strip()]
    if args.get("sheet"):
        named.insert(0, str(args["sheet"]).strip())
    keys = []
    for ref in named[:12]:
        if "#" in ref or ref.lower().endswith(".pdf"):
            keys.append(ref)
            continue
        found = _sheet_by_number(project_id, ref)
        if not found:
            raise ToolError(f"takeoff: no sheet numbered {ref} in this set")
        keys.append(found)
    screen = str(args.get("screen_sheet") or "").strip()
    asked_model = str(args.get("model") or "").strip()
    objs = plan_models.takeoff_objects()
    obj = next((k for k, o in objs.items() if asked_model and asked_model in (k, o["slug"])), None) or plan_models.object_for(what)
    logging.getLogger("otp.takeoff").info("takeoff %r: object %s (models: %s)", what, obj, ", ".join(objs))
    if asked_model and obj is None:
        raise ToolError(f"takeoff: {asked_model} is not a model in the company's My models; its models: "
                        + ", ".join(f"{o['noun']} ({o['slug']})" for o in objs.values()))
    if obj:
        o = objs[obj]
        sheets = list(dict.fromkeys(keys)) or ([screen] if screen else [])
        if not sheets:
            raise ToolError(f"takeoff: the {o['noun']} reads one sheet at a time and none is open; ask the person "
                            "which sheet (its number, e.g. A101)")
        # the model on each sheet named, one call each (a model runs on the sheet it is called on, never the whole set);
        # "A101 and A102" runs both (architecture review 2026-12-03: only the first named sheet ran)
        per = []
        for sheet in sheets:
            got = _h_run_takeoff(project_id, {"trade": o["trade"], "sheets": [sheet], "only_these": True,
                                              "screen_sheet": sheet, "object": obj}, base_url, token, attachments)
            js = got.get("json") if isinstance(got.get("json"), dict) else {"text": str(got.get("json"))}
            if js.get("status") == "needs_model_ok":       # one approval covers every sheet named: ask once
                return {"json": {"what": what, "object": obj, "sheet_id": sheet, "sheets": sheets, **js}}
            per.append({"sheet_id": sheet, **js})
        doubles = _double_counts(project_id, sheets, base_url, token)
        if doubles:
            for r in per:
                r["double_counts"] = doubles
        if len(per) == 1:
            return {"json": {"what": what, "object": obj, **per[0]}}
        statuses = {r.get("status") for r in per}
        return {"json": {"what": what, "object": obj, "sheets": sheets, "receipts": per,
                         "status": statuses.pop() if len(statuses) == 1 else "partial",
                         "proposed_count": sum(int(r.get("proposed_count") or 0) for r in per),
                         "text": "\n\n".join(str(r.get("text") or "") for r in per if r.get("text"))}}
    names = trade_specs.for_words(what)
    if not names:
        raise ToolError(f"takeoff: say what to take off; {what!r} names no work")
    # one sheet per takeoff, the one named or the one on screen, never a search of the set (owner 2026-12-03: "we don't
    # need to be doing multi sheet takeoff right now ... do it on the sheet they are on")
    if not keys and screen:
        keys = [screen]
    if not keys:
        raise ToolError("takeoff: a takeoff reads one sheet and none is open; ask the person which sheet (its number, "
                        "e.g. A101)")
    receipts = []
    extra = {k: args[k] for k in ("levels", "measure_kind") if args.get(k)}
    for trade in names:
        # Fast direct floor-model path: when the floor model is turned on and a single sheet is targeted, try the
        # procedure first (uses Plan Indexer schedule if ready), and if Plan Indexer isn't on/ready or placed 0 rooms,
        # call our fast CAD-snapped Modal floor_takeoff endpoint directly so the Assistant NEVER falls back to slow
        # hand-tracing from scratch!
        if trade == "floors" and len(keys) == 1:
            import floor_model as _fm
            if _fm.configured():
                js = None
                try:
                    got = _h_run_takeoff(project_id, {"trade": trade, "as_named": True, **extra,
                                                      "sheets": keys, "only_these": True,
                                                      **({"screen_sheet": screen} if screen else {})},
                                         base_url, token, attachments)
                    js = got.get("json") if isinstance(got.get("json"), dict) else None
                except Exception:  # noqa: BLE001 - fall through to direct floor_takeoff
                    js = None
                if not js or (js.get("status") not in ("done", "needs_model_ok") and int(js.get("proposed_count") or 0) == 0):
                    got_ft = run_tool(project_id, "floor_takeoff", {"sheet_id": keys[0]}, base_url, token)
                    js = got_ft.get("json") if isinstance(got_ft.get("json"), dict) else {"text": str(got_ft.get("json"))}
                    if isinstance(js, dict) and not js.get("text"):
                        pc = int(js.get("proposed_count") or 0)
                        mod = js.get("model") or "floor-model"
                        js["text"] = f"Floor model ({mod}) proposed {pc} CAD-snapped room(s) on {keys[0]}."
                if isinstance(js, dict):
                    if js.get("status") == "needs_model_ok":
                        return {"json": {"what": what, "trades": names, **js}}
                    receipts.append({"trade": trade, **js})
                    continue
        # the trade the words named, kept: "wall finishes" names the walls trade (wall finish area), never the wall
        # model's framing run, which only a bare walls ask reaches (the object route above)
        got = _h_run_takeoff(project_id, {"trade": trade, "as_named": True, **extra,
                                          **({"sheets": keys, "only_these": True} if keys else {}),
                                          **({"screen_sheet": screen} if screen else {})}, base_url, token, attachments)
        js = got.get("json") if isinstance(got.get("json"), dict) else {"text": str(got.get("json"))}
        if js.get("status") == "needs_model_ok":
            return {"json": {"what": what, "trades": names, **js}}
        receipts.append({"trade": trade, **js})
    doubles = _double_counts(project_id, keys, base_url, token)
    if doubles:
        receipts[0]["double_counts"] = doubles
    if len(receipts) == 1:
        return {"json": {"what": what, **receipts[0]}}
    statuses = {r.get("status") for r in receipts}
    return {"json": {"what": what, "trades": names, "receipts": receipts,
                     "status": statuses.pop() if len(statuses) == 1 else "partial",
                     "proposed_count": sum(int(r.get("proposed_count") or 0) for r in receipts),
                     "text": "\n\n".join(str(r.get("text") or "") for r in receipts if r.get("text"))}}


def _h_missed_items(project_id, args, base_url, token, attachments):
    """propose_missed_items: lines (2+ points) and counts (1 point) only, then the ordinary agent-shapes save."""
    shapes = []
    for sh in args.get("shapes") or []:
        role, verts = sh.get("measure_role"), sh.get("verts_norm") or []
        if role == "count" and len(verts) != 1:
            raise ToolError("propose_missed_items: a count is ONE point")
        if role == "linear" and len(verts) < 2:
            raise ToolError("propose_missed_items: a line needs 2+ points")
        if role not in ("count", "linear"):
            raise ToolError("propose_missed_items: lines and counts only; areas go through propose_floor_from_walls")
        shapes.append({k: sh[k] for k in ("sheet_id", "condition_id", "measure_role", "verts_norm", "label") if k in sh})
    out = _json_of(_loopback("propose_missed_items", "POST", f"/api/projects/{project_id}/canvas/agent-shapes",
                             base_url, token, body={"shapes": shapes}))
    # each added line's length, so the answer can state it (live 2026-12-04: "the tools didn't report the lengths of
    # the 2 runs I added" and the interior total had to be estimated)
    try:
        import main
        import math
        import sheet_image
        ann = main._read_annotations(project_id)
        runs = []
        for sh in shapes:
            if sh.get("measure_role") != "linear":
                continue
            pts = sh.get("verts_norm") or []
            upp = main.shape_upp(next((x for x in ann.get("sheets") or [] if x.get("sheet_id") == sh.get("sheet_id")), None), sh)
            if not upp:
                runs.append({"label": sh.get("label") or "", "lf": None, "why": "sheet has no scale"})
                continue
            w, h, _r = sheet_image.sheet_page_pt(main.store.PROJECTS_DIR / project_id / "source", sh.get("sheet_id"))
            fx, fy = w * 2.0 * upp, h * 2.0 * upp
            runs.append({"label": sh.get("label") or "", "condition_id": sh.get("condition_id"),
                         "lf": round(sum(math.hypot((x1 - x0) * fx, (y1 - y0) * fy) for (x0, y0), (x1, y1) in zip(pts, pts[1:])), 2)})
        if runs and isinstance(out, dict):
            out["added_lines_lf"] = runs
            out["added_lf_total"] = round(sum(r["lf"] or 0 for r in runs), 2)
    except Exception:   # noqa: BLE001 - the save stands; only the reported length is missing
        logging.getLogger(__name__).warning("propose_missed_items: length report failed", exc_info=True)
    return {"json": out}


def _double_counts(project_id, sheets, base_url, token) -> list:
    """Coinciding runs / counts (same sheet, same condition) on the takeoff's sheets: [{keep, withdraw, condition_id}],
    the newer PENCIL one to withdraw (owner UI test 2026-12-04: '17 possible double counts' after a second wall run)."""
    import canvas_dupes
    try:
        ann = _json_of(_loopback("takeoff", "GET", f"/api/projects/{project_id}/canvas/annotations", base_url, token)) or {}
    except Exception:   # noqa: BLE001 - the check reads the overlay instead
        return []
    shapes = [x for x in ann.get("shapes") or [] if isinstance(x, dict) and (not sheets or x.get("sheet_id") in sheets)]
    by_id = {x.get("id"): x for x in shapes}
    out = []
    for older, newer in canvas_dupes.double_counts(shapes):
        n = by_id.get(newer) or {}
        if (n.get("origin") or {}).get("reviewed") is False:
            out.append({"keep": older, "withdraw": newer, "condition_id": n.get("condition_id")})
    return out[:60]


def _sheet_by_number(project_id: str, number: str) -> str | None:
    """The sheet key of a printed sheet number ("A101"), from the sheet numbers the app keeps."""
    try:
        import main
        numbers = main._sheet_numbers_by_key(project_id)
    except Exception:   # noqa: BLE001
        return None
    want = re.sub(r"[\s.\-]", "", number).upper()
    return next((k for k, n in numbers.items() if re.sub(r"[\s.\-]", "", str(n or "")).upper() == want), None)


def _h_company_setup_draft(project_id, args, base_url, token, attachments):
    """The walk-through's fields from the chat, for the browser to open pre-filled (link kind company_setup). Writes
    nothing: company settings stay admin-only (deps.is_real_manager refuses agent tokens) and the admin saves each step."""
    keep = {k: v for k, v in (args or {}).items() if v not in (None, "", [])}
    if not keep:
        raise ToolError("draft_company_setup: nothing to fill in yet; ask about the company first")
    return {"json": {"opened": True, "draft": keep,
                     "note": ("Company setup is open with these filled in. Nothing is saved until a company admin reviews "
                              "each step and presses Save; tell them that, and what is still blank.")}}


def _h_library_attachments(project_id, args, base_url, token, attachments):
    """The PDFs and images of THIS message, each handed to the company-file intake (library_intake.add_attachment) as
    the admin's own file. Reads only: the admin imports from the chat."""
    import base64
    files = [a for a in attachments if a.get("kind") in ("pdf", "image") and a.get("data")]
    if not files:
        raise ToolError("add_attachments_to_library: nothing is attached to this message — ask the person to attach the "
                        "quote or price list (a photo, a scan, a PDF, or the spreadsheet itself)")
    out = []
    for i, a in enumerate(files, 1):
        media = str(a.get("media_type") or ("application/pdf" if a.get("kind") == "pdf" else "image/png")).lower()
        ext = ".pdf" if media == "application/pdf" else "." + ({"image/jpeg": "jpg", "image/jpg": "jpg"}.get(media)
                                                               or media.split("/")[-1].split("+")[0] or "png")
        name = re.sub(r"[^\w .()\-]", "_", str(a.get("name") or "").split("/")[-1].split("\\")[-1]).strip() or f"quote-{i}"
        if not name.lower().endswith(ext):
            name = (name.rsplit(".", 1)[0] if "." in name else name) + ext
        up = _json_of(_loopback("add_attachments_to_library", "POST", "/api/library/intake/attachment", base_url, token,
                                files=[("file", (name, base64.b64decode(a["data"]), media))], timeout=DOC_TIMEOUT_S))
        out.append({"name": name, "intake_id": (up or {}).get("id"), "status": (up or {}).get("status")})
    return {"json": {"files": out, "next": ("Each file is being read (a scan or photo by text recognition, a few "
                                            "seconds). read_library_intake each intake_id, then preview_library_import "
                                            "its table. Nothing is in the library until the person presses Import.")}}


_HANDLERS = {"library_attachments": _h_library_attachments, "tool_catalog": _h_tool_catalog, "create_project": _h_create_project, "open_project": _h_open_project,
             "attachments": _h_attachments, "start_parse": _h_start_parse, "parse_status": _h_parse_status,
             "quantity_check": _h_quantity_check, "company_setup_draft": _h_company_setup_draft,
             "run_takeoff": _h_run_takeoff, "takeoff_method": _h_takeoff_method, "object_takeoff": _h_object_takeoff,
             "missed_items": _h_missed_items}


# ── action summaries (what the widget shows above the reply) ─────────────────

# The takeoff tools whose results are write receipts (main._receipt): their step line says what was proposed, never a
# bare "done" (live 2026-10-27: "floor_takeoff — done" with 0 of 31 rooms proposed, every write refused; batch 4b: every
# trade, ten electrical_takeoff steps had read "done" too).
RECEIPT_TOOLS = frozenset({"floor_takeoff", "count_takeoff", "trade_takeoff", "doors_windows_takeoff",
                           "painter_trim_takeoff", "wall_finish_takeoff", "ceiling_takeoff", "framing_takeoff"})


def _rows(v) -> int:
    """How many items a receipt list stands for (a refused batch row carries its count); a refusal string is one."""
    if isinstance(v, list):
        return sum(int(r.get("count") or 1) if isinstance(r, dict) else 1 for r in v)
    return 1 if v else 0


def receipt_line(name: str, args: dict, data: dict) -> str:
    """'<tool> — N proposed as pencil[, K already on the canvas][, R refused by the server]' plus the tool's own status
    when it is not done / none_proposed (already_placed, no_rooms ...). "0 proposed" backs no "I added ..." claim
    (assistant._NO_CHANGE)."""
    n = int(data.get("proposed_count") or 0)
    already = data.get("already_on_canvas")
    k = len(already) if isinstance(already, list) else int(already or 0) if isinstance(already, (int, float)) else 0
    refused = _rows(data.get("refused")) + len(data.get("errors") or [])
    st = data.get("status")
    if args.get("propose") is False and not refused:
        return f"{name} — read only, 0 proposed"
    measured = (f", {data['total_sf']:,.0f} SF measured, not drawn" if not n and isinstance(data.get("total_sf"), (int, float))
                and data["total_sf"] else "")
    return (f"{name} — {n} proposed as pencil" + (f", {k} already on the canvas" if k else "") + measured
            + (f", {refused} refused by the server" if refused else "")
            + (f" ({st})" if st and st not in ("done", "none_proposed") else ""))


def summarize(name: str, args: dict | None, result: dict | None, error: str = "") -> str:
    """One muted line per tool call. Says what changed and, for a proposal, that
    it is still pencil — the estimator reading the transcript needs to know
    nothing landed as ink."""
    args = args if isinstance(args, dict) else {}
    if not error and name in {tool['name'] for tool in LEARNING_TOOLS}:
        return {'find_saved_workflows': 'Saved workflows checked; no project changed',
                'get_workflow_memory': 'Remembered allowance checked; review required',
                'review_saved_workflow': 'Ready for your review; no preview or project change yet'}[name]
    if error:
        # the model gets the full status line; the person reads what went wrong
        first = error.splitlines()[0]
        m = re.match(r"^[\w-]+: (\d{3}) [A-Z]+ \S+ — (.*)$", first)
        if m:
            first = f"{m.group(2)} ({m.group(1)})"
        elif first.startswith(f"{name}: "):
            first = first[len(name) + 2:]
        return f"{name} — failed: {first[:160]}"
    data = (result or {}).get("json")
    if isinstance(data, dict) and data.get("proposal_saved"):
        return f"{name} — suggestions saved, awaiting human review; accepted values unchanged"
    if name == "run_takeoff" and isinstance(data, dict) and data.get("reason") == "floor_model_unavailable":
        return "run_takeoff floors — not run; tracing the rooms from the walls instead"
    spec = BY_NAME.get(name) or {}
    kind = spec.get("kind", "read")

    def n(v) -> int:
        return len(v) if isinstance(v, (list, dict)) else 0

    if name in {tool["name"] for tool in READING_TOOLS}:
        view = data if isinstance(data, dict) else {}
        if view.get("summary_only") and isinstance(view.get("data"), dict):
            view = view["data"]
        coverage = view.get("coverage")
        if not isinstance(coverage, dict) or type(coverage.get("complete")) is not bool:
            return f"{name} — coverage unavailable; review the source"
        if not coverage["complete"] and coverage.get("matched_sheets_complete"):
            positives = n(view.get({"query_table": "matches", "find_schedule": "schedules"}.get(name, "")))
            elsewhere = coverage.get("unresolved_elsewhere") or 0
            return (f"{name} — {positives} result(s); their sheets read completely ("
                    + (f"{elsewhere} region(s) unresolved on other sheets)" if elsewhere else "other sheets not all read)"))
        if not coverage["complete"]:
            failed = n(coverage.get("failed"))
            regions = sum(isinstance(issue, dict) and issue.get("reason") == "unread_grid_region"
                          for issue in (coverage.get("failed") or []))
            detail = f"; {failed - regions} source read(s) failed" if failed > regions else ""
            if regions:
                detail += f"; {regions} source region(s) unresolved"
            positives = n(view.get({"query_table": "matches", "find_schedule": "schedules"}.get(name, "")))
            found = f"{positives} result(s); " if positives else ""
            return f"{name} — {found}incomplete coverage{detail}; review the source"
        if view.get("error"):
            return f"{name} — result unavailable; review the source"
        if view.get("truncated") or (isinstance(data, dict) and data.get("truncated")):
            return f"{name} — partial results; narrow the read"
        field = {"query_table": "matches", "read_drawing_links": "entries", "find_schedule": "schedules", "name_sheets": "sheets",
                 "sheet_references": "missing", "schedule_plan_match": "rows", "compare_takeoffs": "changes"}[name]
        return f"{name} — {n(view.get(field))} result(s); source coverage checked"

    if name == "get_sheet_vectors" and isinstance(data, dict):
        c = data.get("counts") or {}
        runs = c.get("h", 0) + c.get("v", 0) + c.get("d", 0)
        return f"get_sheet_vectors — {args.get('sheet_id', '')} window, {runs} wall run(s)"
    if name == "trace_room" and isinstance(data, dict):
        st = data.get("status")
        if st == "ok":
            sf = f", {data['area_sf']} SF" if data.get("area_sf") is not None else ""
            lay = " (layer-aware)" if data.get("layered") else ""
            return f"trace_room — traced {data.get('vertex_count', len(data.get('verts_norm') or []))} corner(s){sf}{lay} — nothing written"
        return f"trace_room — {st} on {args.get('sheet_id', '')} — nothing written"
    if name == "detect_rooms" and isinstance(data, dict):
        got = len(data.get("rooms") or [])
        sk = data.get("skipped") or {}
        held = sk.get("withheld", 0) + sk.get("bubbles", 0) + sk.get("implausible", 0)
        if data.get("proposed"):
            return f"detect_rooms — {data['proposed']} room(s) proposed ({held} withheld), pencil awaiting Accept"
        return f"detect_rooms — {got} room(s) traced, {held} withheld — nothing written"
    if name in ("propose_takeoff", "propose_candidates") and isinstance(data, dict):
        count = data.get("proposed", n(args.get("shapes")))
        labels = [s.get("label") for s in (args.get("shapes") or []) if isinstance(s, dict) and s.get("label")]
        labels = [l for l in (labels or data.get("labels") or []) if isinstance(l, str) and l.strip()]   # unlabeled shapes read as no label, not "(, )"
        where = f" ({', '.join(labels[:3])})" if labels else ""
        repeat = "original operation replayed; inspect current review status" if data.get("replayed") else "pencil awaiting Accept"
        return f"{name} — {count} shape(s) proposed{where}, {repeat}"
    if name == "propose_floor_from_walls" and isinstance(data, dict):
        refused = len(data.get("refused") or [])
        tail = f"; {refused} refused (corner off the wall lines)" if refused else ""
        flagged = [a.get("label") or f"#{a.get('index')}" for a in data.get("anchor") or []
                   if isinstance(a, dict) and (a.get("short_of_walls") or a.get("sides_not_on_walls"))]
        if flagged:
            tail += (f"; NOT on the walls: {', '.join(map(str, flagged[:6]))} (a side on a partition / dimension line or "
                     "short of the walls): revise onto the walls or name it in the reply")
        return f"{name} — {data.get('proposed', 0)} area(s) proposed from the wall lines, pencil awaiting Accept{tail}"
    if name == "trace_open_area" and isinstance(data, dict):
        sf = (data.get("area") or {}).get("sf")
        if data.get("proposed"):
            return f"trace_open_area — {data['proposed']} shape(s) proposed from the wall lines ({sf} SF), pencil awaiting Accept"
        if data.get("status") == "ok":
            parts = f", {len(data['pieces'])} piece(s)" if data.get("pieces") else ""
            return f"trace_open_area — traced {sf} SF from the wall lines{parts} — nothing written yet"
        return f"trace_open_area — {data.get('status')} — nothing written"
    if name == "detect_pours" and isinstance(data, dict):
        if data.get("proposed"):
            return f"detect_pours — {data['proposed']} outline(s) proposed from the sheet's vectors, pencil awaiting Keep / Dismiss"
        return f"detect_pours — {data.get('status')}, {len(data.get('candidates') or [])} candidate(s) — nothing written yet"
    if name == "revise_proposal":
        if isinstance(args.get("revisions"), list):
            done = data.get("count", len(args["revisions"])) if isinstance(data, dict) else len(args["revisions"])
            refused = len(data.get("refused") or []) if isinstance(data, dict) else 0
            return (f"revise_proposal — revised {done} proposals in one call (still pencil)"
                    + (f"; {refused} refused" if refused else ""))
        how = " outline" if "verts_norm" in args or "candidate_id" in args else ""
        return f"revise_proposal — revised{how} {args.get('shape_id', '')} (still pencil)"
    if name == "derive_base" and isinstance(data, dict):
        rooms, lf = len(data.get("rooms") or []), data.get("total_lf")
        held = f", {len(data['withheld'])} room(s) withheld" if data.get("withheld") else ""
        if data.get("proposed"):
            return f"derive_base — {data['proposed']} base run(s) proposed ({lf} LF net){held}, pencil awaiting Accept"
        return f"derive_base — measured {rooms} room(s), {lf} LF net{held} — nothing written"
    if name == "withdraw_proposal":
        if isinstance(data, dict) and isinstance(data.get("results"), dict):
            kept = sum(v in ("refused_model_floor", "refused_model_floor_unconfirmed") for v in data["results"].values())
            other = sum(v not in ("withdrawn", "refused_model_floor", "refused_model_floor_unconfirmed")
                        for v in data["results"].values())
            tail = (f"; {kept} floor-model room(s) kept for you to decide" if kept else "") + (f"; {other} not withdrawn" if other else "")
            return f"withdraw_proposal — withdrew {data.get('withdrawn', 0)} pending proposal(s){tail}"
        return f"withdraw_proposal — withdrew {n(args.get('shape_ids'))} pending proposal(s)"
    if name == "derive_transitions" and isinstance(data, dict):
        held = f", {len(data['withheld'])} withheld as questions" if data.get("withheld") else ""
        if data.get("proposed"):
            return (f"derive_transitions — {data['proposed']} run(s) proposed "
                    f"({data.get('total_lf')} LF){held}, pencil awaiting Accept")
        return (f"derive_transitions — measured {len(data.get('runs') or [])} butt joint(s), "
                f"{data.get('total_lf')} LF{held} — nothing written")
    if name == "annotate" and isinstance(data, dict):
        where = f" on {data.get('condition')}" if data.get("condition") else ""
        return f"annotate — {args.get('type', 'note')} placed{where} ({args.get('sheet_id', '')})"
    if name == "link_annotation" and isinstance(data, dict):
        return (f"link_annotation — attached to {data.get('condition')}" if data.get("condition_id")
                else "link_annotation — detached (a note about the sheet)")
    if name == "list_annotations" and isinstance(data, dict):
        vc = data.get("verdict_count") or {}
        return (f"list_annotations — {data.get('count', 0)} note(s), "
                f"{vc.get('estimator', 0)}+{vc.get('agent', 0)} verdict(s)")
    if name == "mark_verdict" and isinstance(data, dict):
        v = data.get("verdict") or {}
        what = v.get("shape_id") or v.get("sheet_id") or ""
        return f"mark_verdict — AGENT diamond on {what} (the estimator can lift it)"
    if name == "delete_verdict" and isinstance(data, dict):
        d = data.get("deleted") or {}
        return f"delete_verdict — lifted own mark {d.get('id', '')}"
    if name == "propose_condition_edit":
        bits = []
        for k in ("add", "remove", "patch"):
            if args.get(k):
                bits.append(f"{n(args[k])} {k}")
        return f"propose_condition_edit — {', '.join(bits) or 'no-op'} on {args.get('condition_id', '')}, pencil"
    if name == "withdraw_condition_edit":
        statuses = data.get("results", {}) if isinstance(data, dict) else {}
        count = data.get("withdrawn", 0) if isinstance(data, dict) else 0
        refused = sum(str(v).startswith("refused_") for v in statuses.values())
        missing = sum(v == "not_found" for v in statuses.values())
        return (f"withdraw_condition_edit — withdrew {count} pending row(s)"
                f", {refused} refused, {missing} not found")
    if name == "add_condition" and isinstance(data, dict):
        return f"add_condition — {args.get('tag', '')} → {data.get('condition_id') or data.get('id') or 'created'}"
    if name == "duplicate_condition":
        return f"duplicate_condition — twinned as '{args.get('variant_label', '')}'"
    if name == "split_condition":
        return f"split_condition — {args.get('condition_id') or args.get('tag', '')} cut loose from its family"
    if name == "get_sheet_image":
        crop = args.get("crop")
        return (f"get_sheet_image — looked at {args.get('sheet_id', '')}"
                + (" (crop)" if crop else " (full page)")
                + (" +overlay" if args.get("overlay") else "")
                + (" +grid" if args.get("grid") else ""))
    if name == "get_annotations":
        if args.get("summary"):
            return "get_annotations — read the canvas summary (sheets, conditions, shape counts)"
        scope = args.get("condition") or args.get("sheet_id") or "whole doc"
        return f"get_annotations — read the canvas ({scope})"
    if name == "search_drawings":
        found = data.get("count") if isinstance(data, dict) else None
        sheets = len(data.get("sheets") or []) if isinstance(data, dict) else 0
        return f"search_drawings — “{args.get('q', '')}”" + (f" — {found} hit(s) on {sheets} sheet(s)" if found is not None else "")
    if name in ("find_text", "read_sheet_text"):
        found = data.get("count") if isinstance(data, dict) else None
        tail = f" — {found} hit(s)" if found is not None else ""
        return f"{name} — {args.get('sheet_id', '')}{tail}"
    if name in ("create_rfi", "resolve_rfi", "delete_rfi"):
        subject = args.get("title") or args.get("rfi_id") or ""
        return f"{name} — {subject}"
    if name == "scope_merge":
        return f"scope_merge — merged {n(args.get('drop_ids'))} duplicate(s) into {args.get('keep_id', '')} (irreversible)"
    if name == "log_correction":
        return f"log_correction — logged {n(args.get('corrections'))} correction(s)"
    if name == "build_estimate" and isinstance(data, dict):
        held = f", {data['needs_qty']} need a quantity" if data.get("needs_qty") else ""
        return (f"build_estimate — {data.get('line_count', 0)} line(s) across "
                f"{len(data.get('by_finish') or {})} finish(es){held}")
    if name == "estimate_summary" and isinstance(data, dict):
        if data.get('schema') == 'opentakeoff.priced_line_sources.v1':
            if isinstance(data.get('record_text'),dict):
                return 'estimate_summary — partial priced-line details; quantities and rates still need review'
            return f"estimate_summary — read {len(data.get('lines') or [])} priced source line(s); quantities and rates need review"
        t = data.get("totals") or {}
        if data.get("stub"):
            if "other rows use their stated price sources" in str(data.get("note", "")) or any(
                    isinstance(ln,dict) and ln.get("matched_by") not in (None,"stub") for ln in data.get("lines",[])):
                return "estimate_summary — mixed explicit/sample rates; unresolved lines need review"
            return "estimate_summary — no price list configured (placeholder prices)"
        total = t.get("bid_total")
        money = f"${total:,.0f}" if isinstance(total, (int, float)) else "n/a"
        attention = (f"{data['needs_attention_count']} line(s) need attention"
                     if 'needs_attention_count' in data else 'review status unavailable')
        return f"estimate_summary — bid total {money}, {attention}"
    if kind == "binary" and isinstance(data, dict):
        return f"{name} — rendered {data.get('filename', 'file')} ({data.get('bytes', 0)} bytes)"
    if isinstance(data, dict):
        if name == "list_projects":
            return f"list_projects — {data.get('count', 0)} project(s) on the board"
        if name == "create_project":
            pr = data.get("project") or {}
            return (f"create_project — opened existing “{pr.get('name', '')}”" if data.get("existing")
                    else f"create_project — started “{pr.get('name', args.get('name', ''))}”")
        if name == "rename_project" and data.get("name"):
            return f"rename_project — renamed to “{data['name']}”"
        if name == "open_project":
            return (f"open_project — opened “{(data.get('project') or {}).get('name', '')}”" if data.get("opened")
                    else f"open_project — {len(data.get('matches') or [])} projects match, need a choice")
        if name == "list_library":
            t = data.get("templates") or {}
            return (f"list_library — {len(data.get('bidsheets') or [])} bid sheet(s), "
                    f"{sum(len(v) for v in t.values())} template(s)")
        if name == "preview_estimate_template":
            return "preview_estimate_template — previewed what the template would change (nothing changed)"
        if name == "apply_estimate_template":
            return f"apply_estimate_template — applied, {data.get('applied', 0)} change(s) written"
        if name == "add_attachments_to_project":
            pages = (data.get("estimate") or {}).get("pages")
            return (f"add_attachments_to_project — saved {len(data.get('saved') or [])} PDF(s) as plans"
                    + (f", {pages} page(s)" if pages else ""))
        if name == "start_parse":
            if data.get("started"):
                return "start_parse — reading the plans (runs in the background)"
            return "start_parse — not started yet, waiting for your go" if data.get("needs_go") else "start_parse — not started (needs a choice)"
        if name == "parse_status":
            return f"parse_status — {data.get('state', 'idle')}" + (f": {data['message']}" if data.get("message") else "")
        if name == "verify_takeoff":
            return f"verify_takeoff — {data.get('status', 'unknown')}; {data.get('coverage', {}).get('checked', 0)} shape(s) checked; workflow remains ungraded"
        if name == "symbol_sweep":
            t = data.get("totals") or {}
            seed=data.get('seed') or {}
            engine=('Precise (beta)' if seed.get('affine') else 'v2 (affine off)') if seed.get('engine')=='v2' else 'Standard'
            if data.get("partial") and data.get("reason"):
                return f"symbol_sweep — partial: {data.get('reason', 'analysis stopped')} — {engine}; no complete count; nothing written"
            return (f"symbol_sweep — {t.get('matches', 0)} match(es), {t.get('withheld', 0)} withheld "
                    f"on {len(data.get('sheets') or [])} sheet(s) — {engine}; nothing written")
        if name == "propose_symbol_count":
            if data.get("refused"):
                return "propose_symbol_count — refused, nothing written"
            return f"propose_symbol_count — {data.get('proposed', 0)} count marker(s) proposed, pencil awaiting Accept"
        if name == "trace_line":
            if data.get('guided_requested'):
                guided=data.get('guided_candidate') or {}
                if guided.get('candidate_id'):
                    return f"trace_line — guided {guided.get('length_ft')} LF candidate; primary run unchanged — nothing written"
                return "trace_line — guided bounds unresolved; no candidate issued; primary run is not the requested scope"
            if data.get("proposed"):
                return f"trace_line — {data.get('summary', 'run')} staged as pencil, awaiting Accept"
            return f"trace_line — {data.get('summary', 'run traced')} — nothing written"
        if name == "get_wall_model":
            return f"get_wall_model — {len(data.get('walls') or [])} wall(s) read"
        if name == "get_plan_index":
            g = data.get("graph") or {}
            queued = int(data.get("files_queued") or 0)
            return (f"get_plan_index — {data.get('pages_indexed', 0)}/{data.get('pages_total', 0)} pages indexed"
                    + (f", {queued} file(s) still queued" if queued else "")
                    + ("" if data.get("pages_total_known", True) else ", total not final")
                    + (f", {g.get('tables', 0)} schedule(s)" if g else "") + f" ({data.get('state', '')})")
        if name == "get_sheet_graph":
            if "tables" in data and "part" not in data:
                return f"get_sheet_graph — {len(data.get('tables') or [])} schedule(s)"
            return f"get_sheet_graph — {data.get('total', 0)} {data.get('part', 'item')}"
        if name == "read_room_finish_schedule":
            return f"read_room_finish_schedule — {data.get('note', '')}"
        if name == "reconcile_rooms":
            return f"reconcile_rooms — {data.get('note', '')}"
        if name in RECEIPT_TOOLS and "proposed_count" in data and data.get("status") not in ("running", "queued"):
            return receipt_line(name, args, data)
    if name == "set_project_library":
        return "set_project_library — " + ", ".join(f"{k}: {args[k] or 'company default'}"
                                                   for k in ("bidsheet", "estimate", "proposal", "rfi") if k in args)
    if name == "set_roll_setup":
        return f"set_roll_setup — wrote the roll spec on {args.get('condition_id', '')}"
    if name == "set_alternate":
        return f"set_alternate — {args.get('label') or args.get('id') or ''}"
    if name == "list_alternates" and isinstance(data, dict):
        return f"list_alternates — {len(data.get('priced') or [])} alternate(s) priced"
    if name == "set_multiplier":
        return (f"set_multiplier — ×{args.get('multiplier', '')} on "
                f"{args.get('condition_id') or args.get('tag') or ''}")
    if isinstance(data, dict) and data.get("status") == "running":
        # a background job that has not finished (2026-10-25: ten electrical_takeoff steps all read "done" while the
        # job ran on for minutes)
        return f"{name} — still running on the server"
    return f"{name} — done"


def ui_link(name: str, args: dict | None, result: dict | None, project_id: str = "") -> dict | None:
    """What the assistant panel can offer as a click after a tool ran: the canvas
    opened at the sheet where proposals landed (they still need a human Accept
    there), the download a binary export produced, the project a workspace tool
    just opened (the panel follows it), or the parse a start_parse kicked off (the
    panel shows its progress). None when there is nothing to open. Never trusted
    for authorization — the link is just a route in the app."""
    args = args or {}
    data = (result or {}).get("json")
    spec = BY_NAME.get(name) or {}
    if name == 'review_saved_workflow' and isinstance(data, dict) and data.get('status') == 'human_review_required':
        return {'kind': 'workflow_review', 'project_id': project_id,
                'workflow_id': data['workflow']['id'], 'workflow_revision': data['workflow']['revision']}
    if name == "preview_library_import" and isinstance(data, dict) and data.get("preview_id"):
        # the Import button under the preview: the person's own click commits it (library_intake.import_preview); the card
        # shows the rows as they will land and what still needs the person's answer
        return {"kind": "library_import", "intake_id": data["intake_id"], "preview_id": data["preview_id"],
                "sheet": data.get("sheet", ""), "import_kind": data.get("kind", ""), "added": data.get("added", 0),
                "changed": data.get("changed", 0), "unchanged": data.get("unchanged", 0),
                "error_count": data.get("error_count", 0), "can_import": bool(data.get("can_import")),
                "questions": [q.get("title") for q in data.get("questions") or []][:8],
                "left_out": sum(int(q.get("row_count") or 0) for q in data.get("answered") or [] if q.get("type") == "left_out"),
                "rows": [{k: r.get(k) for k in ("name", "code", "unit", "unit_cost", "base_wage", "rate", "category", "state")
                          if r.get(k) not in (None, "")} for r in (data.get("staged") or [])[:40]],
                "rows_more": int(data.get("staged_more") or 0) + max(0, len(data.get("staged") or []) - 40)}
    if name == "draft_library_assemblies" and isinstance(data, dict) and any(d.get("ok") for d in data.get("drafts") or []):
        return {"kind": "library_assemblies", "intake_id": data["intake_id"],
                "drafts": [{"index": d["index"], "name": d.get("name") or "Assembly"} for d in data["drafts"] if d.get("ok")]}
    if name == "propose_inbox_action" and isinstance(data, dict) and isinstance(data.get("action"), dict) \
            and data["action"].get("state") == "proposed":
        # the person confirms it in the Inbox (inbox_actions.execute refuses the assistant)
        return {"kind": "inbox_action", "message_id": data.get("message_id") or args.get("message_id", ""),
                "action": data["action"].get("kind", ""), "title": data["action"].get("title", "")}
    if name == "correct_record" and isinstance(data, dict) and data.get("review_card"):
        # the person confirms it (POST /record/correct with request_id refuses the assistant)
        return {"kind": "record_correction", "project_id": project_id, **data["review_card"]}
    from assistant_citations import source_link
    citations = source_link(name, args, data, project_id)
    if citations:
        return citations
    if name == "verify_takeoff" and isinstance(data, dict):
        return {"kind": "quantity_check", "project_id": project_id, "artifact_id": data["artifact_id"],
                "status": data["status"], "checked": data["coverage"]["checked"], "pending_review": data["pending_review"]}
    if name == "find_doors" and isinstance(data, dict) and data.get("status") == "ok" and project_id:
        # the door detector's finds open the Doors suite: the door schedule in the split, each door's swing on the plan
        # (owner 2026-12-01: "the Doors UI looks nothing like the split screen where the door swings were highlighted")
        return {"kind": "open_suite", "project_id": project_id, "suite": "doors",
                "sheet_id": data.get("sheet_id") or args.get("sheet_id") or ""}
    if name == "run_takeoff" and isinstance(data, dict) and data.get("status") and data.get("status") not in ("unknown_trade", "not_run"):
        # the run's result card (components/assistant/RunResultCard.jsx): the receipt's own parts, not the prose
        from procedures import receipt as receipt_mod
        return {"kind": "takeoff_result", "project_id": project_id, **receipt_mod.view(data)}
    if name in ("create_project", "open_project") and (result or {}).get("project_id"):
        pr = (data or {}).get("project") or {}
        return {"kind": "project", "project_id": result["project_id"], "name": pr.get("name") or ""}
    if name in ("floor_model_start", "floor_model_status") and isinstance(data, dict) and data.get("job_id") and project_id \
            and data.get("status") in ("queued", "running"):
        # The chat shows a progress card that follows the job until the rooms are back (floor_model_api.job_progress).
        return {"kind": "floor_job", "project_id": project_id, "job_id": data["job_id"],
                "sheet_id": data.get("sheet_id") or args.get("sheet_id") or ""}
    if name == "draft_company_setup" and isinstance(data, dict) and data.get("opened"):
        return {"kind": "company_setup", "draft": data.get("draft") or {}}
    if name == "start_parse" and isinstance(data, dict) and data.get("started") and project_id:
        return {"kind": "parse", "project_id": project_id}
    if name == "open_sheet" and isinstance(data, dict) and data.get("opened") and project_id:
        return {"kind": "open_sheet", "project_id": project_id, "sheet_id": data.get("sheet_id") or args.get("sheet_id") or ""}
    if name == "propose_candidates" and isinstance(data, dict) and data.get("proposed") and not data.get("replayed"):   # a replay adds no shapes: never count it twice
        sheets = data.get("sheet_ids") or []
        return {"kind": "canvas", "count": data["proposed"], **({"sheet_id": sheets[0]} if len(sheets) == 1 else {})}
    if name in ("get_candidate", "get_candidate_image") and isinstance(data, dict):
        sheet = data.get("sheet_id") or (data.get("candidate") or {}).get("sheet_id")
        return {"kind": "source", "sheet_id": sheet} if sheet else None
    if isinstance(data, dict) and data.get("proposal_saved") and data.get("pending_proposals") and project_id:
        # an estimate write the agent made in pencil (main._collaboration_actor): the person keeps or dismisses it in the
        # reply's card (EstimateChangesCard), the same review as the project's "waiting for review" list
        return {"kind": "estimate_proposals", "project_id": project_id,
                "proposal_ids": [str(i) for i in data["pending_proposals"]][:200]}
    if spec.get("kind") == "binary" and isinstance(data, dict) and data.get("download_path"):
        return {"kind": "download", "path": data["download_path"], "filename": data.get("filename") or "download"}
    if spec.get("kind") != "pencil" or not isinstance(data, dict):
        return None
    count = 0
    sheet = ""
    if name in ("propose_takeoff", "propose_floor_from_walls"):
        shapes = [s for s in (args.get("shapes") or []) if isinstance(s, dict)]
        # refused rings never landed: count only what the route says it added
        count = int(data.get("proposed") or 0) if name == "propose_floor_from_walls" else int(data.get("proposed") or len(shapes) or 0)
        sheets = {s.get("sheet_id") for s in shapes if s.get("sheet_id")}
        sheet = next(iter(sheets)) if len(sheets) == 1 else ""
    elif name in ("detect_rooms", "derive_base", "derive_transitions", "trace_line", "trace_open_area", "detect_pours"):
        count = int(data.get("proposed") or 0)
        sheet = args.get("sheet_id") or ""
    elif name == "propose_symbol_count":
        count = int(data.get("proposed") or 0)
        sheet = args.get("sheet_id") if not (args.get("sheet_ids") or args.get("scope") == "all") else ""
    if count <= 0:
        return None
    return {"kind": "canvas", "count": count, "sheet_id": sheet}


def result_text(payload: Any, limit: int) -> str:
    """JSON for the model; oversized generic results have explicit omissions."""
    try:
        text = json.dumps(payload, indent=1, default=str)
    except (TypeError, ValueError):
        text = str(payload)
    if len(text) <= limit:
        return text
    # Whitespace is not evidence. Preserve a whole result when lossless compact
    # JSON fits the same allowance before sampling away price/source rows.
    try:
        compact_text = json.dumps(payload, separators=(",", ":"), default=str)
        if len(compact_text) <= limit:
            return compact_text
    except (TypeError, ValueError):
        pass
    if isinstance(payload, dict) and isinstance(payload.get("steps"), list) and "procedure" in payload:
        # a takeoff receipt keeps its reply text, every quantity row and the scale's provenance (procedures/receipt.py)
        from procedures import receipt as receipt_mod
        view = receipt_mod.model_view(payload, limit)
        if view is not None:
            return view
    if isinstance(payload, dict) and isinstance(payload.get("doors"), dict) and "install_items" in payload:
        import doors_windows_takeoff
        view = doors_windows_takeoff.model_view(payload, limit)
        if view is not None:
            return view
    if isinstance(payload,dict) and payload.get('schema') == 'opentakeoff.drawing_links.v1':
        from agent_runtime.result_projection import drawing_links_json
        return drawing_links_json(payload, limit)
    if isinstance(payload,dict) and isinstance(payload.get('indexed_rows'),list):
        from agent_runtime.result_projection import indexed_code_json
        source_view = indexed_code_json(payload,limit)
        if source_view is not None:return source_view
    if isinstance(payload,dict) and isinstance(payload.get('lines'),list):
        from agent_runtime.result_projection import cited_lines_json
        source_view = cited_lines_json(payload,limit)
        if source_view is not None:return source_view
    if isinstance(payload,dict) and isinstance(payload.get('line_price_sources'),list):
        # A sampled line table must not bury the financial summary or leave the
        # executor guessing how to obtain later source evidence.
        brief={k:payload[k] for k in ('currency','rev','stub','source','pricing_feed_source',
            'freeze','totals','totals_precision','display_total_reconciliation','line_status_counts',
            'sample_rate_rows','sample_rate_rows_contributing_cost','note') if k in payload}
        brief.update(schema='opentakeoff.priced_summary.v1',line_price_sources_omitted=True,
            line_price_sources_total=payload.get('line_price_sources_total',len(payload['line_price_sources'])),
            next_tool={'name':'estimate_summary','arguments':{'line_offset':0,'line_limit':5}},
            crew_audit_tool={'name':'estimate_summary','arguments':{'line_role':'labor','line_limit':5}},
            evidence_required='Source rows are omitted. Read the relevant pages and follow next_offset before asserting rate provenance or absence of crew bindings.')
        rendered=json.dumps(brief,separators=(',',':'),default=str)
        if len(rendered)<=limit:return rendered
    if isinstance(payload,dict) and payload.get('schema')=='opentakeoff.priced_line_sources.v1':
        page={**payload,'lines':list(payload['lines'])}
        while len(page['lines'])>1:
            page['lines']=page['lines'][:len(page['lines'])//2]
            page['next_offset']=page['offset']+len(page['lines']);page['has_more']=True
            page['model_page_shortened']=True
            rendered=json.dumps(page,separators=(',',':'))
            if len(rendered)<=limit:return rendered
        blocked = {'schema':payload['schema'],'summary_only':True,'offset':payload['offset'],
            **{key:payload[key] for key in ('pricing_revision','rev') if key in payload},
            'blocked_line_id':page['lines'][0].get('id') if page['lines'] else None,
            'has_more':True,'next_offset':payload['offset'],
            'reason':'A complete priced line exceeds this model response allowance; inspect the project estimate before relying on it.'}
        if page['lines'] and payload.get('pricing_revision'):
            from agent_runtime.record_text import recovery
            blocked['next_tool'] = recovery('estimate_summary', {
                'line_offset':payload['offset'], 'line_limit':payload.get('limit',5),
                **payload.get('filters',{}), 'live':payload.get('live',False),
                'expected_pricing_revision':payload['pricing_revision']}, page['lines'][0])
            blocked['reason'] = 'A complete priced line exceeds the allowance; follow next_tool for exact JSON fragments. No line was skipped.'
        if len(json.dumps(blocked)) > limit and 'next_tool' in blocked:
            blocked.pop('next_tool')
            blocked['reason'] = 'A complete priced line exceeds this model response allowance; inspect the project estimate before relying on it.'
        return json.dumps(blocked)
    if isinstance(payload, dict) and payload.get("schema") == "opentakeoff.tool_catalog.v1":
        page = {**payload, "tools": list(payload["tools"])}
        while page["tools"]:
            page["tools"].pop()
            page["next_offset"] = page["offset"] + len(page["tools"])
            page["truncated"] = True
            rendered = json.dumps(page, separators=(",", ":"))
            if len(rendered) <= limit:
                if not page["tools"]:
                    page["reason"] = "A complete tool schema exceeds the model result allowance; use a smaller page or inspect the catalog API."
                return json.dumps(page, separators=(",", ":"))
    if isinstance(payload, dict) and isinstance(payload.get("matches"), list) and isinstance(payload.get("coverage"), dict):
        from agent_runtime.result_projection import cited_table_json
        table_view = cited_table_json(payload, limit)
        if table_view is not None:
            return table_view
        # Preserve all requested cells; omit only an exactly duplicated map.
        # Large tables must be paged, not silently reduced to the first sheets/rows.
        compact = {**payload, "matches": []}
        for match in payload["matches"]:
            if not isinstance(match, dict) or not isinstance(match.get("row"), dict):
                compact["matches"].append(match)
                continue
            row = dict(match["row"])
            if row.get("cells") == row.get("all_cells") and "all_cells" in row:
                row.pop("all_cells")
                row["all_cells_same_as_cells"] = True
            compact["matches"].append({**match, "row": row})
        rendered = json.dumps(compact, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        if len(rendered) <= limit:
            return rendered
    if isinstance(payload, dict) and "analysis_id" in payload and isinstance(payload.get("candidates"), list):
        page = dict(payload)
        rows = list(page["candidates"])
        while rows:
            page["candidates"] = rows
            end = page["offset"] + len(rows)
            page.update(has_more=end < page["total"], next_offset=end if end < page["total"] else None)
            rendered = json.dumps(page, separators=(",", ":"))
            if len(rendered) <= limit:
                return rendered
            rows = rows[:len(rows) // 2]
        return json.dumps({"analysis_id": payload["analysis_id"], "offset": payload["offset"], "summary_only": True,
                           "next": "Read list_candidates with limit=1 at this offset; the current page metadata exceeded the result budget."})
    if isinstance(payload, dict) and payload.get("operation_id") and payload.get("candidate_ids"):
        brief = {k: payload[k] for k in ("operation_id", "ok", "proposed", "pending_review", "rev", "replayed", "verification") if k in payload}
        brief.update(summary_only=True, next="Use candidate analysis pages to inspect submitted shape IDs and current annotations to verify review status. The receipt records original effects.")
        return json.dumps(brief, separators=(",", ":"))
    if isinstance(payload, dict) and payload.get("candidate_mode") and payload.get("analysis_id"):
        # Return valid, actionable JSON instead of cutting through an ID list.
        def bounded(value):
            if isinstance(value, list):
                return {"total": len(value), "sample": [bounded(item) for item in value[:5]], "sample_only": len(value) > 5}
            if isinstance(value, dict):
                return {k: bounded(v) for k, v in list(value.items())[:30]}
            return value[:200] if isinstance(value, str) else value
        brief = {k: bounded(payload[k]) for k in ("analysis_id", "candidate_count", "candidate_mode", "seed", "engine", "totals", "guided_requested", "guided_candidate", "partial", "coverage", "reason", "message", "note", "metrics", "skipped", "remaining", "unmatched") if k in payload}
        brief.update(summary_only=True, next=(payload.get("next") or "No candidates were issued; inspect the failure and source before reanalysis.") if payload.get("candidate_count") == 0 else "Use list_candidates with this analysis_id, then follow next_offset while has_more. Geometry stays on the server; coverage warnings still apply.")
        return json.dumps(brief, separators=(",", ":"))
    from agent_runtime.result_projection import bounded_json, schedule_rows_json
    rows_view = schedule_rows_json(payload, limit)
    if rows_view is not None:
        return rows_view
    return bounded_json(payload, limit, len(text))
