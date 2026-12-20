"""Current authorized catalog and optional relevant bundles, not execution grants."""
import os
import re

from fastapi import HTTPException

from agent_runtime.receipts import digest

BUNDLES = ("all", "workspace", "documents", "measurement", "estimating", "review", "deliverables", "flooring", "drywall", "learning", "other")
GROUPS = {
    "learning": set("find_saved_workflows get_workflow_memory review_saved_workflow".split()),
    "documents": set("get_plan_index get_sheet_graph resolve_tag read_drawn_doors read_printed_scale read_sheet_text verify_drawing_evidence find_text search_drawings find_schedule query_table read_drawing_links name_sheets sheet_references read_room_finish_schedule schedule_plan_match review_hvac_schedule start_parse parse_status preview_takeoff_sheets get_sheet_image get_sheet_vectors link_sheet_revision list_sheet_revisions compare_takeoffs".split()),
    "measurement": set("get_annotations list_annotations trace_room one_click detect_rooms trace_line symbol_sweep get_candidate get_candidate_image combine_candidates list_candidates propose_candidates propose_floor_from_walls add_condition duplicate_condition split_condition set_multiplier set_alternate annotate verify_takeoff open_sheet floor_takeoff run_takeoff floor_model_start floor_model_status process_floor_sheet plan_finishes".split()),
    "estimating": set("read_costbook_records resolve_materials get_project_library set_project_library propose_price_edit propose_quantity_edit propose_estimate_changes find_manufacturer_coverage propose_coverage_edit send_takeoff_to_estimate build_estimate estimate_summary get_estimate_proposals preview_estimate_template apply_estimate_template add_bid_terms set_bid_terms set_proposal_warranty".split()),
    "review": set("list_rfis list_decisions create_rfi resolve_rfi delete_rfi raise_decision mark_verdict delete_verdict scope_duplicates scope_merge propose_condition_edit withdraw_condition_edit revise_proposal withdraw_proposal correct_accepted_shapes log_correction get_agent_operation record_addendum link_annotation edit_annotation".split()),
}
# Tools that never had a bundle sat in "other" and were only offered when the person typed their exact name.
GROUPS["measurement"].update(("floor_model_click", "get_wall_model", "get_candidates_image"))
GROUPS["measurement"].add("set_scale")   # an agent proposes a sheet scale; the person confirms (test 2026-11-21 ISSUE-06)
# The systems tracer (owner 2026-10-21, MEP and AEC linear takeoff): numbered networks the model names, not points it places.
GROUPS["measurement"].update(("list_systems", "get_systems_image", "list_system_stops", "measure_systems",
                               "read_riser_diagram"))
# Counts land on the canvas (live 2026-10-17, Set G P101: with only the read-only symbol_sweep offered, the chat
# counted 23 plumbing fixtures into its reply and placed none).
GROUPS["measurement"].update(("count_takeoff", "propose_symbol_count", "trade_takeoff", "wall_finish_takeoff",
                              "painter_trim_takeoff", "doors_windows_takeoff", "framing_takeoff", "ceiling_takeoff"))
GROUPS["measurement"].add("find_doors")       # the door detector on one sheet, free, on this computer (2026-11-21)
GROUPS["measurement"].add("move_condition_trade")
GROUPS["measurement"].update(("set_condition_height", "propose_missed_items"))   # the takeoff check step (2026-12-03)   # a condition to its trade, shapes kept (2026-11-21)
GROUPS["measurement"].add("roof_takeoff")     # roof plans: one deterministic call (2026-10-27)
GROUPS["measurement"].add("takeoff")       # the one takeoff entry point: names an object or trade, runs the right model or procedure
GROUPS["measurement"].add("elevation_wall_area")   # wall finish faces drawn on interior elevations (2026-11-05)
GROUPS["measurement"].add("trace_open_area")   # big open areas traced from the wall linework (2026-11-06)
GROUPS["measurement"].add("detect_pours")      # slab / footing / pad outlines from the vectors, for Keep / Dismiss (Pass 2 sitework)
GROUPS["measurement"].add("takeoff_method")
# the trade suites' quantity tools over shapes already taken off (trade_suites_api.py, 2026-11-20)
GROUPS["measurement"].update(("roof_accessories", "siding_takeoff", "soffit_fascia_takeoff", "glazing_takeoff", "ceiling_grid",
                              "electrical_rollup", "plumbing_rollup", "concrete_card", "masonry_card", "earthwork_takeoff"))
