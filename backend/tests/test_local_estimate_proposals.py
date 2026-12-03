"""The local (files-mode) app holds an agent's estimate writes for a person's Keep or Dismiss (sweep 09).

Before: with collaboration storage off, an agent's add-on, scope measure, markup or alternate was applied the moment it
arrived (an agent scope-measure of 99 SF changed the estimate with no review). Fictional data only.
"""
import pytest

from modules.estimator_guide import pipeline
from test_agent_approvals import env  # noqa: F401 - fixture


def _addon(pid, did="a1", cost=50):
    return {"target": "addon_add", "id": did, "fields": {"name": "Agent line", "qty": 2, "unit_cost": cost, "section": "material"}}


def test_an_agent_add_on_is_held_until_a_person_keeps_it(env):  # noqa: F811
    user, agent, pid = env
    r = agent.post(f"/api/projects/{pid}/edit", json=_addon(pid))
    assert r.status_code == 200 and r.json()["proposal_saved"] is True and len(r.json()["pending_proposals"]) == 1
    assert pipeline.load_model(pid).addons == []                                   # nothing applied
    listed = user.get(f"/api/projects/{pid}/estimate-proposals").json()
    assert listed["can_review"] is True and listed["total"] == 1
    row = listed["proposals"][0]
    assert row["summary"] == "Add line “Agent line”: 2 × $50.00" and row["status"] == "pending"
    # an agent cannot review its own suggestion
    assert agent.post(f"/api/projects/{pid}/estimate-proposals/{row['id']}/review",
                      json={"accept": True, "proposal_ids": [row["id"]]}).status_code == 403
    done = user.post(f"/api/projects/{pid}/estimate-proposals/{row['id']}/review", json={"accept": True, "proposal_ids": [row["id"]]})
    assert done.status_code == 200, done.text
    addon = pipeline.load_model(pid).addons[0]
    assert (addon.name, addon.qty, addon.unit_cost) == ("Agent line", 2, 50)
    assert user.get(f"/api/projects/{pid}/estimate-proposals").json()["total"] == 0
    # reviewed once only
    assert user.post(f"/api/projects/{pid}/estimate-proposals/{row['id']}/review",
                     json={"accept": True, "proposal_ids": [row["id"]]}).status_code == 409


def test_dismissing_drops_the_change_and_a_turn_is_reviewed_whole(env):  # noqa: F811
    user, agent, pid = env
    agent.post(f"/api/projects/{pid}/edit", json=_addon(pid, "a1"))
    agent.post(f"/api/projects/{pid}/edit", json=_addon(pid, "a2", 75))
    rows = user.get(f"/api/projects/{pid}/estimate-proposals").json()["proposals"]
    assert len(rows) == 2 and rows[0]["group_id"] == rows[1]["group_id"]
    # naming only one row of a turn without `partial` is refused (the person must have seen the whole turn)
    assert user.post(f"/api/projects/{pid}/estimate-proposals/{rows[0]['id']}/review",
                     json={"accept": False, "proposal_ids": [rows[0]["id"]]}).status_code == 409
    done = user.post(f"/api/projects/{pid}/estimate-proposals/{rows[0]['id']}/review",
                     json={"accept": False, "proposal_ids": [r["id"] for r in rows]})
    assert done.status_code == 200
    assert pipeline.load_model(pid).addons == [] and user.get(f"/api/projects/{pid}/estimate-proposals").json()["total"] == 0


def test_scope_measure_is_held_and_keep_changes_the_measure(env):  # noqa: F811
    user, agent, pid = env
    r = agent.post(f"/api/projects/{pid}/scope-measure", json={"scope_item_id": "keep", "area_sf": 99})
    assert r.status_code == 200 and r.json()["proposal_saved"] is True
    assert pipeline.load_model(pid).scope_items[0].measure.area_sf == 36
    row = user.get(f"/api/projects/{pid}/estimate-proposals").json()["proposals"][0]
    assert row["command"]["fields"] == {"measure.area_sf": 99} and row["before_data"] == {"measure": {"area_sf": 36}}
    assert user.post(f"/api/projects/{pid}/estimate-proposals/{row['id']}/review", json={"accept": True, "proposal_ids": [row["id"]]}).status_code == 200
    assert pipeline.load_model(pid).scope_items[0].measure.area_sf == 99


def test_keep_is_refused_when_the_value_moved_since_the_agent_looked(env):  # noqa: F811
    user, agent, pid = env
    agent.post(f"/api/projects/{pid}/scope-measure", json={"scope_item_id": "keep", "area_sf": 99})
    assert user.post(f"/api/projects/{pid}/scope-measure", json={"scope_item_id": "keep", "area_sf": 40}).status_code == 200   # a person, now
    row = user.get(f"/api/projects/{pid}/estimate-proposals").json()["proposals"][0]
    r = user.post(f"/api/projects/{pid}/estimate-proposals/{row['id']}/review", json={"accept": True, "proposal_ids": [row["id"]]})
    assert r.status_code == 409 and "changed after the proposal" in r.text
    assert pipeline.load_model(pid).scope_items[0].measure.area_sf == 40


