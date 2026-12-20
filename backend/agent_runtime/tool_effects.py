"""Tool effects are descriptive contracts, never proof of authorization.

Model arguments describe what a call may attempt. Domain routes remain the
authority for access, revisions and manager delegation. Later policy checks
can consume this metadata without relying on the legacy rendering ``kind``.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
from typing import Any


class Effect(str, Enum):
    READ = "read"
    CHANGE_TARGET = "change_target"
    PROPOSE = "propose"
    WITHDRAW_PROPOSAL = "withdraw_proposal"
    MUTATE = "mutate"
    CORRECT_ACCEPTED = "correct_accepted"
    DESTRUCTIVE = "destructive"
    PAID_WORK = "paid_work"
    EXPORT = "export"
    FEEDBACK = "feedback"


class Authority(str, Enum):
    SEAT = "authenticated_seat"
    PROJECT = "project_actor"
    OWN_PROPOSAL = "own_pending_proposal"
    MANAGER_DELEGATION = "active_manager_delegation"
    EXPLICIT_ACTION = "explicit_action_authority"


class Coverage(str, Enum):
    STATE = "state_snapshot"
    FILTERED = "filtered_or_capped"
    REGION = "requested_region"
    SEARCH = "search_with_unsearched_or_withheld"
    OPERATION = "operation_result"


@dataclass(frozen=True)
class ConditionalEffect:
    argument: str
    effects: frozenset[Effect]
    prerequisites: tuple[str, ...] = ()


@dataclass(frozen=True)
class ToolEffects:
    effects: frozenset[Effect]
    authority: Authority = Authority.PROJECT
    prerequisites: tuple[str, ...] = ("project_access",)
    coverage: Coverage = Coverage.OPERATION
    conditional: tuple[ConditionalEffect, ...] = ()

    def resolve(self, args: dict[str, Any] | None = None) -> ToolEffects:
        """Resolve potential effects; boolean flags are not authorization."""
        effects = set(self.effects)
        requirements = list(self.prerequisites)
        for rule in self.conditional:
            if (args or {}).get(rule.argument) is True:
                effects.update(rule.effects)
                requirements.extend(rule.prerequisites)
        return replace(self, effects=frozenset(effects),
                       prerequisites=tuple(dict.fromkeys(requirements)), conditional=())

    @property
    def changes_domain(self) -> bool:
        return bool(self.effects & {Effect.PROPOSE, Effect.WITHDRAW_PROPOSAL,
                                   Effect.MUTATE, Effect.CORRECT_ACCEPTED,
                                   Effect.DESTRUCTIVE, Effect.PAID_WORK, Effect.FEEDBACK})

    def as_dict(self) -> dict[str, Any]:
        return {"effects": sorted(e.value for e in self.effects),
                "authority": self.authority.value,
                "prerequisites": list(self.prerequisites),
                "coverage": self.coverage.value,
                "conditional": [{"argument": r.argument,
                                 "effects": sorted(e.value for e in r.effects),
                                 "prerequisites": list(r.prerequisites)} for r in self.conditional]}


R = Effect.READ
M = Effect.MUTATE
P = Effect.PROPOSE
CONTRACTS: dict[str, ToolEffects] = {}


def _group(names: str, *effects: Effect, authority: Authority = Authority.PROJECT,
           prerequisites: tuple[str, ...] = ("project_access",),
           coverage: Coverage = Coverage.OPERATION,
           conditional: tuple[ConditionalEffect, ...] = ()) -> None:
    for name in names.split():
        if name in CONTRACTS:
            raise ValueError(f"duplicate tool effect contract: {name}")
        CONTRACTS[name] = ToolEffects(frozenset(effects), authority, prerequisites, coverage, conditional)


_group("get_project_model list_alternates list_rfis list_decisions get_project_library "
       "parse_status estimate_summary scope_duplicates preview_estimate_template get_estimate_proposals", R,
       coverage=Coverage.STATE)
_group("get_annotations get_plan_index get_sheet_graph review_hvac_schedule resolve_tag list_sheet_revisions compare_sheets addendum_changes addendum_item_suggestions list_annotations verify_takeoff", R,
       coverage=Coverage.FILTERED)
_group("get_agent_operation", R, coverage=Coverage.OPERATION)
# the project record's answers (project_record/answers.py): reads of the linked record
_group("lookup_mark room_facts door_facts get_record search_record schedule_facts count_facts sheet_facts project_facts "
       "spec_facts", R, coverage=Coverage.FILTERED)
_group("project_status project_review", R, coverage=Coverage.STATE)
# a proposed record correction: a review card only; a person's session confirms it (POST /record/correct refuses agents)
_group("correct_record", R, P, prerequisites=("project_edit_access", "explicit_correction_request"))
_group("find_saved_workflows get_workflow_memory review_saved_workflow", R,
       prerequisites=("project_edit_access", "current_personal_seat", "learning_consent", "learning_agent_enabled"),
       coverage=Coverage.FILTERED)
_group("read_project_notes read_project_records", R, coverage=Coverage.FILTERED)
_group("read_project_info", R, prerequisites=("project_access", "source_sheet"), coverage=Coverage.FILTERED)
_group("fill_project_info", R, M, prerequisites=("project_access", "source_sheet"))
_group("set_project_info set_proposal_warranty", R, M)
_group("rename_project", R, M, prerequisites=("project_edit_access",))
_group("get_estimate_review_context read_review_evidence", R, coverage=Coverage.FILTERED)
_group("propose_estimate_review", R, P, prerequisites=("project_edit_access", "current_review_revision", "exact_record_evidence"))
_group("read_library_assistance", R, authority=Authority.SEAT, prerequisites=("active_company_admin", "private_request_owner", "library_revision"))
_group("propose_library_assistance", R, P, authority=Authority.SEAT, prerequisites=("active_company_admin", "private_request_owner", "library_revision", "validated_draft"))
_group("read_library_intake", R, authority=Authority.SEAT, prerequisites=("active_company_admin", "intake_owner"))
_group("add_attachments_to_library", R, P, authority=Authority.SEAT, prerequisites=("active_company_admin",))
_group("preview_library_import draft_library_assemblies keep_library_file", R, P, authority=Authority.SEAT,
       prerequisites=("active_company_admin", "intake_owner", "validated_draft"))
_group("get_spec_index get_spec_sections get_spec_coverage get_spec_trades get_spec_trade_packet", R, coverage=Coverage.FILTERED)
_group("read_spec_article read_spec_clause read_spec_section quote_spec_clause get_spec_instructions read_spec_instruction", R, prerequisites=("project_access","source_revision"),coverage=Coverage.FILTERED)
_group("search_specifications", R, prerequisites=("project_access","source_revision"),coverage=Coverage.SEARCH)
_group("get_spec_requirements read_spec_requirement", R, prerequisites=("project_access","source_revision"),coverage=Coverage.FILTERED)
_group("propose_spec_requirement", R,P, prerequisites=("project_access","source_revision","work_package_context"),coverage=Coverage.OPERATION)
_group("index_specification", R,M, prerequisites=("project_access","source_revision","local_parser_runtime"),coverage=Coverage.OPERATION)
_group("process_floor_sheet", R, M, prerequisites=("project_edit_access", "source_sheet", "physical_scale"), coverage=Coverage.OPERATION)
_group("preview_takeoff_sheets", R, coverage=Coverage.STATE)
_group("get_candidate get_candidate_image get_candidates_image", R, prerequisites=("project_access", "actor_scoped_candidate", "source_revision", "calibration_dependencies"), coverage=Coverage.REGION)
_group("combine_candidates", R, prerequisites=("project_access", "actor_scoped_candidate", "source_revision", "calibration_dependencies"))
_group("list_candidates", R, prerequisites=("project_access", "actor_scoped_candidate", "source_revision"), coverage=Coverage.FILTERED)
_group("propose_candidates", R, P, prerequisites=("project_access", "actor_scoped_candidate", "source_revision", "calibration_dependencies", "compatible_condition"))
_group("read_sheet_text verify_drawing_evidence find_text read_drawn_doors read_printed_scale get_sheet_image get_sheet_vectors trace_room one_click "
       "get_wall_model read_room_finish_schedule", R,
       prerequisites=("project_access", "source_sheet"), coverage=Coverage.REGION)
_group("search_drawings symbol_sweep reconcile_rooms query_table read_drawing_links find_schedule name_sheets sheet_references compare_takeoffs schedule_plan_match", R, coverage=Coverage.SEARCH)
_group("read_costbook_records discover_tools takeoff_method list_projects list_library resolve_materials draft_company_setup", R, authority=Authority.SEAT,
       prerequisites=("authenticated_seat",), coverage=Coverage.FILTERED)
_group("list_inbox read_inbox_message search_job_mail read_mail_quote", R, authority=Authority.SEAT, prerequisites=("authenticated_seat",), coverage=Coverage.FILTERED)
# reads the action an Inbox message offers; running it is the person's click in the Inbox (inbox_actions.execute)
_group("propose_inbox_action", R, authority=Authority.SEAT, prerequisites=("authenticated_seat",))
_group("open_project", R, Effect.CHANGE_TARGET, authority=Authority.SEAT,
       prerequisites=("authenticated_seat", "target_project_access"), coverage=Coverage.STATE)
_group("create_project", R, M, Effect.CHANGE_TARGET, authority=Authority.SEAT,
       prerequisites=("authenticated_seat", "project_creation_permission"))

_propose = (ConditionalEffect("propose", frozenset({P}), ("existing_condition",)),)
_group("detect_rooms trace_line", R, coverage=Coverage.SEARCH,
       prerequisites=("project_access", "source_sheet"), conditional=_propose)
# the systems tracer: list and picture are reads; measure issues candidate IDs only (propose_candidates writes)
_group("list_systems get_systems_image list_system_stops read_riser_diagram", R, prerequisites=("project_access", "source_sheet"), coverage=Coverage.REGION)
_group("measure_systems", R, coverage=Coverage.SEARCH, prerequisites=("project_access", "source_sheet", "physical_scale"))
_group("floor_model_start", R, coverage=Coverage.STATE,
       prerequisites=("project_access", "source_sheet", "physical_scale", "floor_model_service"))
_group("open_sheet", R, Effect.CHANGE_TARGET, coverage=Coverage.STATE, prerequisites=("project_access", "source_sheet"))
# stitched sheets (stitch_tools.py): a working-surface change on the canvas, never a quantity; align is refused while
# takeoff lives on the stitch
_group("stitch_sheets align_stitch", R, M, coverage=Coverage.OPERATION, prerequisites=("project_edit_access", "source_sheet"))
_group("floor_takeoff", R, P, coverage=Coverage.OPERATION,
       prerequisites=("project_access", "source_sheet", "physical_scale", "floor_model_service", "compatible_condition"))
_group("wall_finish_takeoff painter_trim_takeoff ceiling_takeoff", R, P, coverage=Coverage.OPERATION,
       prerequisites=("project_access", "source_sheet", "compatible_condition"))
_group("trade_takeoff", R, P, coverage=Coverage.OPERATION,
       prerequisites=("project_access", "source_sheet", "compatible_condition"))
_group("doors_windows_takeoff find_doors move_condition_trade", R, P, coverage=Coverage.OPERATION,
       prerequisites=("project_access", "source_sheet", "compatible_condition"))
_group("framing_takeoff", R, P, coverage=Coverage.OPERATION,
       prerequisites=("project_access", "source_sheet", "compatible_condition"))
_group("run_takeoff", R, P, M, coverage=Coverage.OPERATION,
       prerequisites=("project_access", "source_sheet", "compatible_condition"))
_group("takeoff", R, P, M, coverage=Coverage.OPERATION,
       prerequisites=("project_access", "source_sheet", "compatible_condition"))
_group("roof_takeoff", R, P, coverage=Coverage.OPERATION,
       prerequisites=("project_access", "source_sheet", "compatible_condition"))
_group("count_takeoff", R, P, coverage=Coverage.OPERATION,
       prerequisites=("project_access", "source_sheet", "compatible_condition"))
_group("floor_model_status", R, coverage=Coverage.SEARCH,
       prerequisites=("project_access", "own_floor_model_job", "source_revision", "calibration_dependencies"))
_group("floor_model_click", R, coverage=Coverage.REGION,
       prerequisites=("project_access", "own_floor_model_job", "source_revision", "calibration_dependencies"))
# the trade suites (trade_suites_api.py): figure from shapes already taken off; propose:true writes pending build-up rows
_group("roof_accessories siding_takeoff soffit_fascia_takeoff glazing_takeoff ceiling_grid electrical_rollup plumbing_rollup concrete_card masonry_card earthwork_takeoff",
       R, P, coverage=Coverage.OPERATION, prerequisites=("project_access", "existing_condition"))
_group("derive_base", R, coverage=Coverage.SEARCH,
       prerequisites=("project_access", "source_floor_shapes", "physical_scale"), conditional=_propose)
_group("derive_transitions", R, coverage=Coverage.SEARCH,
       prerequisites=("project_access", "source_conditions", "physical_scale"), conditional=_propose)
_group("propose_missed_items", R, P, coverage=Coverage.SEARCH,
       prerequisites=("project_access", "source_sheet", "existing_condition", "overlay_verification"))
_group("set_condition_height", R, P, coverage=Coverage.OPERATION, prerequisites=("project_access", "existing_condition"))
_group("propose_takeoff propose_symbol_count", R, P, coverage=Coverage.SEARCH,
       prerequisites=("project_access", "source_sheet", "existing_condition", "overlay_verification"))
_group("elevation_wall_area", R, P, coverage=Coverage.REGION,
       prerequisites=("project_access", "source_sheet", "physical_scale", "existing_condition", "overlay_verification"))
_group("trace_open_area", R, coverage=Coverage.REGION,
       prerequisites=("project_access", "source_sheet", "physical_scale"), conditional=_propose)
_group("detect_pours", R, coverage=Coverage.REGION,
       prerequisites=("project_access", "source_sheet", "physical_scale"), conditional=_propose)
_group("propose_floor_from_walls", R, P, coverage=Coverage.REGION,
       prerequisites=("project_access", "source_sheet", "physical_scale", "existing_condition", "overlay_verification"))
# reads the plan's printed finish codes; apply:true moves pending proposals onto the condition their tag box names
_group("plan_finishes", R, coverage=Coverage.SEARCH, prerequisites=("project_access", "source_sheet"),
       conditional=(ConditionalEffect("apply", frozenset({P}), ("own_pending_proposal", "existing_condition")),))
_group("revise_proposal", R, P, authority=Authority.OWN_PROPOSAL,
       prerequisites=("project_access", "own_pending_proposal", "overlay_verification"))
_group("withdraw_proposal withdraw_condition_edit", R, Effect.WITHDRAW_PROPOSAL,
       authority=Authority.OWN_PROPOSAL, prerequisites=("project_access", "own_pending_proposal"))
_group("correct_accepted_shapes", R, Effect.CORRECT_ACCEPTED,
       authority=Authority.MANAGER_DELEGATION,
       prerequisites=("project_access", "annotations_revision", "active_manager_delegation",
                      "source_evidence", "protected_seals", "overlay_verification"))
# keep / delete / dismiss the shapes the PERSON named: one exact approval card, their click is the authority (shape_review.py)
_group("propose_shape_review", R, M, Effect.DESTRUCTIVE, authority=Authority.EXPLICIT_ACTION,
       prerequisites=("project_access", "annotations_revision", "approved_shape_review", "protected_seals"))
_group("propose_condition_edit", R, P,
       prerequisites=("project_access", "existing_condition", "source_evidence"))
_group("set_scale", R, P, prerequisites=("project_access",))   # set unconfirmed; the person confirms (ISSUE-06)
_group("raise_decision", R, P, M,
       prerequisites=("project_access", "estimate_revision", "source_evidence"))

_group("add_condition duplicate_condition split_condition set_multiplier annotate link_annotation edit_annotation "
       "mark_verdict set_project_library record_addendum", R, M)
_group("set_alternate log_correction create_rfi resolve_rfi add_bid_terms set_bid_terms", R, M,
       prerequisites=("project_access", "estimate_revision"))
CONTRACTS["log_correction"] = replace(CONTRACTS["log_correction"], effects=frozenset({R, M, Effect.FEEDBACK}))
_group("link_sheet_revision", R, P,
       prerequisites=("project_access", "source_revision_pair"))
_group("set_estimating_rule", R, M, authority=Authority.EXPLICIT_ACTION,
       prerequisites=("project_access", "estimate_revision", "explicit_setup_request"))
_group("set_roll_setup", R, M, authority=Authority.EXPLICIT_ACTION,
       prerequisites=("project_access", "existing_condition", "explicit_setup_request"))
_group("delete_verdict", R, M,
       prerequisites=("project_access", "own_agent_verdict", "protected_seals"))
_group("scope_merge delete_rfi", R, M, Effect.DESTRUCTIVE,
       authority=Authority.EXPLICIT_ACTION,
       prerequisites=("project_access", "estimate_revision", "explicit_action_authority"))
CONTRACTS["delete_rfi"] = replace(CONTRACTS["delete_rfi"],
                                prerequisites=("project_access", "estimate_revision", "approved_exact_rfi_deletion"))
_group("build_estimate", R, M,
       prerequisites=("project_access", "estimate_revision", "accepted_quantities"))
# the canvas's Send to estimate: accepted shapes only; a submitted bid answers 423 unless the estimator confirmed
_group("send_takeoff_to_estimate", R, M,
       prerequisites=("project_access", "estimate_revision", "accepted_quantities", "unlocked_or_confirmed_bid"))
# drafts only: sending an RFQ is the person's click (POST /rfq/send refuses the assistant)
_group("draft_rfqs", R, M, prerequisites=("project_access", "estimate_revision"))
# drafts only, too: the proposal email waits on the Bid tab and draft POs on the Purchasing panel; the send routes
# (POST /proposal/send, /purchase-orders/{id}/send) refuse the assistant
_group("draft_proposal_email draft_po", R, M, prerequisites=("project_access",))
_group("propose_price_edit", R, M, authority=Authority.EXPLICIT_ACTION,
       prerequisites=("project_access", "estimate_revision", "approved_price_preview"))
# a quantity the person stated, onto its estimate line or as a typed line: the same exact-approval contract as a price
_group("propose_quantity_edit", R, M, authority=Authority.EXPLICIT_ACTION,
       prerequisites=("project_access", "estimate_revision", "approved_quantity_preview"))
# every price / pack / waste stated in one message, one approval for all of them (agent_runtime/estimate_changes.py)
_group("propose_estimate_changes", R, M, authority=Authority.EXPLICIT_ACTION,
       prerequisites=("project_access", "estimate_revision", "approved_price_preview"))
# a manufacturer's published coverage onto a line or price-list item: read back from the saved lookup, exact approval
_group("propose_coverage_edit", R, M, authority=Authority.EXPLICIT_ACTION,
       prerequisites=("project_access", "estimate_revision", "approved_coverage_preview"))
# the metered manufacturer search: spends AI credits, writes nothing (the candidates are saved for the approval card)
_group("find_manufacturer_coverage", R, Effect.PAID_WORK, coverage=Coverage.SEARCH,
       prerequisites=("project_access", "cost_budget"))
_group("apply_estimate_template", R, M, authority=Authority.EXPLICIT_ACTION,
       prerequisites=("project_access", "estimate_revision", "approved_template_preview"))
_group("add_attachments_to_project", M,
       prerequisites=("project_access", "validated_turn_attachments"))
_group("start_parse", R, coverage=Coverage.STATE,
       conditional=(ConditionalEffect("confirmed", frozenset({M, Effect.PAID_WORK}),
                                      ("paid_work_authority", "parser_enabled", "cost_budget")),))
_group("export_bidsheet export_condition_report export_proposal export_takeoff export_dxf export_marked_set", R, Effect.EXPORT,
       prerequisites=("project_access", "source_revision"))
_group("rfi_email rfi_package", R, coverage=Coverage.FILTERED)


def bind_contracts(specs: list[dict]) -> None:
    """Require complete coverage so new tools cannot inherit a read default."""
    names = {s["name"] for s in specs}
    if names != CONTRACTS.keys():
        raise ValueError(f"tool effects mismatch: missing={sorted(names - CONTRACTS.keys())}, "
                         f"stale={sorted(CONTRACTS.keys() - names)}")
    for spec in specs:
        spec["effects"] = CONTRACTS[spec["name"]].as_dict()


def effects_for(name: str, args: dict | None = None) -> ToolEffects:
    """Unknown tool names fail closed rather than being labeled read-only."""
    if name == "start_parse" and (args or {}).get("mode") == "index":
        return ToolEffects(frozenset({R, M}), prerequisites=("project_access", "source_documents"), coverage=Coverage.SEARCH)
    return CONTRACTS[name].resolve(args)