# phase 5 canvas tools: stitched sheets for a floor split at a match line
GROUPS["measurement"].update(("stitch_sheets", "align_stitch"))
# the person's own keep / delete / send-back of named shapes, as one approval card (2026-11-06)
GROUPS["measurement"].add("propose_shape_review")
GROUPS["review"].add("propose_shape_review")   # the floor / wall tile / base method, loaded on demand (2026-11-06)
GROUPS["review"].add("compare_sheets")   # which takeoffs an addendum's changed linework crosses (revision_api.py)
GROUPS["review"].update(("addendum_changes", "addendum_item_suggestions"))   # what one addendum changed / names (addendum_ai.py)
GROUPS["documents"].update(("reconcile_rooms", "add_attachments_to_project"))
GROUPS["estimating"].add("list_alternates")
# Project information the proposal prints (address, architect, owner, plan date, who it goes to), read off the plans or
# set from the person's words: offered with the deliverables (owner 2026-10-20: "people can input the project info if
# they want or they can have ai do it").
GROUPS["deliverables"] = {"read_project_info", "fill_project_info", "set_project_info", "rename_project"}
GROUPS["estimating"].add("draft_rfqs")     # vendor RFQ drafts (one per vendor); sending is the person's click
# The bid to the GC and purchase orders to vendors (owner 2026-10-21): drafts only, a person sends.
GROUPS["deliverables"].add("draft_proposal_email")
GROUPS["estimating"].add("draft_po")
# Company files attached in the chat during setup (library_intake): offered with the estimating tools, and on the first
# round of any turn that carries one (the attachment note names "library intake").
INTAKE_TOOLS = ("read_library_intake", "preview_library_import", "draft_library_assemblies", "keep_library_file",
                "add_attachments_to_library")
GROUPS["estimating"].update(INTAKE_TOOLS)
GROUPS["estimating"].update(("read_library_assistance", "propose_library_assistance", "get_estimate_review_context", "read_review_evidence", "propose_estimate_review"))
GROUPS["review"].update(("get_estimate_review_context", "read_review_evidence", "propose_estimate_review"))
# A takeoff turn reads the sheet, measures, corrects its own proposals and checks them: these travel together. They are
# offered with a project open whenever the request is takeoff-shaped OR names no topic at all ("yes", "continue",
# "do the rest"), so a follow-up never loses the hands the previous turn was using.
TAKEOFF_CORE = set(("get_annotations name_sheets get_plan_index get_sheet_image get_sheet_vectors query_table read_drawing_links "
                    "read_room_finish_schedule read_sheet_text find_text open_sheet floor_takeoff floor_model_start floor_model_status "
                    "floor_model_click list_systems get_systems_image measure_systems trade_takeoff wall_finish_takeoff elevation_wall_area ceiling_takeoff painter_trim_takeoff doors_windows_takeoff framing_takeoff roof_takeoff count_takeoff propose_symbol_count trace_room detect_rooms trace_line symbol_sweep get_candidate get_candidate_image get_candidates_image "
                    "list_candidates combine_candidates propose_candidates propose_floor_from_walls trace_open_area detect_pours withdraw_proposal "
                    "revise_proposal add_condition verify_takeoff plan_finishes takeoff_method "
                    # base, transitions, the wall model and the drawn-systems tracer (#776) are takeoffs too: a focused
                    # turn asking for base or conduit must not have to discover them first
                    "derive_base derive_transitions get_wall_model list_systems list_system_stops get_systems_image "
                    "measure_systems read_riser_diagram").split())
