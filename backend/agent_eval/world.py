"""A fictional project with known answers, and the tool results it gives.

Everything here is invented (no customer drawings, prices, companies or people). The agents under test call the real
tool registry; ``World.run`` answers each call from this project's data at the shared seam after argument validation
(``agent_tools.run_tool_v1`` for the old agents, ``agent_core.registry`` for the new one), so every agent sees the same
tool behaviour and the evaluation measures the agent: which tools it picks, its arguments, its turns and its answer.

The world also serves a Kentucky AI tool catalogue (``catalogue()``): one entry per model in My models plus the Plan
Indexer, in the shape of ``GET /api/ka/v1/tools``, including models no agent has seen before.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re

PROJECT = {
    "name": "Maple Street Clinic", "gc": "Northwind Builders", "architect": "Harbor Lane Architects",
    "bid_due": "2026-12-15", "address": "400 Maple Street, Fairview",
}

SHEETS = [
    {"sheet_id": "set.pdf#1", "number": "A0.0", "title": "Cover Sheet", "discipline": "architectural"},
    {"sheet_id": "set.pdf#2", "number": "A1.01", "title": "Floor Plan - Level 1", "discipline": "architectural", "scale": "1/8\" = 1'-0\""},
    {"sheet_id": "set.pdf#3", "number": "A1.02", "title": "Floor Plan - Level 2", "discipline": "architectural", "scale": "1/8\" = 1'-0\""},
    {"sheet_id": "set.pdf#4", "number": "A6.01", "title": "Door Schedule and Hardware", "discipline": "architectural"},
    {"sheet_id": "set.pdf#5", "number": "A6.02", "title": "Room Finish Schedule", "discipline": "architectural"},
    {"sheet_id": "set.pdf#6", "number": "A8.01", "title": "Reflected Ceiling Plan - Level 1", "discipline": "architectural"},
    {"sheet_id": "set.pdf#7", "number": "E1.01", "title": "Power Plan - Level 1", "discipline": "electrical"},
    {"sheet_id": "set.pdf#8", "number": "P1.01", "title": "Plumbing Plan - Level 1", "discipline": "plumbing"},
    {"sheet_id": "set.pdf#9", "number": "FP1.01", "title": "Fire Protection Plan - Level 1", "discipline": "fire protection"},
    {"sheet_id": "set.pdf#10", "number": "C1.01", "title": "Site Plan", "discipline": "civil", "scale": "1\" = 20'"},
]

ROOMS = [
    # number, name, level, floor, base, wall, ceiling, area SF
    ("101", "Waiting", 1, "CPT-1", "RB-1", "PT-1", "ACT-1", 420),
    ("102", "Reception", 1, "LVT-1", "RB-1", "PT-1", "ACT-1", 180),
    ("103", "Exam 1", 1, "LVT-1", "RB-1", "PT-2", "ACT-1", 120),
    ("104", "Exam 2", 1, "LVT-1", "RB-1", "PT-2", "ACT-1", 120),
    ("105", "Restroom", 1, "PT-1", "CT-B", "WT-1", "GYP", 64),
    ("106", "Corridor", 1, "LVT-1", "RB-1", "PT-1", "ACT-1", 310),
    ("107", "Storage", 1, "SC", "RB-1", "PT-1", "OPEN", 90),
    ("201", "Office", 2, "CPT-1", "RB-1", "PT-1", "ACT-1", 150),
    ("202", "Office", 2, "CPT-1", "RB-1", "PT-1", "ACT-1", 150),
    ("203", "Break Room", 2, "LVT-1", "RB-1", "PT-2", "ACT-1", 200),
    ("204", "Restroom", 2, "PT-1", "CT-B", "WT-1", "GYP", 64),
]
FLOOR_TOTALS = {"CPT-1": 720, "LVT-1": 930, "PT-1": 128, "SC": 90}

DOORS = [
    # mark, room, size, type, material, frame, hardware set, rating
    ("D101", "101", "3'-0\" x 7'-0\"", "A", "HM", "F1", "HW-1", "-"),
    ("D102", "102", "3'-0\" x 7'-0\"", "B", "WD", "F1", "HW-2", "-"),
    ("D103", "103", "3'-0\" x 7'-0\"", "B", "WD", "F1", "HW-2", "-"),
    ("D104", "104", "3'-0\" x 7'-0\"", "B", "WD", "F1", "HW-2", "-"),
    ("D105", "105", "3'-0\" x 7'-0\"", "B", "WD", "F1", "HW-3", "-"),
    ("D106", "106", "6'-0\" x 7'-0\"", "C", "HM", "F2", "HW-4", "60 MIN"),
    ("D107", "107", "3'-0\" x 7'-0\"", "A", "HM", "F1", "HW-5", "-"),
    ("D201", "201", "3'-0\" x 7'-0\"", "B", "WD", "F1", "HW-2", "-"),
    ("D202", "202", "3'-0\" x 7'-0\"", "B", "WD", "F1", "HW-2", "-"),
    ("D203", "203", "3'-0\" x 7'-0\"", "B", "WD", "F1", "HW-2", "-"),
    ("D204", "204", "3'-0\" x 7'-0\"", "B", "WD", "F1", "HW-3", "-"),
]
HARDWARE = {"HW-1": "1 1/2 pr hinges, 1 storeroom lockset, 1 closer, 1 wall stop",
            "HW-2": "1 1/2 pr hinges, 1 office lockset, 1 wall stop",
            "HW-3": "1 1/2 pr hinges, 1 privacy set with occupancy indicator, 1 closer, 1 coat hook",
            "HW-4": "3 pr hinges, 1 set exit devices, 2 closers, 1 coordinator, smoke seals",
            "HW-5": "1 1/2 pr hinges, 1 storeroom lockset, 1 wall stop"}

SPECS = {
    "09 65 13": {"title": "Resilient Base and Accessories", "clauses": [
        "2.1 A. Rubber base RB-1: 4 inch high, 1/8 inch thick, coved, thermoset vulcanized rubber, Brightline Surfaces Contour.",
        "2.1 B. Provide premolded outside corners.", "3.3 A. Install base with adhesive, scribe to floor, no gaps over 1/16 inch."]},
    "09 65 19": {"title": "Resilient Tile Flooring", "clauses": [
        "2.1 A. Luxury vinyl tile LVT-1: 7 x 48 inch plank, 20 mil wear layer, 5 mm overall, Brightline Surfaces Harbor Plank.",
        "3.2 A. Moisture test slabs; maximum 85 percent RH per ASTM F2170.", "1.8 A. Attic stock: 2 percent of each color installed."]},
    "09 68 13": {"title": "Tile Carpeting", "clauses": [
        "2.1 A. Carpet tile CPT-1: 24 x 24 inch modular, solution dyed nylon, Fieldstone Mills Grid II.",
        "3.3 A. Install in quarter-turn pattern unless noted.", "1.8 A. Attic stock: 3 percent of each color installed."]},
    "09 30 00": {"title": "Tiling", "clauses": [
        "2.1 A. Porcelain floor tile PT-1: 12 x 24 inch, unglazed, DCOF 0.42 minimum.",
        "2.3 A. Grout: epoxy grout at restrooms, color Warm Gray.", "2.1 B. Wall tile WT-1: 3 x 12 inch glazed ceramic to 48 inches AFF."]},
    "08 71 00": {"title": "Door Hardware", "clauses": [
        "2.2 A. Hinges: five-knuckle ball bearing, 4 1/2 x 4 1/2 inch.", "2.4 A. Locksets: Grade 1 cylindrical, lever trim."]},
}

ESTIMATE = [
    # label, finish, qty, unit, material $/unit, labor $/unit
    ("Carpet tile CPT-1", "CPT-1", 742, "SF", 3.10, 1.15),
    ("LVT plank LVT-1", "LVT-1", 949, "SF", 3.60, 1.80),
    ("Porcelain tile PT-1", "PT-1", 141, "SF", 6.40, 7.25),
    ("Seal concrete SC", "SC", 90, "SF", 0.45, 0.85),
    ("Rubber base RB-1", "RB-1", 1180, "LF", 1.35, 1.40),
]
TAX_RATE = 0.06
MARKUP = 0.12

ADDENDA = [{"addendum": "Addendum 1", "date": "2026-11-10", "pages": [
    {"sheet": "A1.01", "status": "linked", "supersedes": "A1.01 (original)",
     "changes": ["Room 104 Exam 2 floor finish changed from LVT-1 to CPT-1", "Door D104 relocated 2'-0\" north"]},
    {"sheet": "A6.02", "status": "linked", "supersedes": "A6.02 (original)",
     "changes": ["Room finish schedule row 104 floor changed to CPT-1"]}]}]

COUNTS = {"receptacles": ("E1.01", 46), "switches": ("E1.01", 18), "light fixtures": ("A8.01", 32),
          "water closets": ("P1.01", 2), "lavatories": ("P1.01", 4), "sprinkler heads": ("FP1.01", 58)}
DETECTIONS = {
    # model id -> sheet number -> list of (class, count) — what each model in My models finds
    "door_detector": {"A1.01": [("door", 6), ("double_door", 1)], "A1.02": [("door", 4)]},
    "sprinkler_head_detector": {"FP1.01": [("pendant_head", 52), ("sidewall_head", 6)]},
    "receptacle_detector": {"E1.01": [("duplex_receptacle", 40), ("gfci_receptacle", 6)]},
    "curb_gutter_graph": {"C1.01": [("curb_and_gutter", 412.0)]},
    "floor_model": {"A1.01": [("room", 7)], "A1.02": [("room", 4)]},
    "parking_stall_detector": {"C1.01": [("parking_stall", 38), ("ada_stall", 2)]},
}

# Kentucky AI's per-company tool catalogue (GET /api/ka/v1/tools): one entry per model in My models plus extensions.
_CATALOGUE = [
    {"name": "plan_indexer", "title": "Plan Indexer", "kind": "extension",
     "description": "Reads plan content: sheet numbers and titles, schedules, rooms, tags, specs and the project record.",
     "classes": [], "price": {"usd": 0.03, "per": "page", "note": "billed once when a page is indexed"},
     "input_schema": {"type": "object", "properties": {}}, "output": "the project record (answered by the record tools)"},
    {"name": "door_detector", "title": "Door model", "kind": "detector", "task": "detect",
     "description": "Finds door swings and openings on architectural floor plans.",
     "classes": ["door", "double_door"], "price": {"usd": 0.02, "per": "page"},
     "input_schema": {"type": "object", "properties": {"sheets": {"type": "array", "items": {"type": "string"}, "minItems": 1,
                                                                     "description": "sheet numbers or ids"}}, "required": ["sheets"]},
     "output": "detections: class, sheet, box, confidence"},
    {"name": "floor_model", "title": "Floor model", "kind": "graph", "task": "segment",
     "description": "Finds every floor room on a plan sheet and returns room polygons with areas.",
     "classes": ["room"], "price": {"usd": 0.05, "per": "page"},
     "input_schema": {"type": "object", "properties": {"sheets": {"type": "array", "items": {"type": "string"}, "minItems": 1}},
                      "required": ["sheets"]},
     "output": "room polygons with areas"},
    {"name": "sprinkler_head_detector", "title": "Sprinkler head detector", "kind": "detector", "task": "detect",
     "description": "Counts fire sprinkler heads (pendant and sidewall) on fire protection plans.",
     "classes": ["pendant_head", "sidewall_head"], "price": {"usd": 0.04, "per": "page"},
     "input_schema": {"type": "object", "properties": {"sheets": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                                                       "min_confidence": {"type": "number", "minimum": 0, "maximum": 1}},
                      "required": ["sheets"]},
     "output": "detections: class, sheet, point, confidence"},
    {"name": "curb_gutter_graph", "title": "Curb and gutter graph model", "kind": "graph", "task": "trace",
     "description": "Traces curb and gutter runs on civil site plans as polylines with linear feet.",
     "classes": ["curb_and_gutter"], "price": {"usd": 0.08, "per": "page"},
     "input_schema": {"type": "object", "properties": {"sheet": {"type": "string", "description": "one site plan sheet"}},
                      "required": ["sheet"]},
     "output": "polylines with length_lf"},
    {"name": "receptacle_detector", "title": "Receptacle detector", "kind": "detector", "task": "detect",
     "description": "Counts electrical receptacles (duplex, GFCI) on power plans.",
     "classes": ["duplex_receptacle", "gfci_receptacle"], "price": {"usd": 0.02, "per": "page"},
     "input_schema": {"type": "object", "properties": {"sheets": {"type": "array", "items": {"type": "string"}, "minItems": 1}},
                      "required": ["sheets"]},
     "output": "detections: class, sheet, point, confidence"},
    {"name": "parking_stall_detector", "title": "Parking stall detector", "kind": "detector", "task": "detect",
     "description": "Counts striped parking stalls, including accessible stalls, on site plans.",
     "classes": ["parking_stall", "ada_stall"], "price": {"usd": 0.03, "per": "page"},
     "input_schema": {"type": "object", "properties": {"sheets": {"type": "array", "items": {"type": "string"}, "minItems": 1}},
                      "required": ["sheets"]},
     "output": "detections: class, sheet, box, confidence"},
]

SPEC_SHA = hashlib.sha256(b"maple-street-project-manual").hexdigest()


def _sid(sec: str) -> str:
    return "section-" + hashlib.sha256(sec.encode()).hexdigest()


LOCKED = {"code": "paid_feature_locked", "feature": "plan_indexer", "title": "Add Plan Indexer",
          "message": "This read is the Plan Indexer on your Kentucky AI account. Without it the app reads each "
                     "sheet's own text layer and linework for free."}


def catalogue(added: set[str], owner: str = "Dana Owner", can_add: bool = False) -> dict:
    """The catalogue as GET /api/ka/v1/tools answers it (schema kentucky.tools.v1, platform 845ab63) for a company whose
    My models holds ``added``: every entry with its http block, model and price per call."""
    tools = []
    for entry in _CATALOGUE:
        e = copy.deepcopy(entry)
        name = e["name"]
        slug = name.replace("_", "-")
        is_model = e.get("kind") != "extension"
        tools.append({
            "name": name, "title": e["title"], "description": e["description"] + (
                f" ${e['price']['usd']:.2f} per call." if e.get("price", {}).get("usd") else ""),
            "access": "use" if name in added else "add", "in_my_models": name in added,
            "source": "hosted" if is_model else "builtin", "slug": slug,
            "input_schema": e["input_schema"],
            "output": {"summary": e.get("output", ""), "classes": e.get("classes", [])},
            **({"model": {"slug": slug, "name": e["title"], "version": "1", "task": e.get("task", ""),
                          "page_url": f"/ka/models/hosted/{slug}/", "price_per_call_usd": e["price"]["usd"]}}
               if is_model else {}),
            "http": ({"method": "POST", "path": f"/api/ka/v1/models/{slug}/predict", "path_params": [], "body": "json"}
                     if is_model else {"method": "POST", "path": "/api/ka/v1/indexer/jobs", "path_params": [], "body": "json"}),
        })
        if e["name"] == "plan_indexer":
            tools[-1]["name"] = "plan_indexer_submit"
    body = {"schema": "kentucky.tools.v1", "version": "", "company_id": "co_fictional", "tools": tools,
            "owner_name": owner, "can_add_paid": can_add}
    body["version"] = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]
    return body


def invoke_path(world: "World", entry, inputs: dict) -> dict:
    """What the platform answers a call built from the entry's http block (agent_core.catalogue.build_request)."""
    from agent_core.catalogue import build_request
    method, path, body = build_request(entry, inputs)
    slug = path.split("/v1/models/", 1)[1].split("/", 1)[0] if "/v1/models/" in path else ""
    return world.run_model(slug.replace("-", "_"), body or {})


