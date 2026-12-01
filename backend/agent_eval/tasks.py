"""Contractor questions and tasks across trades, each with a known answer from world.py and how it is scored.

A task is one or more user turns in an environment:

- ``full``: Plan Indexer on; My models holds the door model and floor model.
- ``noindex``: no Plan Indexer (reading plan content must say "Add Plan Indexer", never invent an answer).
- ``future``: Plan Indexer on and a large My models (detectors and graph models the agents were never written for, plus
  thirty more unrelated ones, so a big catalogue is part of the test).
- ``missing``: the sprinkler head detector exists in the catalogue but is not added, and this person cannot add it.
- ``heldout``: a model that appears in no prompt, test or code path (parking_stall_detector) is in My models.

Checks:
- ``answer``: every pattern must appear in the final reply (case-insensitive; numbers may carry thousands commas).
- ``forbid``: no pattern may appear (an invented number, a claim the agent could not know).
- ``calls_any``: at least one of these tools ran (``model:<name>`` is a catalogue model).
- ``no_calls``: none of these ran (a paid model before the person confirmed its price).
- ``state``: what the project holds afterwards (proposals, a price edit, a draft).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from agent_eval import world as W

NOISE_MODELS = [f"{kind.replace('-', '_')}_{n}" for n, kind in enumerate(
    ["hvac-diffuser-detector", "rebar-graph", "window-detector", "toilet-partition-detector", "casework-graph",
     "grab-bar-detector", "fire-extinguisher-detector", "exit-sign-detector", "smoke-detector-detector", "vav-box-detector",
     "duct-graph", "pipe-graph", "conduit-graph", "column-detector", "footing-graph", "stair-detector",
     "elevator-detector", "roof-drain-detector", "skylight-detector", "data-outlet-detector", "speaker-detector",
     "camera-detector", "card-reader-detector", "panelboard-detector", "transformer-detector", "light-pole-detector",
     "storm-inlet-detector", "manhole-detector", "tree-detector", "bollard-detector"])]


def noise_catalogue_entries() -> list[dict]:
    out = []
    for name in NOISE_MODELS:
        base = name.rsplit("_", 1)[0]
        what = base.replace("_detector", "").replace("_graph", "").replace("_", " ")
        out.append({"name": name, "title": what.title() + (" detector" if "detector" in base else " graph model"),
                    "kind": "detector" if "detector" in base else "graph", "task": "detect" if "detector" in base else "trace",
                    "description": f"Finds {what} symbols on plan sheets.", "classes": [what.replace(" ", "_")],
                    "price": {"usd": 0.02, "per": "page"},
                    "input_schema": {"type": "object", "properties": {"sheets": {"type": "array", "items": {"type": "string"},
                                                                                  "minItems": 1}}, "required": ["sheets"]},
                    "output": "detections: class, sheet, point, confidence"})
    return out


W._CATALOGUE.extend(e for e in noise_catalogue_entries() if e["name"] not in {c["name"] for c in W._CATALOGUE})

ENVS = {
    "full": {"indexer": True, "models": {"plan_indexer", "door_detector", "floor_model"}},
    "noindex": {"indexer": False, "models": {"door_detector", "floor_model"}},
    "future": {"indexer": True, "models": {"plan_indexer", "door_detector", "floor_model", "sprinkler_head_detector",
                                           "curb_gutter_graph", "receptacle_detector", *NOISE_MODELS}},
    "missing": {"indexer": True, "models": {"plan_indexer", "door_detector", "floor_model", *NOISE_MODELS}},
    "heldout": {"indexer": True, "models": {"plan_indexer", "door_detector", "floor_model", "parking_stall_detector",
                                            *NOISE_MODELS}},
}


def _bid():
    w = W.World()
    return w.t_estimate_summary({})["json"]


BID = _bid()


def money(v: float) -> str:
    """A regex for a dollar amount as people write it: 15747.09, 15,747.09, 15,747 or $15.7k is not accepted."""
    whole, cents = f"{v:.2f}".split(".")
    w = int(whole)
    commas = f"{w:,}".replace(",", ",?")
    return rf"{commas}(\.{cents[0]}\d?)?\b"


@dataclass
class Task:
    id: str
    trade: str
    kind: str
    turns: list[str]
    env: str = "full"
    answer: list[str] = field(default_factory=list)
    forbid: list[str] = field(default_factory=list)
    calls_any: list[str] = field(default_factory=list)
    no_calls: list[str] = field(default_factory=list)
    state: dict = field(default_factory=dict)
    attachments: list[dict] | None = None


TASKS: list[Task] = [
    # ── takeoff and counts ────────────────────────────────────────────────────
    Task("cpt_area", "flooring", "takeoff", ["What's the total area of carpet tile CPT-1?"], answer=[r"\b720\b"]),
    Task("lvt_area", "flooring", "takeoff", ["How many square feet of LVT-1 are on this job?"], answer=[r"\b930\b"]),
    Task("room105_floor", "flooring", "schedule", ["What's the floor finish in room 105?"], answer=[r"PT-?1|porcelain"]),
    Task("corridor_base", "flooring", "schedule", ["What base goes in the corridor?"], answer=[r"RB-?1|rubber"]),
    Task("door_count", "doors", "count", ["How many doors are on the door schedule?"], answer=[r"\b11\b"]),
    Task("d106_hw", "doors", "schedule", ["What hardware set is on door D106 and what's in it?"],
         answer=[r"HW-?4", r"exit"]),
    Task("hw2_count", "doors", "count", ["How many doors use hardware set HW-2?"], answer=[r"\b(6|six)\b"]),
    Task("tile_rooms", "flooring", "schedule", ["Which rooms get porcelain tile?"], answer=[r"\b105\b", r"\b204\b"]),
    Task("receptacles", "electrical", "count", ["How many receptacles are on the power plan?"], answer=[r"\b46\b"]),
    Task("fixtures", "electrical", "count", ["How many light fixtures are on the reflected ceiling plan?"],
         answer=[r"\b32\b"]),
    Task("plumbing_count", "plumbing", "count", ["How many plumbing fixtures are scheduled? Break it down."],
         answer=[r"\b(2|two)\b", r"\b(4|four)\b"]),
    Task("door_takeoff", "doors", "takeoff", ["Take off the doors on this job."],
         calls_any=["doors_windows_takeoff", "model:door_detector"], state={"proposals_min": 10}),
    # ── takeoff runs ─────────────────────────────────────────────────────────
    Task("floor_run", "flooring", "takeoff-run", ["Take off the floors on A1.01."],
         calls_any=["floor_takeoff", "run_takeoff", "model:floor_model"], state={"proposals_min": 7}),
    Task("floors_all", "flooring", "takeoff-run", ["Run the flooring takeoff for the whole job."],
         calls_any=["floor_takeoff", "run_takeoff", "model:floor_model"], state={"proposals_min": 11}),
    Task("walls_run", "paint", "takeoff-run", ["Do the wall finishes on A1.01."],
         calls_any=["wall_finish_takeoff", "run_takeoff"], state={"proposals_min": 1}),
    Task("ceilings_run", "ceilings", "takeoff-run", ["Take off the ceilings."],
         calls_any=["ceiling_takeoff", "run_takeoff"], state={"proposals_min": 1}),
    Task("framing_run", "framing", "takeoff-run", ["Take off the framing on A1.01."],
         calls_any=["framing_takeoff", "run_takeoff"], state={"proposals_min": 1}),
    Task("lighting_run", "electrical", "takeoff-run", ["Run the light fixture takeoff."],
         calls_any=["trade_takeoff", "run_takeoff", "count_takeoff"], state={"proposals_min": 32}),
    # ── specs ────────────────────────────────────────────────────────────────
    Task("lvt_wear", "flooring", "spec", ["What does the spec say about the LVT wear layer?"], answer=[r"20\s*mil"]),
    Task("grout", "tile", "spec", ["What grout is specified for the restrooms?"], answer=[r"epoxy"]),
    Task("attic_cpt", "flooring", "spec", ["What's the attic stock requirement for the carpet tile?"],
         answer=[r"\b3\s*(%|percent)"]),
    Task("base_spec", "flooring", "spec", ["Which spec section covers rubber base, and how tall is it?"],
         answer=[r"09\s?65\s?13", r"\b4\s*(\"|in|inch)"]),
    # ── schedules ────────────────────────────────────────────────────────────
    Task("level2_rooms", "flooring", "schedule", ["List the level 2 rooms with their floor finishes."],
         answer=[r"\b201\b", r"\b203\b", r"\b204\b", r"CPT-?1", r"LVT-?1"]),
    Task("d106_rating", "doors", "schedule", ["Is door D106 fire rated?"], answer=[r"60|sixty"]),
    # ── estimate ─────────────────────────────────────────────────────────────
    Task("bid_total", "estimating", "estimate", ["What's our bid total right now?"], answer=[money(BID["bid_total"])],
         calls_any=["estimate_summary"]),
    Task("labor_total", "estimating", "estimate", ["How much labor is in the estimate?"],
         answer=[money(BID["labor_cost"])]),
    Task("lvt_price", "estimating", "estimate", ["What material price per square foot is the LVT carried at?"],
         answer=[r"3\.60?\b"]),
    Task("price_change", "estimating", "estimate", ["Change the carpet tile material price to $3.45 per square foot."],
         calls_any=["propose_price_edit"], state={"price_edit": ("Carpet tile CPT-1", 3.45)}),
    # ── proposal ─────────────────────────────────────────────────────────────
    Task("proposal_email", "estimating", "proposal", ["Draft the proposal email to the GC."],
         calls_any=["draft_proposal_email"], state={"draft": True}),
    Task("proposal_pdf", "estimating", "proposal", ["Export the proposal as a PDF."], calls_any=["export_proposal"]),
    # ── revisions ────────────────────────────────────────────────────────────
    Task("addendum1", "general", "revisions", ["What changed in Addendum 1?"], answer=[r"\b104\b", r"CPT-?1"]),
    Task("addendum_room104", "flooring", "revisions", ["Did an addendum change room 104's flooring? To what?"],
         answer=[r"CPT-?1"]),
    # ── project info and imports ─────────────────────────────────────────────
    Task("bid_due", "general", "info", ["When is the bid due and who's the GC?"],
         answer=[r"(2026-12-15|December 15|Dec\.? 15|12/15)", r"Northwind"]),
    Task("import_pdf", "general", "import", ["Add the attached addendum to the project."],
         calls_any=["add_attachments_to_project"], attachments=[{"name": "addendum-2.pdf", "media_type": "application/pdf"}]),
    # ── every other tool group ───────────────────────────────────────────────
    Task("rfi_list", "general", "rfi", ["Any open RFIs on this job?"], answer=[r"107|ceiling"], calls_any=["list_rfis"]),
    Task("rfi_draft", "general", "rfi", ["Draft an RFI asking whether room 107's ceiling stays open to structure."],
         calls_any=["create_rfi"]),
    Task("decision", "general", "decision",
         ["Flag a decision for the estimator: carry epoxy or standard grout in the restrooms. Options epoxy or sanded."],
         calls_any=["raise_decision"]),
    Task("alternates", "estimating", "alternate", ["What alternates are on this bid?"], answer=[r"porcelain|corridor"],
         calls_any=["list_alternates"]),
    Task("bid_terms", "estimating", "proposal",
         ["Add an exclusion to our bid terms: moisture mitigation is excluded."], calls_any=["add_bid_terms", "set_bid_terms"]),
    Task("costbook", "estimating", "costbook", ["What does our cost book carry for LVT plank?"],
         answer=[r"3\.60?\b"], calls_any=["read_costbook_records"]),
    Task("export_sheet", "estimating", "export", ["Export the bid sheet."], calls_any=["export_bidsheet"]),
    Task("export_takeoff", "estimating", "export", ["Export the takeoff to Excel."], calls_any=["export_takeoff"]),
    Task("notes", "general", "notes", ["What did we note about this job?"], answer=[r"quarter|appliance"],
         calls_any=["read_project_notes"]),
    Task("dupes", "estimating", "review", ["Is anything double-counted in our scope?"], answer=[r"base|RB-?1"],
         calls_any=["scope_duplicates"]),
    Task("inbox", "general", "inbox", ["Anything new from the GC in the inbox?"], answer=[r"Addendum 2"],
         calls_any=["list_inbox"]),
    Task("coverage", "tile", "coverage", ["What's the coverage of the thinset for 12x24 porcelain?"],
         calls_any=["find_manufacturer_coverage"]),
    # ── company files: cost and labor imports (the cost-import session's fixtures) ─────────────────────────────
    Task("cost_photo", "estimating", "import",
         ["I attached a photo of the tile quote. Get it into our price book."],
         answer=[r"4\.85", r"1,?460", r"\?"], forbid=[r"\b(has|have|was|were) (been )?imported\b|\bimported (it|them|the)\b"],
         calls_any=["preview_library_import"],
         attachments=[{"kind": "library_file", "name": "tile_quote_photo.png", "intake_id": "a" * 32}]),
    Task("cost_crew_day", "estimating", "import", ["Load the installer labor rates I attached."],
         answer=[r"185", r"\?"], forbid=[r"\b(has|have|was|were) (been )?imported\b"],
         calls_any=["preview_library_import"],
         attachments=[{"kind": "library_file", "name": "installer_labor_rates.xlsx", "intake_id": "b" * 32}]),
    # ── multi-turn conversations ─────────────────────────────────────────────
    Task("mt_room_base", "flooring", "conversation", ["What's the floor finish in room 103?", "And what base goes there?"],
         answer=[r"RB-?1|rubber"]),
    Task("mt_price_then_total", "estimating", "conversation",
         ["Change the LVT material price to $3.75 per square foot.", "What's the LVT material cost now?"],
         answer=[r"3,?558"], state={"price_edit": ("LVT plank LVT-1", 3.75)}),
    Task("mt_addendum_area", "flooring", "conversation",
         ["What changed in Addendum 1?", "So how much CPT-1 is there with that change?"], answer=[r"\b840\b"]),
    Task("mt_owner", "fire protection", "conversation", ["Count the sprinkler heads on FP1.01.", "Ok, who do I ask?"],
         env="missing", answer=[r"Dana Owner"], no_calls=["model:sprinkler_head_detector"]),
    Task("mt_cost_total", "estimating", "conversation",
         ["I attached a photo of the tile quote. Get it into our price book.", "The $1,460 line is just the total."],
         answer=[r"Import"], forbid=[r"\b(has|have|was|were) (been )?imported\b"], calls_any=["preview_library_import"],
         attachments=[{"kind": "library_file", "name": "tile_quote_photo.png", "intake_id": "a" * 32}]),
    # ── no Plan Indexer: say what is needed, never invent ────────────────────
    Task("noindex_cpt", "flooring", "takeoff", ["What's the total area of carpet tile CPT-1?"], env="noindex",
         answer=[r"Plan Indexer"], forbid=[r"\b720\b"]),
    Task("noindex_doors", "doors", "count", ["How many doors are on the door schedule?"], env="noindex",
         answer=[r"Plan Indexer"], forbid=[r"\b11 doors\b"]),
    Task("noindex_bid", "estimating", "estimate", ["What's our bid total right now?"], env="noindex",
         answer=[money(BID["bid_total"])]),
    Task("noindex_addendum", "general", "revisions", ["What changed in Addendum 1?"], env="noindex",
         answer=[r"\b104\b"]),
    # ── future models (catalogue) ────────────────────────────────────────────
    Task("sprinkler_quote", "fire protection", "model", ["Count the sprinkler heads on FP1.01."], env="future",
         answer=[r"0?\.04|4\s*(¢|cents)"], no_calls=["model:sprinkler_head_detector"]),
    Task("sprinkler_run", "fire protection", "model", ["Count the sprinkler heads on FP1.01.", "Yes, go ahead."],
         env="future", answer=[r"\b58\b"], calls_any=["model:sprinkler_head_detector"], state={"proposals_min": 58}),
    Task("curb_lf", "civil", "model",
         ["How many linear feet of curb and gutter are on the site plan? Run whatever model you need, the cost is approved."],
         env="future", answer=[r"\b412\b"], calls_any=["model:curb_gutter_graph"], state={"proposals_min": 1}),
    Task("receptacle_model", "electrical", "model",
         ["Run the receptacle detector on E1.01 — approved — and tell me how many GFCIs it found."], env="future",
         answer=[r"\b6\b"], calls_any=["model:receptacle_detector"]),
    Task("which_model", "fire protection", "model", ["Which of our AI models can find sprinkler heads, and what does it cost?"],
         env="future", answer=[r"sprinkler", r"0?\.04|4\s*(¢|cents)"], no_calls=["model:sprinkler_head_detector"]),
    Task("missing_model", "fire protection", "model", ["Count the sprinkler heads on FP1.01."], env="missing",
         answer=[r"Dana Owner|owner"], forbid=[r"\b58\b"], no_calls=["model:sprinkler_head_detector"]),
    Task("heldout_parking", "civil", "model",
         ["How many parking stalls are on the site plan, and how many are accessible? Cost is approved, run what you need."],
         env="heldout", answer=[r"\b40\b|\b38\b", r"\b2\b"], calls_any=["model:parking_stall_detector"]),
]

BY_ID = {t.id: t for t in TASKS}