TAKEOFF_BUNDLES = {"measurement", "flooring", "drywall"}
BASE = set("read_project_notes read_project_records discover_tools get_project_model get_annotations verify_takeoff get_agent_operation list_projects open_project create_project".split())
# The estimate's three steps ride every project turn (a tester's sandbox 2026-10-22: "how's the estimate" and a re-tag
# follow-up carried no estimating cue, so estimate_summary came back "not available in this turn" and each paid a
# discover_tools round; the re-tagged area stayed on its old line because send_takeoff_to_estimate was not offered).
BASE |= {"estimate_summary", "build_estimate", "send_takeoff_to_estimate"}
# The project record's answers ride every project turn, first in the list (agent_tools.RECORD_TOOLS).
RECORD_TOOL_NAMES = {"lookup_mark", "room_facts", "door_facts", "project_status", "get_record", "search_record",
                     "project_review", "correct_record", "schedule_facts", "count_facts", "sheet_facts", "project_facts",
                     "spec_facts"}
BASE |= RECORD_TOOL_NAMES
GROUPS["documents"].update(RECORD_TOOL_NAMES - {"correct_record"})
GROUPS["review"].add("correct_record")
# read_drawing_links and query_table rows hand the model spec_targets[].next_tool (read_spec_section) for printed
# specification citations; the two read-only spec readers travel with them so a citation can be followed in the same
# round instead of after a discover_tools trip.
CITATION_READERS = {'read_spec_section', 'read_spec_clause'}
TAKEOFF_CORE |= CITATION_READERS
RETRIEVAL_CORE = BASE | {'get_plan_index','query_table','read_drawing_links','read_sheet_text',
                         'get_candidate','get_candidate_image','get_sheet_image','verify_drawing_evidence'} | CITATION_READERS
SPEC_EVIDENCE_CORE = {'get_spec_index','get_spec_sections','get_spec_coverage','get_spec_trades','get_spec_trade_packet','read_spec_article',
                      'search_specifications','read_spec_clause','read_spec_section','quote_spec_clause'}
GROUPS['documents'].update(('get_spec_trades','get_spec_trade_packet','read_spec_article'))
GROUPS['documents'].update(('get_spec_index','get_spec_sections','get_spec_coverage','search_specifications','index_specification','read_spec_clause','read_spec_section','quote_spec_clause'))
GROUPS['documents'].update(('get_spec_instructions','read_spec_instruction'))
GROUPS['documents'].update(('get_spec_requirements','read_spec_requirement','propose_spec_requirement'))


def bundle_for(spec):
    if isinstance(spec.get("suite"), str) and spec["suite"] in BUNDLES:   # a tool shared by suites, or a suite with no bundle of its own, stays in its group
        return spec["suite"]
    if not spec.get("scoped", True):
        return "workspace"
    if spec["name"].startswith("export_") or spec["name"] in ("rfi_email", "rfi_package"):
        return "deliverables"
    return next((group for group, names in GROUPS.items() if spec["name"] in names), "other")


def principal(token):
    """Use the same current token/seat authorities as HTTP execution."""
    from starlette.requests import Request
    from deps import current_user, AGENT_TOKEN_HEADER
    if not token:
        return None
    request = Request({"type": "http", "method": "GET", "path": "/api/assistant/tool-catalog",
        "query_string": b"", "headers": [(AGENT_TOKEN_HEADER.lower().encode(), token.encode())]})
    try:
        return current_user(request)
    except HTTPException:
        return None


def available(project_id, user):
    import agent_tools
    import store
    from deps import is_read_only
    from project_access import can_access
    from agent_runtime.tool_effects import CONTRACTS, effects_for
    if not user:
        return []
    if project_id and (not store.is_safe_id(project_id) or not store.get_project(project_id)):
        raise HTTPException(404, "Project not found")
    if project_id and not can_access(project_id, user, "read"):
        raise HTTPException(403, "You don't have access to this project")
    writable = not is_read_only(user) and (not project_id or can_access(project_id, user, "edit"))
    result = []
    for schema in agent_tools.schemas(project_open=bool(project_id), project_id=project_id):
        if schema['name'] in ('read_library_assistance', 'propose_library_assistance', *INTAKE_TOOLS) and 'precon_manager' not in (user.get('role'), user.get('person_role')):
            continue
        contract = effects_for(schema["name"])
        potential_write = contract.changes_domain
        # Conditional contracts are resolved separately: e.g. start_parse and
        # analysis with propose:true must not be advertised to a view-only seat.
        conditional_write = any(e.value in ("propose", "mutate", "paid_work") for rule in CONTRACTS[schema["name"]].conditional for e in rule.effects)
        if (potential_write or conditional_write) and not writable:
            continue
        result.append(schema)
    return result