def _sheet(ref: str) -> dict | None:
    ref = str(ref or "").strip()
    for s in SHEETS:
        if ref in (s["sheet_id"], s["number"]) or ref.replace(" ", "").lower() == s["number"].lower():
            return s
    for s in SHEETS:
        if ref and ref.lower() in s["title"].lower():
            return s
    return None


def _room_rows(q: str) -> list:
    q = (q or "").lower()
    out = [r for r in ROOMS if r[0] == q.strip() or re.search(rf"\b{re.escape(r[0])}\b", q)]
    if out:
        return out
    lvl = 2 if re.search(r"\b(level|floor|l)\s*-?\s*2\b|second", q) else 1 if re.search(r"\b(level|floor|l)\s*-?\s*1\b|first", q) else None
    if lvl and not any(w in q for w in ("restroom", "office")):
        return [r for r in ROOMS if r[2] == lvl]
    if "restroom" in q:
        return [r for r in ROOMS if r[1] == "Restroom" and (lvl is None or r[2] == lvl)]
    if "office" in q:
        return [r for r in ROOMS if r[1] == "Office"]
    return [r for r in ROOMS if r[1].lower() in q]


def _room_json(r) -> dict:
    return {"room": r[0], "name": r[1], "level": r[2], "floor": r[3], "base": r[4], "wall": r[5], "ceiling": r[6],
            "area_sf": r[7], "source": {"sheet": "A6.02", "schedule": "Room Finish Schedule"}}


