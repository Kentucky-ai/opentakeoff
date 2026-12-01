"""An agent's estimate write that was saved as pending proposals gets the Keep / Dismiss card in the chat reply.

The project page's proposal panel was removed (owner, 2026-10-31). Without a link kind for these results, the pending
changes could be neither kept nor dismissed from the Assistant (e2e estimate-proposals).
"""
import agent_tools


def test_pending_estimate_writes_link_to_the_review_card():
    result = {"json": {"proposal_saved": True, "pending_proposals": ["p1", 2]}}
    link = agent_tools.ui_link("set_scope_measure", {}, result, "proj-1")
    assert link == {"kind": "estimate_proposals", "project_id": "proj-1", "proposal_ids": ["p1", "2"]}


def test_applied_writes_and_writes_without_a_project_get_no_card():
    assert (agent_tools.ui_link("set_scope_measure", {}, {"json": {"proposal_saved": False}}, "proj-1") or {}).get("kind") != "estimate_proposals"
    assert (agent_tools.ui_link("set_scope_measure", {}, {"json": {"proposal_saved": True, "pending_proposals": []}}, "proj-1") or {}).get("kind") != "estimate_proposals"
    assert (agent_tools.ui_link("set_scope_measure", {}, {"json": {"proposal_saved": True, "pending_proposals": ["p1"]}}, "") or {}).get("kind") != "estimate_proposals"