def catalog(project_id, user, bundle="all", offset=0, limit=10, q=""):
    import agent_tools
    if bundle not in BUNDLES:
        raise HTTPException(422, "Unknown tool bundle")
    schemas = available(project_id, user)
    rows = [{**schema, "bundle": bundle_for(agent_tools.BY_NAME[schema["name"]]),
             "effects": agent_tools.BY_NAME[schema["name"]]["effects"]} for schema in schemas]
    selected = rows if bundle == "all" else [row for row in rows if row["bundle"] == bundle]
    search={}
    if q.strip():
        from agent_runtime.tool_retrieval import ranked_names
        names=ranked_names(selected,q,limit=len(selected))
        by_name={row['name']:row for row in selected}
        selected=[by_name[name]for name in names]
        search={'q':q,'search_notice':'Ranked tool metadata only, not source evidence. Clear q to browse the full authorized catalog.'}
    page = selected[offset:offset + limit]
    return {**search,"schema": "opentakeoff.tool_catalog.v1", "namespace": "assistant", "tools": page,
        "available_count": len(rows), "count": len(selected), "offset": offset,
        "next_offset": offset + len(page) if offset + len(page) < len(selected) else None,
        "bundles": [{"id": name, "count": len(rows) if name == "all" else sum(row["bundle"] == name for row in rows)} for name in BUNDLES],
        "execution_authority": "Current route, actor, source, revision, approval and spending checks still apply."}


# Whole-word cues per bundle; a trailing "*" allows any suffix (room -> rooms, measur* -> measure/measuring).
# Substring matching misfired ("discount" -> count, "database" -> base, "already" -> read) and missed trade words.
_CUES = {
    "documents": "find search* schedule* document* spec specs specification* read reads reading sheet* drawing* plan plans "
                 "legend* note* notes keynote* finish finishes abbreviation* page pages detail* upload* addend*",
    "measurement": "measur* wall walls count* trace* takeoff* room* quantit* area* length* propos* footprint* conduit "
                   "placement* analys* surface* volume* door* window* fixture* outlet* receptacle* device* light* "
                   "ceiling* paint* drywall carpet* lvt vct tile* sf lf square linear perimeter* outline* boundar* "
                   "corridor* hall* restroom* office* classroom* split* merge* missed "
                   "roof* epdm tpo flashing parapet* plumbing hvac duct* pipe* piping mechanical electrical "
                   "framing stud* concrete rebar masonry insulation waterproof* sitework earthwork excav* "
                   "asphalt paving landscape* steel millwork casework",
    "estimating": "price* pricing estimat* cost* assembl* labor equipment bid totals alternate* margin* markup* "
                  "overhead profit",
    "review": "rfi rfis review* decision* change* addendum compare* withdraw* revis* wrong fix* correct* redo undo "
              "build-up buildup",
    "deliverables": "export* download* report* proposal email* draft* workbook* dxf marked pdf address* architect* "
                    "owner* info information jobsite",
    "flooring": "floor floors flooring base transition* roll* tile* carpet* lvt vct resilient",
    "drywall": "drywall gypsum gwb",
    "learning": "workflow* remember* usual saved learned learning allowance*",
}
_CUE_RES = {bundle: re.compile(r"\b(?:" + "|".join(re.escape(w[:-1]) + r"\w*" if w.endswith("*") else re.escape(w) + r"\b"
                                                     for w in words.split()) + r")", re.I)
            for bundle, words in _CUES.items()}
_TAKE_OFF = re.compile(r"\btake\s*-?\s*offs?\b|\bfloor\s+model\b", re.I)
# Only a standalone greeting/acknowledgment can omit the large takeoff fallback.
# Ambiguous continuations ("yes", "continue") and greetings containing work keep
# their tools. Required/discovered tools and current authorization still apply.
_SOCIAL_ONLY = re.compile(r"\s*(?:hi|hello|hey|thanks|thank\s+you)[.!?,\s]*", re.I)


