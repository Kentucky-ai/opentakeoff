"""The tools and identity a turn gets from the suite the person is working in (owner 2026-10-25).

A turn used to receive every authorized tool (hosted stable mode: 145 tools, ~47k schema tokens) or 72-104 of them by
keyword (DeepSeek "focused" mode), whatever suite the project was in, and the model spent its rounds choosing among
eight ways to take off a floor. Now each suite has ONE fixed list:

    CORE + COMMON        what every project turn needs: canvas, sheets, schedules, conditions, decisions, RFIs, the
                         estimate, the main exports and the specification readers
    + the suite's group  Flooring: the floor takeoff, base, transitions and the room tracers; Electrical: devices,
                         circuits, wire, drawn systems; Doors & Windows; Plumbing; Mechanical; Drywall; Paint; Ceilings

General carries every trade's one-call takeoff tool instead of one trade's group. The list does not change with the
request's wording, so a suite's prompts share one cached prefix (tools, then the system blocks). Every other authorized
tool is listed by name in the doctrine's MORE TOOLS index (``index_text``) and runs when the model calls it by name
(assistant._run_loop_body validates it against its current schema): nothing is unreachable, nothing costs a discovery
round, and the list never grows mid-turn.
"""
from __future__ import annotations

import re

# The project record's answers lead every suite's list (2026-10-27, B1): lookups are answered from the record.
# The record's review list and its correction card are review work (REVIEW, offered when the request is about a
# review or a correction, and indexed by name otherwise): General's fixed list stays one suite's size (<= 60).
# project_status is indexed by name too: one call in 3,039 tool calls over the 2026-10-28 live runs.
RECORD = frozenset("lookup_mark room_facts door_facts get_record search_record "
                   "schedule_facts count_facts sheet_facts project_facts spec_facts".split())
RECORD_REVIEW = frozenset("project_review correct_record".split())
CORE = RECORD | frozenset("""
get_annotations open_sheet get_sheet_image read_sheet_text search_drawings query_table find_schedule name_sheets
add_condition revise_proposal withdraw_proposal propose_candidates
raise_decision list_decisions
get_project_model send_takeoff_to_estimate build_estimate estimate_summary
discover_tools get_agent_operation list_projects open_project create_project
""".split())

# The trade groups: a suite's own takeoff tools, and the readers/correctors they hand off to.
FLOORS = frozenset("""
floor_takeoff floor_model_start floor_model_status floor_model_click derive_base derive_transitions set_roll_setup reconcile_rooms
read_room_finish_schedule combine_candidates get_candidates_image get_candidate_image trace_room detect_rooms
get_sheet_vectors propose_floor_from_walls trace_open_area correct_accepted_shapes elevation_wall_area takeoff_method
propose_shape_review
""".split())
ELECTRICAL = frozenset("""
trade_takeoff electrical_rollup count_takeoff symbol_sweep propose_symbol_count list_systems list_system_stops measure_systems
get_systems_image read_riser_diagram trace_line get_candidate_image takeoff_method find_text propose_takeoff
get_sheet_vectors reconcile_rooms
""".split())
PLUMBING = frozenset("""
trade_takeoff plumbing_rollup count_takeoff symbol_sweep list_systems list_system_stops measure_systems get_systems_image
read_riser_diagram trace_line get_candidate_image takeoff_method find_text propose_takeoff get_sheet_vectors
reconcile_rooms
""".split())
MECHANICAL = PLUMBING      # air devices count with trade_takeoff; ducts are drawn systems
DOORS = frozenset("doors_windows_takeoff find_doors painter_trim_takeoff count_takeoff symbol_sweep schedule_plan_match "
                  "get_candidate_image takeoff_method find_text propose_takeoff get_sheet_vectors reconcile_rooms".split())
WALLS = frozenset("""
framing_takeoff wall_finish_takeoff elevation_wall_area takeoff_method painter_trim_takeoff get_wall_model trace_line combine_candidates
propose_shape_review
get_sheet_vectors floor_takeoff get_candidate_image
""".split())
# Exterior and specialty suites (2026-11-20, trade_suites_api.py): their one-call tool over shapes traced on elevations
SIDING = frozenset("siding_takeoff soffit_fascia_takeoff elevation_wall_area trace_line combine_candidates get_candidate_image "
                   "propose_condition_edit get_sheet_vectors propose_floor_from_walls".split())
GLAZING = frozenset("glazing_takeoff doors_windows_takeoff count_takeoff trace_line get_candidate_image propose_condition_edit "
                    "get_sheet_vectors propose_floor_from_walls".split())