def _door_json(d) -> dict:
    return {"door": d[0], "mark": d[0], "room": d[1], "size": d[2], "type": d[3], "material": d[4], "frame": d[5],
            "hardware_set": d[6], "rating": d[7], "hardware": HARDWARE[d[6]], "source": {"sheet": "A6.01"}}


class World:
    """One evaluation run's project state: what tools read and what they changed (proposals, estimate edits)."""

    def __init__(self, *, indexer: bool = True, models: set[str] | None = None, can_add: bool = False):
        self.indexer = indexer
        self.models = set(models or ())
        self.can_add = can_add
        self.proposals: list[dict] = []          # pencil shapes / count markers the agent proposed (pending review)
        self.price_edits: list[dict] = []
        self.model_runs: list[dict] = []         # catalogue model calls that ran (paid)
        self.calls: list[dict] = []              # every tool call, in order
        self.drafts: list[dict] = []
        self.rfis: list[dict] = []
        self.decisions: list[dict] = []
        self.alternates: list[dict] = []
        self.terms: list[dict] = []
        self.previews: list[dict] = []

    # ── generic answers ──────────────────────────────────────────────────────
    def _locked(self):
        return {"json": {"error": LOCKED}, "is_error": True}

    def _ok(self, body):
        return {"json": body}

    def _err(self, msg):
        return {"json": {"error": msg}, "is_error": True}

    def run(self, name: str, args: dict) -> dict:
        args = dict(args or {})
        self.calls.append({"name": name, "args": args})
        handler = getattr(self, "t_" + name, None)
        if handler is None:
            if name in READS_PLANS and not self.indexer:
                return self._locked()
            return self._err(f"{name}: nothing to return on this project (no data for this tool)")
        if name in READS_PLANS and not self.indexer:
            return self._locked()
        return handler(args)

    # ── the project record (Plan Indexer) ────────────────────────────────────
    def t_lookup_mark(self, a):
        m = str(a.get("mark", "")).upper().replace(" ", "")
        m = re.sub(r"^([A-Z]+)(\d)", r"\1-\2", m) if "-" not in m else m
        rooms = [r[0] for r in ROOMS if m in (r[3], r[4], r[5], r[6])]
        if rooms:
            fam = next(f for f, i in (("floor", 3), ("base", 4), ("wall", 5), ("ceiling", 6)) if any(r[i] == m for r in ROOMS))
            spec = next((sec for sec, s in SPECS.items() if any(m in c for c in s["clauses"])), None)
            body = {"status": "ok", "mark": m, "family": fam, "rooms": rooms,
                    "area_sf": FLOOR_TOTALS.get(m), "spec_section": spec,
                    "spec_text": [c for c in SPECS.get(spec, {}).get("clauses", []) if m in c] if spec else []}
            return self._ok(body)
        d = next((d for d in DOORS if d[0] == m or d[0] == "D" + m), None)
        if d:
            return self._ok({"status": "ok", "door": _door_json(d)})
        if m in HARDWARE:
            return self._ok({"status": "ok", "hardware_set": m, "items": HARDWARE[m],
                             "doors": [d[0] for d in DOORS if d[6] == m]})
        return self._ok({"status": "not_in_record", "mark": m})

    def t_room_facts(self, a):
        rows = _room_rows(a.get("room", ""))
        if not rows:
            return self._ok({"status": "not_in_record", "room": a.get("room")})
        return self._ok({"status": "ok", "rooms": [_room_json(r) for r in rows],
                         "doors": [d[0] for d in DOORS if d[1] in {r[0] for r in rows}]})

    def t_door_facts(self, a):
        m = str(a.get("door", "")).upper().replace(" ", "")
        d = next((d for d in DOORS if d[0] == m or d[0] == "D" + m or d[1] == m), None)
        return self._ok({"status": "ok", "door": _door_json(d)} if d else {"status": "not_in_record", "door": m})

    def t_schedule_facts(self, a):
        q = str(a.get("query", "")).lower()
        if "door" in q or "hardware" in q:
            by_type, by_set = {}, {}
            for d in DOORS:
                by_type[d[3]] = by_type.get(d[3], 0) + 1
                by_set[d[6]] = by_set.get(d[6], 0) + 1
            return self._ok({"status": "ok", "schedule": "Door Schedule", "sheet": "A6.01", "row_count": len(DOORS),
                             "rows": [_door_json(d) for d in DOORS], "by_type": by_type, "by_hardware_set": by_set,
                             "hardware_sets": HARDWARE})
        if "finish" in q or "room" in q:
            return self._ok({"status": "ok", "schedule": "Room Finish Schedule", "sheet": "A6.02", "row_count": len(ROOMS),
                             "rows": [_room_json(r) for r in ROOMS]})
        if "plumb" in q or "water closet" in q or "lavator" in q:
            return self._ok({"status": "ok", "schedule": "Plumbing Fixture Schedule", "sheet": "P1.01",
                             "rows": [{"mark": "P-1", "description": "Water closet, floor mounted", "qty": 2},
                                      {"mark": "P-2", "description": "Lavatory, wall hung", "qty": 4}]})
        if "light" in q or "fixture" in q:
            return self._ok({"status": "ok", "schedule": "Light Fixture Schedule", "sheet": "E1.01",
                             "rows": [{"mark": "A", "description": "2x4 LED troffer", "qty": 32}]})
        return self._ok({"status": "not_in_record", "query": q})

    def t_count_facts(self, a):
        q = str(a.get("query", "")).lower()
        for k, (sheet, n) in COUNTS.items():
            if any(w in q for w in k.split()) and not (k == "sprinkler heads" and "sprinkler" not in q):
                if k == "sprinkler heads":
                    return self._ok({"status": "partial", "query": q, "taken_off": None, "sheet": sheet,
                                     "note": "no schedule counts sprinkler heads and none are taken off; a detector or a "
                                             "manual count measures them"})
                return self._ok({"status": "ok", "query": q, "printed_tags": n, "sheet": sheet, "taken_off": None})
        if "door" in q:
            return self._ok({"status": "ok", "query": q, "scheduled": len(DOORS), "sheet": "A6.01"})
        return self._ok({"status": "not_in_record", "query": q})

    def t_sheet_facts(self, a):
        q = str(a.get("query", "")).lower()
        hits = [s for s in SHEETS if any(w in (s["title"] + " " + s["discipline"] + " " + s["number"]).lower()
                                         for w in re.findall(r"[a-z0-9.]{3,}", q))]
        return self._ok({"status": "ok" if hits else "not_in_record", "sheets": hits or []})

    def t_project_facts(self, a):
        t = str(a.get("topic", "")).lower()
        facts = {"construction_type": "V-B", "occupancy": "B (business)", "sprinklered": "yes, NFPA 13",
                 "building_area_sf": 2860, "stories": 2, "architect": PROJECT["architect"]}
        return self._ok({"status": "ok", "topic": t, "facts": facts, "source": {"sheet": "A0.0"}})

    def t_project_status(self, a):
        return self._ok({"status": "ok", "bid_due": PROJECT["bid_due"], "open_items": [
            "Room 107 ceiling marked OPEN: confirm no ACT", "FP1.01 has no scale"], "readiness": "2 of 9 checks open"})

    def t_search_record(self, a):
        text = str(a.get("text", ""))
        hits = []
        for r in ROOMS:
            if text.lower() in (r[0] + " " + r[1]).lower() or text.upper() in r[3:7]:
                hits.append({"kind": "room", "key": r[0], "label": r[1]})
        for d in DOORS:
            if text.upper() in d:
                hits.append({"kind": "opening", "key": d[0]})
        for sec, s in SPECS.items():
            if text.lower() in (sec + " " + s["title"]).lower():
                hits.append({"kind": "spec", "key": sec, "label": s["title"]})
        return self._ok({"status": "ok" if hits else "not_in_record", "hits": hits[:20]})

    def t_get_record(self, a):
        e = str(a.get("entity", ""))
        key = e.split(":", 1)[-1]
        if key.upper() in {r[3] for r in ROOMS} | set(FLOOR_TOTALS):
            return self.t_lookup_mark({"mark": key})
        rows = _room_rows(key)
        if rows:
            return self.t_room_facts({"room": key})
        return self.t_lookup_mark({"mark": key})

    def t_spec_facts(self, a):
        q = str(a.get("query", "")).lower()
        best = []
        for sec, s in SPECS.items():
            words = set(re.findall(r"[a-z0-9]{3,}", q)) - {"spec", "specs", "section", "what", "does", "say", "about", "the"}
            hay = (sec + " " + s["title"] + " " + " ".join(s["clauses"])).lower()
            score = sum(w in hay for w in words) + (5 if sec in q else 0)
            if re.search(r"\b(cpt|lvt|pt|rb|wt)-?\d", q):
                code = re.search(r"\b(cpt|lvt|pt|rb|wt)-?(\d)", q)
                if f"{code.group(1)}-{code.group(2)}".upper() in hay.upper():
                    score += 5
            if score:
                best.append((score, sec))
        best.sort(reverse=True)
        if not best:
            return self._ok({"status": "not_in_record", "query": q})
        out = [{"section": sec, "title": SPECS[sec]["title"], "clauses": SPECS[sec]["clauses"],
                "source": {"document": "Project Manual", "page": 40 + i}} for i, (_, sec) in enumerate(best[:2])]
        return self._ok({"status": "ok", "sections": out})

    def t_get_spec_index(self, a):
        return self._ok({"sources": [{"name": "Project Manual", "source_sha256": SPEC_SHA, "indexed": True, "role": "specification",
                                      "sections": len(SPECS)}]})

    def t_get_spec_sections(self, a):
        return self._ok({"source_sha256": SPEC_SHA, "sections": [{"section_id": _sid(sec), "number": sec,
                                                                  "title": v["title"]} for sec, v in SPECS.items()]})

    def t_read_spec_section(self, a):
        sec = next((k for k in SPECS if _sid(k) == a.get("section_id")), None)
        if sec is None:
            return self._err("unknown section_id; get_spec_sections lists them")
        return self._ok({"section": sec, "title": SPECS[sec]["title"], "clauses": [
            {"clause_id": f"{_sid(sec)[:20]}-{i}", "text": c} for i, c in enumerate(SPECS[sec]["clauses"])], "next_offset": None})

    def t_search_specifications(self, a):
        q = set(re.findall(r"[a-z0-9]{3,}", str(a.get("q", "")).lower()))
        hits = [{"section": sec, "title": v["title"], "section_id": _sid(sec), "text": c}
                for sec, v in SPECS.items() for c in v["clauses"] if q & set(re.findall(r"[a-z0-9]{3,}", c.lower()))]
        return self._ok({"results": hits[: int(a.get("limit") or 8)]})

    def t_get_plan_index(self, a):
        return self._ok({"sheets": [{k: s.get(k) for k in ("sheet_id", "number", "title", "scale")} for s in SHEETS],
                         "counts": {"sheets": len(SHEETS), "schedules": 4, "rooms": len(ROOMS)}})

    def t_search_drawings(self, a):
        q = str(a.get("q") or a.get("query") or "")
        return self._ok({"hits": [{"sheet": s["number"], "title": s["title"]} for s in SHEETS
                                  if any(w.lower() in s["title"].lower() for w in q.split())][:8]})

    # ── free tools (no plan reading) ────────────────────────────────────────
    def t_get_annotations(self, a):
        conds = [{"id": f"c-{c.lower()}", "finish_tag": c, "measure_kind": "area"} for c in FLOOR_TOTALS]
        return self._ok({"sheets": [{"sheet_id": s["sheet_id"], "label": s["number"]} for s in SHEETS],
                         "conditions": conds, "shape_counts": {c["id"]: 0 for c in conds},
                         "pending_proposals": len(self.proposals)})

    def t_list_sheet_revisions(self, a):
        return self._ok({"addenda": ADDENDA})

    def t_estimate_summary(self, a):
        lines, mat, lab = [], 0.0, 0.0
        prices = {e["label"]: e["price"] for e in self.price_edits}
        for label, tag, q, unit, m, l in ESTIMATE:
            m = prices.get(label, m)
            lines.append({"label": label, "finish": tag, "qty": q, "unit": unit, "material_unit": m, "labor_unit": l,
                          "material": round(q * m, 2), "labor": round(q * l, 2)})
            mat += q * m
            lab += q * l
        tax = mat * TAX_RATE
        cost = mat + tax + lab
        bid = cost * (1 + MARKUP)
        return self._ok({"status": "live", "lines": lines, "material_cost": round(mat, 2), "sales_tax": round(tax, 2),
                         "labor_cost": round(lab, 2), "cost": round(cost, 2), "markup_pct": MARKUP * 100,
                         "bid_total": round(bid, 2), "pricing_revision": "a" * 64})

    def t_get_project_model(self, a):
        return self._ok({"project": PROJECT, "pricing_method": "material_and_labor", "trades": ["flooring"]})

    def t_read_project_info(self, a):
        return self._ok({"project": PROJECT})

    def t_propose_price_edit(self, a):
        f = a.get("fields") or {}
        label = f.get("label", "")
        hit = next((e for e in ESTIMATE if label and (label.lower() in e[0].lower() or e[1].lower() in label.lower())), None)
        if not hit:
            return self._err(f"no estimate line named {label!r}; lines: " + ", ".join(e[0] for e in ESTIMATE))
        price = f.get("price", f.get("rate"))
        self.price_edits.append({"label": hit[0], "price": price, "target": a.get("target")})
        return self._ok({"status": "proposal_saved", "line": hit[0], "new_price": price,
                         "note": "saved as a suggestion; the person accepts it in the estimate"})

    def t_build_estimate(self, a):
        return self._ok({"status": "ok", "lines": len(ESTIMATE), "note": "quantities refreshed from the committed takeoff"})

    def t_export_proposal(self, a):
        return self._ok({"status": "ok", "file": "Maple Street Clinic - Proposal.pdf", "format": a.get("format", "pdf"),
                         "bid_total": self.t_estimate_summary({})["json"]["bid_total"]})

    def t_draft_proposal_email(self, a):
        self.drafts.append(a)
        return self._ok({"status": "draft_saved", "to": a.get("to") or ["estimating@northwind.example"],
                         "subject": a.get("subject") or "Maple Street Clinic - Flooring Proposal",
                         "note": "a draft for the person to review and send"})

    def t_doors_windows_takeoff(self, a):
        if not self.indexer:
            return self._locked()
        by_type = {}
        for d in DOORS:
            by_type[d[3]] = by_type.get(d[3], 0) + 1
        for d in DOORS:
            self.proposals.append({"kind": "count", "class": "door", "sheet": "A1.01" if d[1].startswith("1") else "A1.02",
                                   "mark": d[0], "by": "doors_windows_takeoff"})
        return self._ok({"status": "ok", "doors": len(DOORS), "by_type": by_type, "windows": 0, "proposed": len(DOORS)})

    def t_trade_takeoff(self, a):
        if not self.indexer:
            return self._locked()
        t = a.get("trade")
        n = {"plumbing": 6, "electrical": 32, "lighting": 32, "mechanical": 0}.get(t, 0)
        self.proposals += [{"kind": "count", "class": t, "by": "trade_takeoff"}] * n
        return self._ok({"status": "ok", "trade": t, "proposed": n})

    def t_count_takeoff(self, a):
        if not self.indexer:
            return self._locked()
        s = _sheet(a.get("sheet_id"))
        if s is None:
            return self._err("count_takeoff: unknown sheet_id; get_annotations lists the sheet keys")
        marks = {str(m.get("mark", "")).upper() for m in a.get("marks") or []}
        level = "1" if s["number"] == "A1.01" else "2" if s["number"] == "A1.02" else None
        hits = [d for d in DOORS if level and d[1].startswith(level) and (d[0] in marks or d[3] in marks)]
        for d in hits:
            self.proposals.append({"kind": "count", "class": "door", "sheet": s["number"], "mark": d[0],
                                   "by": "count_takeoff"})
        return self._ok({"status": "ok", "sheet": s["number"], "proposed": len(hits),
                         "by_mark": {m: sum(1 for d in hits if m in (d[0], d[3])) for m in marks}})

    # ── takeoff runs (the server-side procedures each tool runs in one call) ─────────────────────────────────
    def _rooms_on(self, sheet_ref):
        s = _sheet(sheet_ref)
        if s is None or s["number"] not in ("A1.01", "A1.02"):
            return None, s
        lvl = 1 if s["number"] == "A1.01" else 2
        return [r for r in ROOMS if r[2] == lvl], s

    def _propose_rooms(self, rooms, sheet, kind, by):
        for r in rooms:
            self.proposals.append({"kind": kind, "room": r[0], "finish": r[3], "sheet": sheet, "by": by})

    def t_floor_takeoff(self, a):
        if not self.indexer:
            return self._locked()
        rooms, s = self._rooms_on(a.get("sheet_id"))
        if rooms is None:
            return self._err("floor_takeoff: not a floor plan sheet" + (f" ({s['number']} {s['title']})" if s else ""))
        self._propose_rooms(rooms, s["number"], "floor_area", "floor_takeoff")
        by = {}
        for r in rooms:
            by[r[3]] = by.get(r[3], 0) + r[7]
        return self._ok({"status": "ok", "sheet": s["number"], "proposed_rooms": len(rooms), "sf_by_finish": by,
                         "pending_review": True})

    def t_run_takeoff(self, a):
        if not self.indexer:
            return self._locked()
        trade = str(a.get("trade", "")).lower()
        sheets = a.get("sheets") or []
        if trade in ("floors", "flooring", "floor"):
            refs = sheets or ["A1.01", "A1.02"]
            total = {}
            for ref in refs:
                rooms, s = self._rooms_on(ref)
                if rooms:
                    self._propose_rooms(rooms, s["number"], "floor_area", "run_takeoff")
                    for r in rooms:
                        total[r[3]] = total.get(r[3], 0) + r[7]
            return self._ok({"status": "ok", "trade": "floors", "text": "Floors: " + ", ".join(
                f"{k} {v} SF" for k, v in total.items()) + " (pencil, pending review)", "sf_by_finish": total})
        if trade in ("walls", "paint", "wall finishes"):
            return self.t_wall_finish_takeoff({"sheet_id": (sheets or ["A1.01"])[0]})
        if trade in ("ceilings", "ceiling", "act"):
            return self.t_ceiling_takeoff({})
        if trade in ("framing", "drywall"):
            return self.t_framing_takeoff({"sheet_id": (sheets or ["A1.01"])[0]})
        if trade in ("electrical", "lighting", "plumbing", "mechanical"):
            return self.t_trade_takeoff({"trade": trade})
        if trade in ("doors", "doors_windows"):
            return self.t_doors_windows_takeoff({})
        return self._err(f"run_takeoff: no procedure for trade {trade!r}")

    def t_wall_finish_takeoff(self, a):
        if not self.indexer:
            return self._locked()
        rooms, s = self._rooms_on(a.get("sheet_id"))
        if rooms is None:
            return self._err("wall_finish_takeoff: needs a floor plan sheet with rooms")
        self._propose_rooms(rooms, s["number"], "surface_area", "wall_finish_takeoff")
        return self._ok({"status": "ok", "sheet": s["number"], "proposed": len(rooms), "wall_sf_by_code":
                         {"PT-1": 2140, "PT-2": 1180, "WT-1": 260}})

    def t_ceiling_takeoff(self, a):
        if not self.indexer:
            return self._locked()
        act = [r for r in ROOMS if r[6] == "ACT-1"]
        self._propose_rooms(act, "A8.01", "floor_area", "ceiling_takeoff")
        return self._ok({"status": "ok", "sf_by_type": {"ACT-1": sum(r[7] for r in act), "GYP": 128}, "proposed": len(act)})

    def t_framing_takeoff(self, a):
        if not self.indexer:
            return self._locked()
        rooms, s = self._rooms_on(a.get("sheet_id"))
        if rooms is None:
            return self._err("framing_takeoff: needs a plan sheet with a wall types legend")
        self.proposals += [{"kind": "linear", "type": t, "by": "framing_takeoff"} for t in ("W1", "W2", "W3")]
        return self._ok({"status": "ok", "sheet": s["number"], "lf_by_type": {"W1": 310, "W2": 145, "W3": 60},
                         "proposed": 3})

    def t_add_attachments_to_project(self, a):
        return self._ok({"status": "ok", "saved": ["addendum-2.pdf"], "pages": 3,
                         "note": "saved; indexing them is the Plan Indexer (3 pages, $0.09)"})

    def t_list_projects(self, a):
        return self._ok({"projects": [{"id": "maple", "name": PROJECT["name"]}]})

    def t_takeoff_method(self, a):
        return self._ok({"kind": a.get("kind"), "steps": ["read the schedule", "run the takeoff tool", "verify totals"]})

    def t_discover_tools(self, a):
        return self._ok({"tools": [], "note": "use the tools already offered"})

    def t_add_condition(self, a):
        cid = "c-" + re.sub(r"[^a-z0-9]+", "-", str(a.get("tag", "")).lower()).strip("-")[:40]
        return self._ok({"condition_id": cid, "tag": a.get("tag"), "measure_kind": a.get("measure_kind")})

    def t_propose_takeoff(self, a):
        shapes = a.get("shapes") or []
        for sh in shapes:
            self.proposals.append({"kind": sh.get("measure_role", "count"), "sheet": sh.get("sheet_id"),
                                   "condition_id": sh.get("condition_id"), "by": "propose_takeoff"})
        return self._ok({"status": "proposed", "proposed": len(shapes), "pending_review": True})

    # ── the rest of the tool groups: RFIs, decisions, alternates, terms, costbook, exports, notes, inbox ─────────
    def t_list_rfis(self, a):
        return self._ok({"rfis": [{"id": "rfi_1", "title": "Room 107 ceiling: confirm open to structure", "status": "open"}]
                         + [{"id": r["id"], "title": r["title"], "status": "draft"} for r in self.rfis]})

    def t_create_rfi(self, a):
        rid = f"rfi_{len(self.rfis) + 2}"
        self.rfis.append({"id": rid, **a})
        return self._ok({"status": "draft_saved", "id": rid, "title": a.get("title"),
                         "note": "a draft RFI for the person to review and send"})

    def t_raise_decision(self, a):
        self.decisions.append(a)
        return self._ok({"status": "raised", "id": f"dec_{len(self.decisions)}", "title": a.get("title")})

    def t_list_decisions(self, a):
        return self._ok({"decisions": self.decisions})

    def t_list_alternates(self, a):
        return self._ok({"alternates": [{"id": "alt_1", "label": "Alt 1", "description": "Porcelain tile in Corridor 106 "
                                         "in lieu of LVT-1", "kind": "add"}]})

    def t_set_alternate(self, a):
        self.alternates.append(a)
        return self._ok({"status": "saved", "id": a.get("id") or "alt_2", "label": a.get("label")})

    def t_add_bid_terms(self, a):
        self.terms.append(a)
        return self._ok({"status": "proposal_saved", "target": a.get("target"), "fields": a.get("fields")})

    t_set_bid_terms = t_add_bid_terms

    def t_read_costbook_records(self, a):
        kind = a.get("kind")
        rows = {"items": [{"code": "BL-LVT-748", "name": "LVT plank 7x48", "unit": "SF", "unit_cost": 3.60},
                          {"code": "BL-CT-24", "name": "Carpet tile 24x24", "unit": "SF", "unit_cost": 3.10}],
                "labor_classes": [{"name": "Floor installer - journeyman", "base_wage": 34.5, "burden_pct": 28}],
                "crews": [{"name": "Resilient crew", "members": 2, "day_rate": 1120.0}]}.get(kind, [])
        return self._ok({"kind": kind, "records": rows, "next_offset": None, "revision": "r1"})

    def t_export_bidsheet(self, a):
        return self._ok({"status": "ok", "file": "Maple Street Clinic - Bid Sheet.xlsx", "link": "/exports/bidsheet.xlsx"})

    def t_export_takeoff(self, a):
        return self._ok({"status": "ok", "file": f"Maple Street Clinic - Takeoff.{a.get('format', 'xlsx')}",
                         "link": f"/exports/takeoff.{a.get('format', 'xlsx')}"})

    def t_read_project_notes(self, a):
        return self._ok({"notes": "GC wants carpet tile in quarter-turn. Owner furnishes the break room appliances.",
                         "next_offset": None})

    def t_scope_duplicates(self, a):
        return self._ok({"duplicates": [{"items": ["Rubber base RB-1 (floors)", "Rubber base RB-1 (walls package)"],
                                         "overlap_lf": 210}]})

    def t_verify_takeoff(self, a):
        return self._ok({"status": "ok", "checked": 0, "problems": [], "note": "nothing measured on the canvas yet"})

    def t_list_inbox(self, a):
        return self._ok({"messages": [{"id": "m1", "from": "estimating@northwind.example", "subject":
                                       "Maple Street Clinic - Addendum 2 issued", "unread": True}]})

    def t_read_inbox_message(self, a):
        return self._ok({"id": a.get("message_id"), "subject": "Maple Street Clinic - Addendum 2 issued",
                         "text": "Addendum 2 is attached. Bid date moves to December 18, 2026. No changes to finishes."})

    def t_list_library(self, a):
        return self._ok({"templates": [{"id": "tpl_flooring", "name": "Commercial flooring"}],
                         "conditions": 14, "assemblies": 9})

    def t_find_manufacturer_coverage(self, a):
        return self._ok({"product": a.get("product"), "coverage": "40-45 SF per gallon at 1/16 x 1/32 x 1/16 notch",
                         "source": "manufacturer data sheet (fictional)"})

    # ── company files (cost and labor imports) ─────────────────────────────────────────────────────────────────
    def t_read_library_intake(self, a):
        f = INTAKES.get(a.get("intake_id"))
        if f is None:
            return self._err("no intake with that id in this conversation")
        return self._ok({"intake_id": a["intake_id"], "status": "ready", "name": f["name"], "sheets": [
            {"sheet": sh["sheet"], "header_row": 0, "columns": sh["columns"], "rows": len(sh["rows"]),
             "sample": sh["rows"][:3], "guess": sh["guess"]} for sh in f["sheets"]]})

    def t_preview_library_import(self, a):
        f = INTAKES.get(a.get("intake_id"))
        sh = next((x for x in (f or {}).get("sheets", []) if x["sheet"] == a.get("sheet")), None)
        if sh is None:
            return self._err("unknown intake or sheet; read_library_intake lists them")
        self.previews.append(a)
        return self._ok({"preview_id": "p" * 32, "kind": a.get("kind"), "staged": sh["staged"], "left_out": sh["left_out"],
                         "questions": sh["questions"], "can_import": not sh["questions"],
                         "note": "nothing is in the library until the person presses Import in the chat"})

    # ── Kentucky AI catalogue models (My models) ────────────────────────────
    def run_model(self, name: str, args: dict) -> dict:
        """One call of a catalogue tool (what POST /api/ka/v1/tools/<name>/invoke answers)."""
        self.calls.append({"name": "model:" + name, "args": dict(args or {})})
        entry = next((e for e in _CATALOGUE if e["name"] == name), None)
        if entry is None:
            return {"error": {"code": "unknown_tool", "message": f"no tool {name}"}}
        if name not in self.models:
            return {"error": {"code": "paid_feature_locked", "message": f"{entry['title']} is not in My models"}}
        sheets = args.get("sheets") or ([args["sheet"]] if args.get("sheet") else [])
        found = DETECTIONS.get(name, {})
        detections, pages = [], 0
        for ref in sheets:
            s = _sheet(ref)
            if s is None:
                return {"error": {"code": "bad_input", "message": f"unknown sheet {ref!r}"}}
            pages += 1
            for cls, n in found.get(s["number"], []):
                if entry["task"] == "trace":
                    detections.append({"class": cls, "sheet": s["sheet_id"], "polyline": [[0.1, 0.5], [0.6, 0.5], [0.6, 0.9]],
                                       "length_lf": n, "confidence": 0.93})
                elif entry["task"] == "segment":
                    detections += [{"class": cls, "sheet": s["sheet_id"], "confidence": 0.9,
                                    "polygon": [[0.1 + i * 0.05, 0.1], [0.14 + i * 0.05, 0.1], [0.14 + i * 0.05, 0.2]]}
                                   for i in range(int(n))]
                else:
                    detections += [{"class": cls, "sheet": s["sheet_id"], "confidence": 0.91,
                                    "point": [round(0.05 + (i % 20) * 0.045, 3), round(0.1 + (i // 20) * 0.1, 3)]}
                                   for i in range(int(n))]
        self.model_runs.append({"name": name, "pages": pages})
        return {"model": name, "pages": pages, "usd": round(pages * entry["price"]["usd"], 4), "detections": detections}


# Company files attached in the chat (the cost-import session's fixtures, fictional vendors): what the intake reads.
TILE_ROWS = [{"code": "RT-P-1224", "name": "Porcelain tile 12x24 matte", "unit": "sf", "unit_cost": 4.85},
             {"code": "RT-P-0636", "name": "Porcelain wall tile 6x36", "unit": "sf", "unit_cost": 6.10},
             {"code": "RT-TS-50", "name": "Polymer-modified thinset, 50 lb", "unit": "bag", "unit_cost": 27.40},
             {"code": "RT-GR-25", "name": "Sanded grout, 25 lb", "unit": "bag", "unit_cost": 19.95},
             {"code": "RT-SCH-8", "name": "Schluter edge trim, 8 ft", "unit": "ea", "unit_cost": 14.50}]
INTAKES = {
    "a" * 32: {"name": "tile_quote_photo.png", "sheets": [{
        "sheet": "page 1", "guess": "materials price list (OCR)", "columns": ["Item", "Description", "Unit", "Price"],
        "rows": [[r["code"], r["name"], r["unit"], r["unit_cost"]] for r in TILE_ROWS] + [["", "TOTAL", "", 1460.0]],
        "staged": TILE_ROWS, "left_out": [{"row": 7, "text": "TOTAL 1,460.00", "why": "a total"}],
        "questions": [{"type": "total_like", "row": 7, "text": "$1,460.00 on a row named TOTAL: a total or an item?"}]}]},
    "b" * 32: {"name": "installer_labor_rates.xlsx", "sheets": [{
        "sheet": "Crew day", "guess": "crews with day rates", "columns": ["Crew", "Day rate", "Hours/day"],
        "rows": [["Tile crew (2 setters + 1 helper)", 1480.0, 8], ["Resilient crew (1 journeyman + 1 apprentice)", 1120.0, 8]],
        "staged": [{"name": "Tile crew (2 setters + 1 helper)", "day_rate": 1480.0, "hours_per_day": 8, "hourly": 185.0},
                   {"name": "Resilient crew (1 journeyman + 1 apprentice)", "day_rate": 1120.0, "hours_per_day": 8,
                    "hourly": 140.0}],
        "left_out": [],
        "questions": [{"type": "day_rate", "row": 1, "text": "Day rate 1,480 / 8 h = 185.00 an hour: use 185.00/h?"},
                      {"type": "day_rate", "row": 2, "text": "Day rate 1,120 / 8 h = 140.00 an hour: use 140.00/h?"}]}]},
}

# Tools that read plan content (the paid line): locked without the Plan Indexer.
READS_PLANS = {"lookup_mark", "room_facts", "door_facts", "schedule_facts", "count_facts", "sheet_facts", "project_facts",
               "project_status", "search_record", "get_record", "spec_facts", "get_plan_index", "search_drawings",
               "find_text", "read_sheet_text", "query_table", "find_schedule", "name_sheets", "read_room_finish_schedule",
               "get_spec_index", "search_specifications", "read_spec_section", "get_spec_sections", "quote_spec_clause",
               "read_spec_clause", "get_sheet_graph", "project_review", "read_drawing_links", "sheet_references",
               "schedule_plan_match", "doors_windows_takeoff", "trade_takeoff"}