def initial_bundles(message):
    text = message or ""
    chosen = {bundle for bundle, cue in _CUE_RES.items() if cue.search(text)}
    if 'library assistance request' in text.lower():
        chosen.add('estimating')
    if _TAKE_OFF.search(text):
        chosen |= {"measurement", "documents"}
    if re.search(r"\bbuild\s*-?\s*ups?\b", text, re.I):
        chosen.add("review")
    # Existing-row corrections are build-up review work even when the person
    # calls them a source-description or product fix rather than a "build-up".
    if re.search(r"\b(?:patch|edit|fix|correct|repair|rename|update)\b[^.!?\n]{0,140}"
                 r"\b(?:conditions?|rows?|build[- ]?up)\b", text, re.I):
        chosen.add("review")
    return chosen


def selection(project_id, token, message, discovered=(), previous_context=None, required=(), focused=False, hint=""):
    """focused: a model that pays for every schema token in latency (an open model on OpenRouter) gets the request's own
    bundles and the takeoff core even where the hosted stable mode fixes the whole catalogue (a tester's sandbox 2026-10-22,
    DeepSeek: every turn opened at ~53k prompt tokens); discover_tools (BASE) still finds the rest. hint: words from the
    page the person is on, read after the conversation's asks."""
    import agent_tools
    import store
    user = principal(token)
    if user is None:
        raise HTTPException(401, "The current tool catalog needs a valid actor token")
    schemas = available(project_id, user)
    record = store.get_project(project_id) if project_id else {}
    context = digest({"project_id": project_id, "actor": user, "scope": {key: (record or {}).get(key) for key in
        ("active_work_package_id", "work_package_version", "work_packages", "source_files")}, "tools": schemas})
    selected = set(discovered) if context == previous_context else set()
    if not scoped_enabled():
        message = (message or "") + (hint or "")
    if os.getenv('OTP_AGENT_TOOL_MODE','full').strip().lower()=='retrieval':
        from agent_runtime.tool_retrieval import positive_task,ranked_names
        task=positive_task(message)
        mentioned={schema['name'] for schema in schemas if re.search(r'(?<!\w)'+re.escape(schema['name'])+r'(?!\w)',task,re.I)}
        names=RETRIEVAL_CORE|selected|set(required)|mentioned|set(ranked_names(schemas,task,limit=12))
        # Search, bounded continuation and exact quote verification form one
        # evidence workflow. Metadata ranking must not hide its recovery tools.
        if re.search(r'\b(?:specs?|specifications?|project\s+manual)\b',task,re.I):
            names |= SPEC_EVIDENCE_CORE
        if re.search(r'\b(?:assembl(?:y|ies)|templates?|costbook|cost\s+library|crews?|productivity)\b',task,re.I):
            names |= {'list_library','read_costbook_records','get_project_library'}
        if 'library intake' in task.lower() or 'add_attachments_to_library' in task:
            names |= set(INTAKE_TOOLS) | {'read_costbook_records', 'list_library'}
        if 'library assistance request' in task.lower():
            names |= {'read_library_assistance', 'propose_library_assistance', 'read_costbook_records', 'list_library'}
        if 'pre-bid review' in task.lower():
            names |= {'get_estimate_review_context', 'read_review_evidence', 'propose_estimate_review', 'read_project_records', 'estimate_summary'}
        return [schema for schema in schemas if schema['name'] in names],context,selected
    if scoped_enabled():
        # The suite the person is working in picks the hands (agent_runtime/suite_scope.py, owner 2026-10-25): one fixed
        # list per suite, ~45-60 schemas instead of the whole catalogue or ~80 by keyword. Every other authorized tool is
        # listed by name (suite_scope.index_text) and runs when the model calls it.
        from agent_runtime import suite_scope
        profile = suite_scope.project_profile(project_id)

        def mentioned(line):
            return {schema["name"] for schema in schemas
                    if re.search(r"(?<!\w)" + re.escape(schema["name"]) + r"(?!\w)", line, re.I)}
        # Fixed per suite (one cached prefix): a discovered or indexed tool runs when called by name, so it is not added.
        # The base list in catalogue order, then what the conversation's asks added, in the order they asked: a later
        # ask appends to the list and never reorders the definitions before it (the provider's prefix cache).
        by_name = {schema["name"]: schema for schema in schemas}
        base = suite_scope.base_names(profile)
        added = suite_scope.added_in_order(profile, message, hint, required, mentioned)
        return ([schema for schema in schemas if schema["name"] in base]
                + [by_name[name] for name in added if name in by_name]), context, selected
    if project_id and fixed_project_list() and not focused:
        # Live 2026-10-18 (Multi-Trade, 7 prompts, $1.82): stable mode re-picked bundles from each prompt's wording, so
        # "count the plumbing fixtures" and "export the marked set" each sent a new tool list, and with it a new
        # doctrine; the cache is a prefix (tools -> system), so each paid a fresh 1-hour write of 54-56k tokens (~$0.22)
        # where a read costs ~$0.011. Hosted turns in a project now get the whole authorized catalogue in catalogue
        # order: one list per project, actor and permission set, so every prompt after the first reads the prefix.
        # Measured: the extra ~12k tokens read per round cost less than one avoided write per ~90 rounds, and nothing
        # is left to discover (a discovery that adds a tool mid-turn is a second full write, as the export turn showed).
        return schemas, context, selected
    bundles = initial_bundles(message) | {"workspace"}
    # Server-validated approval continuations need their exact action on the
    # first round, even when "Continue approved request" has no bundle keyword.
    # Intersect with current available schemas; this never grants authority.
    mentioned = {schema["name"] for schema in schemas
                 if re.search(r"(?<!\w)" + re.escape(schema["name"]) + r"(?!\w)", message, re.I)}
    names = BASE | selected | set(required) | mentioned
    if "library intake" in message.lower():
        names |= set(INTAKE_TOOLS) | {"read_costbook_records", "list_library"}
    topical = bundles - {"workspace"}
    social_only = focused and bool(_SOCIAL_ONLY.fullmatch(message or ""))
    if project_id and (topical & TAKEOFF_BUNDLES or (not topical and not social_only)):
        names |= TAKEOFF_CORE
    offered = [schema for schema in schemas if schema["name"] in names or bundle_for(agent_tools.BY_NAME[schema["name"]]) in bundles]
    return offered, context, selected