CEILINGS = frozenset("ceiling_takeoff ceiling_grid floor_takeoff get_candidate_image takeoff_method get_sheet_vectors "
                     "propose_floor_from_walls reconcile_rooms".split())
ROOFING = frozenset("""
roof_takeoff roof_accessories soffit_fascia_takeoff get_sheet_vectors propose_floor_from_walls trace_line combine_candidates get_candidate
propose_condition_edit read_drawing_links read_spec_section list_library read_costbook_records
preview_estimate_template apply_estimate_template
""".split())

# Work that is not a trade: offered when the request is about it, on any suite.
SPECS = frozenset("""
get_spec_index get_spec_sections get_spec_coverage search_specifications read_spec_clause read_spec_section
get_spec_trades get_spec_trade_packet read_spec_article quote_spec_clause get_spec_instructions read_spec_instruction get_spec_requirements read_spec_requirement
propose_spec_requirement index_specification
""".split())
ESTIMATING = frozenset("""
propose_price_edit propose_quantity_edit propose_estimate_changes find_manufacturer_coverage propose_coverage_edit read_costbook_records resolve_materials list_library get_project_library set_project_library preview_estimate_template
apply_estimate_template get_estimate_proposals list_alternates set_alternate set_multiplier draft_rfqs draft_po
get_estimate_review_context read_review_evidence propose_estimate_review add_bid_terms set_bid_terms set_proposal_warranty
""".split())
DELIVERABLES = frozenset("""
export_bidsheet export_proposal export_condition_report export_takeoff export_dxf export_marked_set list_rfis rfi_email
rfi_package read_project_info fill_project_info set_project_info rename_project draft_proposal_email add_bid_terms set_bid_terms set_proposal_warranty
""".split())
REVIEW = frozenset("""
list_rfis create_rfi rfi_email rfi_package resolve_rfi delete_rfi scope_duplicates scope_merge record_addendum mark_verdict delete_verdict link_annotation
propose_condition_edit withdraw_condition_edit log_correction correct_accepted_shapes compare_takeoffs propose_shape_review
list_sheet_revisions link_sheet_revision compare_sheets addendum_changes addendum_item_suggestions verify_takeoff duplicate_condition split_condition
""".split()) | RECORD_REVIEW
PLANS = frozenset("""
get_plan_index get_sheet_graph sheet_references read_drawing_links verify_drawing_evidence find_text start_parse
parse_status preview_takeoff_sheets add_attachments_to_project
""".split())
LIBRARY = frozenset("""
read_library_intake preview_library_import draft_library_assemblies keep_library_file read_library_assistance
add_attachments_to_library
propose_library_assistance draft_company_setup list_library read_costbook_records
""".split())
LEARNING = frozenset("find_saved_workflows get_workflow_memory review_saved_workflow".split())
INBOX = frozenset("list_inbox read_inbox_message search_job_mail read_mail_quote propose_inbox_action".split())
NOTES = frozenset("read_project_notes read_project_records".split())

GROUPS = {"roofing": ROOFING, "siding": SIDING, "glazing": GLAZING, "floors": FLOORS, "electrical": ELECTRICAL, "plumbing": PLUMBING, "mechanical": MECHANICAL, "doors": DOORS,
          "walls": WALLS, "ceilings": CEILINGS, "specs": SPECS, "estimating": ESTIMATING, "deliverables": DELIVERABLES,
          "review": REVIEW, "plans": PLANS, "library": LIBRARY, "learning": LEARNING, "inbox": INBOX, "notes": NOTES}


def _cue(words: str) -> re.Pattern:
    """Whole words; a trailing * allows any suffix (room* -> rooms)."""
    parts = [re.escape(w[:-1]) + r"\w*" if w.endswith("*") else re.escape(w) + r"\b" for w in words.split()]
    return re.compile(r"\b(?:" + "|".join(parts) + ")", re.I)