def test_a_person_edits_apply_at_once_and_notes_and_price_cards_are_not_held(env):  # noqa: F811
    user, agent, pid = env
    assert user.post(f"/api/projects/{pid}/edit", json=_addon(pid)).status_code == 200
    assert len(pipeline.load_model(pid).addons) == 1                              # a person: applied, no proposal
    assert user.get(f"/api/projects/{pid}/estimate-proposals").json()["total"] == 0
    note = agent.post(f"/api/projects/{pid}/edit", json={"target": "notes", "id": "", "fields": {"notes": "fictional note"}})
    assert note.status_code == 200 and not note.json().get("proposal_saved")
    price = agent.post(f"/api/projects/{pid}/edit", json={"target": "finish_price", "id": "", "fields": {"label": "x", "price": 3}})
    assert price.status_code in (409, 422) or "proposal_saved" not in price.text          # its own approval card, never a pencil row


def test_a_sent_bid_refuses_an_agent_write_up_front_and_never_honours_locked_ok(env):  # noqa: F811
    import store
    user, agent, pid = env
    store.update_project(pid, status="submitted")
    r = agent.post(f"/api/projects/{pid}/edit", json=_addon(pid))
    assert r.status_code == 423, r.text
    r = agent.post(f"/api/projects/{pid}/edit", json={**_addon(pid), "locked_ok": True})
    assert r.status_code == 403 and "locked_ok" in r.text
    assert user.get(f"/api/projects/{pid}/estimate-proposals").json()["total"] == 0


def test_set_bid_terms_without_its_list_is_refused_and_a_held_one_applies_at_keep(env):  # noqa: F811
    # review 2026-12-03: set_bid_terms replied with the whole project document, exclusions still [] and no error
    user, agent, pid = env
    r = agent.post(f"/api/projects/{pid}/edit", json={"target": "exclusions", "fields": {}})
    assert r.status_code == 422 and "complete new exclusions list" in r.text
    r = agent.post(f"/api/projects/{pid}/edit", json={"target": "exclusion_add", "fields": {"text": " "}})
    assert r.status_code == 422
    assert user.post(f"/api/projects/{pid}/edit", json={"target": "exclusions", "fields": {}}).status_code == 422
    r = agent.post(f"/api/projects/{pid}/edit", json={"target": "exclusions", "fields": {"exclusions": ["Fictional: moisture testing"]}})
    assert r.status_code == 200 and r.json()["proposal_saved"] is True
    assert pipeline.load_model(pid).exclusions == []
    row = user.get(f"/api/projects/{pid}/estimate-proposals").json()["proposals"][0]
    assert user.post(f"/api/projects/{pid}/estimate-proposals/{row['id']}/review",
                     json={"accept": True, "proposal_ids": [row["id"]]}).status_code == 200
    assert pipeline.load_model(pid).exclusions == ["Fictional: moisture testing"]


def test_estimate_write_tools_reply_with_what_changed_not_the_project_document():
    import json
    import agent_tools
    for name in ("set_bid_terms", "add_bid_terms", "set_estimating_rule", "set_alternate"):
        assert agent_tools.BY_NAME[name].get("view") == "estimate_write"
    big = {"project_id": "p", "scope_items": [{"id": f"s{i}", "notes": "x" * 400} for i in range(200)], "exclusions": []}
    held = agent_tools._view_estimate_write({**big, "proposal_saved": True, "pending_proposals": ["pr1"], "pending_count": 1},
                                            {"target": "exclusions", "fields": {"exclusions": ["Fictional line"]}})
    assert held["state"] == "awaiting_review" and held["applied"] is False and held["proposal_ids"] == ["pr1"]
    assert held["requested"]["exclusions"] == ["Fictional line"] and held["current_exclusions"] == []
    assert len(json.dumps(held)) < 2000
    done = agent_tools._view_estimate_write({**big, "exclusions": ["Fictional line"], "rev": 4},
                                            {"target": "exclusion_add", "fields": {"text": "Fictional line"}})
    assert done == {"state": "applied", "applied": True, "requested": {"target": "exclusion_add", "text": "Fictional line"},
                    "exclusions": ["Fictional line"], "rev": 4}
    alt = agent_tools._view_estimate_write({"alternates": [{"id": "alt-1", "label": "ALT 1"}], "id": "alt-1", "priced": []},
                                           {"label": "ALT 1", "kind": "add"})
    assert alt["state"] == "applied" and alt["alternate"]["label"] == "ALT 1"
    rule = agent_tools._view_estimate_write({"rules": {"modes": {"transition_sticks": "pooled"}}, "model": big},
                                            {"rule": "transition_sticks", "mode": "pooled"})
    assert rule["modes"] == {"transition_sticks": "pooled"} and "model" not in rule