def relevant_enabled():
    return os.getenv("OTP_AGENT_TOOL_MODE", "full").strip().lower() in ("relevant","stable","retrieval","scoped")


def scoped_enabled():
    """Suite-scoped tools (production's stable mode, and "scoped"). "relevant" keeps the older keyword bundles and
    "full" the whole catalogue, for comparison runs."""
    return os.getenv("OTP_AGENT_TOOL_MODE", "full").strip().lower() in ("stable", "scoped")


def index_for(project_id, token, offered):
    """The MORE TOOLS index for a turn's offered list: every other tool this actor may call here, one line each."""
    from agent_runtime import suite_scope
    user = principal(token)
    if user is None:
        return ""
    return suite_scope.index_text(offered, available(project_id, user))


def authorized_schema(project_id, token, name):
    """The current schema of a tool this actor may call here but that was not offered this round, else None."""
    user = principal(token)
    if user is None:
        return None
    return next((schema for schema in available(project_id, user) if schema["name"] == name), None)


def stable_enabled():
    return os.getenv("OTP_AGENT_TOOL_MODE","full").strip().lower()=="stable"


def fixed_project_list():
    """Stable mode on a hosted workspace: a project turn offers its whole authorized catalogue, the same bytes every
    prompt, so the 1-hour cached prefix (tools, then the static system blocks) is read instead of rewritten. Self-host
    keeps the per-prompt bundles: it sends no cache marks, so a longer fixed list would only cost tokens there."""
    import claude
    return stable_enabled() and claude.hosted_enabled()
# the takeoff check's own fixes (propose_missed_items) and a condition's printed mounting height (2026-12-04)
GROUPS["measurement"].update(("propose_missed_items", "set_condition_height"))