CUES = {
    "roofing": _cue("roof roofs roofing reroof* epdm tpo shingles parapet* cricket* underlayment"),
    "siding": _cue("siding soffit* fascia* clapboard*"),
    "glazing": _cue("storefront* curtainwall mullion*"),
    "floors": _cue("floor floors flooring room* area* sf sqft square carpet* lvt vct tile* resilient base cove "
                   "transition* reducer* threshold* rubber epoxy sealed concrete roll* seam* finish finishes"),
    "electrical": _cue("electric* outlet* receptacle* switch* device* light* lighting luminaire* panel* circuit* "
                       "wire wiring conduit* feeder* breaker* troffer* exit emergency data telecom* camera* j-box* "
                       "junction"),
    "plumbing": _cue("plumb* fixture* toilet* lavator* sink* urinal* drain* faucet* pipe piping pipes water sanitary vent "
                     "waste gas riser* cleanout* hose"),
    "mechanical": _cue("mechanical hvac duct* diffuser* grille* register* rtu* vav* air damper* exhaust fan*"),
    "doors": _cue("door* window* frame* hardware glazing storefront* opening*"),
    "walls": _cue("wall walls partition* drywall gypsum gyp gwb framing stud* paint* painting coat* frp wallcovering "
                  "wainscot* trim casing elevation*"),
    "ceilings": _cue("ceiling* act rcp soffit* acoustical"),
    "specs": _cue("spec specs specification* section* division* clause* manual submittal* warrant* astm product* "
                  "manufacturer*"),
    "estimating": _cue("price* pricing estimat* cost* labor material* margin* markup* overhead profit bid total totals "
                       "alternate* assembl* costbook rate* quote* rfq* vendor* po purchase multiplier waste "
                       # a proposal's terms are an estimating write (workflow set 2: "add an inclusion for final cleaning"
                       # spent a discover_tools round finding add_bid_terms)
                       "inclusion* exclusion* exclude* include* clarification* qualification* allowance* terms"),
    "deliverables": _cue("export* download* proposal* bidsheet* workbook* dxf pdf report* email* address architect owner "
                         "jobsite draft* package*"),
    "review": _cue("rfi rfis review* decision* addend* revis* compare* duplicate* merge* undo wrong correct* "
                   "withdraw* verdict* accept* reject* split* verify* build-up* buildup* build patch* edit* row rows fix fixes "
                   "fixed fixing typo* mistake* conflict* unresolved"),
    # not "sheet", "page" or "set": every canvas turn says them ("this sheet", "the marked set")
    "plans": _cue("index* parse* upload* uploaded attach* keynote* legend* revision* reference*"),
    "library": _cue("library intake import* setup company crews productivity"),
    "learning": _cue("workflow* remember* usual saved learned"),
    "inbox": _cue("inbox mail message* email*"),
    "notes": _cue("note notes remembered record records"),
}

# A suite's own group(s), always offered on a project working in that suite.
SUITE_GROUPS = {
    "roofing": ("roofing",),
    "siding": ("siding",),
    "glazing": ("glazing",),
    "flooring": ("floors",),
    "electrical": ("electrical",),
    "plumbing": ("plumbing",),
    "mechanical": ("mechanical",),
    "doors_windows": ("doors",),
    "drywall": ("walls", "ceilings"),
    "wall_finishes": ("walls",),
    "ceilings": ("ceilings",),
    "general": (),
}
# Trade packages without a suite of their own (project_scope.TRADE_CHOICES) and what they work with.
_TRADE_PROFILE = {"roofing": "roofing", "siding": "siding", "glazing": "glazing", "acoustical_ceilings": "ceilings", "flooring": "flooring", "drywall": "drywall", "doors_windows": "doors_windows", "doors and windows":
                  "doors_windows", "electrical": "electrical", "lighting": "electrical", "plumbing": "plumbing",
                  "mechanical": "mechanical", "hvac": "mechanical", "paint": "wall_finishes", "wall covering":
                  "wall_finishes", "acoustical ceiling": "ceilings", "ceilings": "ceilings"}

def profile_for_package(package: dict | None) -> str:
    """The suite profile of a work package: its suite, else its trade, else General."""
    if not isinstance(package, dict):
        return "general"
    for key in (package.get("suite_id"), package.get("trade")):
        name = str(key or "").strip().lower()
        if name in _TRADE_PROFILE:
            return _TRADE_PROFILE[name]
    return "general"


def project_profile(project_id: str | None) -> str:
    """The suite the person is working in: the project's active work package (the Suite / trade switcher). A project
    from before packages is a Flooring project (project_scope.projection gives it the legacy Flooring package)."""
    if not project_id:
        return "workspace"
    try:
        import store
        from project_scope import active_package
        return profile_for_package(active_package(store.get_project(project_id) or {}))
    except Exception:  # noqa: BLE001 - an unreadable record works as General: every tool stays reachable
        return "general"


# Not the specification readers: offered when the request is about the spec (the SPECS group), so a spec read never
# rides along on a quantity or price question.
COMMON = frozenset("""
list_rfis create_rfi verify_takeoff get_candidate_image read_project_notes
""".split()) | frozenset("takeoff_method propose_floor_from_walls trace_open_area get_sheet_vectors reconcile_rooms".split())
# ^ the hand-tracing tools and the method on every suite (live 2026-11-08: with the floor model off, a floor takeoff on a
# General or Doors & windows project had no tool to trace with, and new projects open on those; Fire Station and
# a tester's Office Building run ended "say go and I'll trace". owner: every takeoff works through the agent, model on or off.)
# General: every trade's one-call takeoff and the hands a takeoff hands off to (owner 2026-10-25: "the general suite
# should have access to every tool but still be able to use them extremely efficiently")
ONE_CALL = frozenset("""
floor_takeoff floor_model_start floor_model_status derive_base derive_transitions reconcile_rooms
trade_takeoff count_takeoff doors_windows_takeoff wall_finish_takeoff elevation_wall_area painter_trim_takeoff ceiling_takeoff
framing_takeoff roof_takeoff list_systems measure_systems symbol_sweep trace_line combine_candidates get_sheet_vectors
""".split())


def requested_groups(text: str) -> set[str]:
    return {group for group, cue in CUES.items() if cue.search(text or "")}


# Groups a request adds to its suite's base list: work that is not a trade (a price, an export, a spec clause, a review
# edit). A trade named outside the suite needs no group: its one-call tool is in the index and runs by name.
REQUEST_GROUPS = ("specs", "estimating", "deliverables", "review", "plans", "library", "learning", "inbox", "notes")


def base_names(profile: str) -> set[str]:
    """A suite's fixed list: the same bytes on every ordinary prompt, so its prompts share one cached prefix."""
    if profile == "workspace":
        return set(CORE) | LIBRARY | ESTIMATING | INBOX | LEARNING
    names = set(CORE) | COMMON
    if profile == "general":
        names |= ONE_CALL
    for group in SUITE_GROUPS.get(profile, ()):
        names |= GROUPS[group]
    return names


def tool_names(profile: str, text: str = "") -> set[str]:
    """The suite's base list plus the non-trade groups the request names (before authorization filtering). A turn whose
    request names none of them sends exactly the base list."""
    names = base_names(profile)
    if profile == "workspace":
        return names
    for group in requested_groups(text) & set(REQUEST_GROUPS):
        names |= GROUPS[group]
    # Roofs have no one-call room detector: offer the source-line tracer and assembly readers explicitly.
    if "roofing" in requested_groups(text):
        names |= ROOFING
    # Siding and storefront asks on another suite get their one-call tool, not the whole group (2026-11-20)
    asked = requested_groups(text)
    if "siding" in asked:
        names |= {"siding_takeoff", "soffit_fascia_takeoff"}
    if "glazing" in asked:
        names |= {"glazing_takeoff"}
    lowered = (text or "").lower()
    if "library intake" in lowered or "library assistance request" in lowered:
        names |= LIBRARY
    if "pre-bid review" in lowered:
        names |= {"get_estimate_review_context", "read_review_evidence", "propose_estimate_review"}
    return names


def added_in_order(profile: str, text: str = "", tail: str = "", extra=(), mentioned=lambda line: set()) -> list[str]:
    """The tools ``tool_names`` adds to the suite's base list, in the order the conversation first asked for them, so
    the list only ever grows at its end. ``text`` is the conversation's asks newest first, one or more lines each
    (assistant._selection_seed), so it is read from the last line up; ``tail`` (the page the person is on) and ``extra``
    (tools a server step requires this turn) come last because they change from turn to turn; ``mentioned(line)``: the
    authorized tools a line names. The provider renders the tool definitions as one prefix: a group asked for later is
    appended instead of inserted, so the definitions before it stay the same bytes (DeepSeek's prefix cache)."""
    base = base_names(profile)
    out, seen = [], set(base)

    def add(names):
        for name in sorted(set(names) - seen):
            seen.add(name)
            out.append(name)
    for line in [*reversed((text or "").split("\n")), tail or ""]:
        add(tool_names(profile, line))
        add(mentioned(line))
    add(extra)
    return out


def _short(description: str, limit: int = 96) -> str:
    text = " ".join(str(description or "").split())
    cut = re.split(r"(?<=[.;:])\s", text, maxsplit=1)[0]
    return (cut if len(cut) <= limit else cut[:limit - 1].rstrip() + "…").rstrip(".;:")


def index_text(offered: list[dict], available: list[dict]) -> str:
    """One line per authorized tool that is not offered this turn: call any of them by name."""
    have = {tool["name"] for tool in offered}
    rest = [tool for tool in available if tool["name"] not in have]
    if not rest:
        return ""
    lines = [f"- {tool['name']}: {_short(tool.get('description'))}" for tool in rest]
    return ("# MORE TOOLS (authorized here, not loaded: call one directly by name, with no discover_tools step; if an "
            "argument is wrong its schema comes back)\n" + "\n".join(lines))
