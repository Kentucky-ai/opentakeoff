"""Phase 1 release gate: 1,000 concurrent, attributed estimate edits."""
import random
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
import users
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import BidAlternate, EstimateAddon, RFI, ScopeItem, WorksheetModel


@pytest.mark.slow
def test_thousand_edits_from_two_people_and_one_agent(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", "synthetic-soak-agent")
    project = store.create_project("Maple Clinic")
    pid = project["id"]
    store.update_project(pid, owner="Sam Estimator")
    pipeline.save_model(pid, WorksheetModel(project_id=pid,
        scope_items=[ScopeItem(id=f"s-{i}", finish_tag=f"LVT-{i}") for i in range(4)],
        rfis=[RFI(id=f"r-{i}", title=f"Clarification {i}") for i in range(4)],
        addons=[EstimateAddon(id=f"a-{i}", name=f"Allowance {i}", qty=1, unit_cost=5) for i in range(4)],
        alternates=[BidAlternate(id=f"alt-{i}", label=f"ALT {i}") for i in range(4)],
    ), by="system:soak")
    initial_rev = pipeline.load_model(pid).rev
    start = threading.Barrier(3)

    def run(worker, count):
        client = TestClient(main.app)
        actor = ("Pat Manager", "Sam Estimator", "agent:mcp")[worker]
        if worker == 2:
            client.cookies.clear()
            client.headers["X-Spline-Agent-Token"] = "synthetic-soak-agent"
        else:
            client.cookies.set("spline_session", users.make_token(actor))
        rng = random.Random(100 + worker)
        receipts, conflicts, held = [], [], []
        for n in range(count):
            base = client.get(f"/api/projects/{pid}/model/rev")
            base.raise_for_status()
            rev = base.json()["rev"]
            if n == 0:
                start.wait(timeout=20)
                target, entity, field, value = "addon_update", "a-0", "qty", worker + 2
            else:
                target = rng.choice(("scope_item", "rfi", "addon_update", "alternate_update"))
                index = rng.randrange(4)
                prefix = {"scope_item": "s", "rfi": "r", "addon_update": "a", "alternate_update": "alt"}[target]
                entity = f"{prefix}-{index}"
                field = {"scope_item": "exclude_reason", "rfi": "answer", "alternate_update": "description"}.get(target)
                field = field or rng.choice(("name", "qty", "unit_cost"))
                value = rng.randrange(2, 100) if field in ("qty", "unit_cost") else f"Edit {worker}-{n}"
            response = client.post(f"/api/projects/{pid}/edit", json={
                "target": target, "id": entity, "fields": {field: value}, "base_rev": rev,
            })
            if worker == 2 and target != "rfi":
                # files mode: the agent's estimate edit is held for a person (local_proposals.py), never applied here
                # (an RFI is not the estimate: that edit applies and is attributed to the agent as before)
                response.raise_for_status()
                assert response.json().get("proposal_saved") is True, (response.status_code, str(response.json())[:300])
                held.append(entity)
                continue
            if response.status_code == 409:
                detail = response.json()["detail"]
                assert detail["error"] == "field_conflict"
                assert detail["conflicts"] and detail["current_rev"] > rev
                conflicts.append(detail)
                continue
            response.raise_for_status()
            receipts.append({"actor": actor, "target": target, "id": entity, "field": field,
                             "value": value, "rev": response.json()["rev"]})
        return receipts, conflicts, held

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda item: run(*item), enumerate((334, 333, 333))))
    receipts = [receipt for group, _, _ in results for receipt in group]
    conflicts = [conflict for _, group, _ in results for conflict in group]
    held = [entity for _, _, group in results for entity in group]
    assert len(receipts) + len(conflicts) + len(held) == 1000 and held
    assert len(conflicts) >= 1  # the two people's overlapping monetary edits at the barrier
    decisions = pipeline.load_decisions(pid)
    final = pipeline.load_model(pid)
    assert len(decisions) == len(receipts)
    assert final.rev == initial_rev + len(receipts)
    assert sorted(d["rev"] for d in decisions) == list(range(initial_rev + 1, final.rev + 1))
    by_rev = {decision["rev"]: decision for decision in decisions}
    latest = {}
    for receipt in sorted(receipts, key=lambda r: r["rev"]):
        decision = by_rev[receipt["rev"]]
        assert decision["by"] == receipt["actor"]
        assert decision["actor_kind"] == ("agent" if receipt["actor"] == "agent:mcp" else "user")
        assert decision["ts"]
        assert (decision["target"], decision["id"], decision["fields"]) == (
            receipt["target"], receipt["id"], {receipt["field"]: receipt["value"]})
        latest[(receipt["target"], receipt["id"], receipt["field"])] = receipt
    collections = {"scope_item": final.scope_items, "rfi": final.rfis,
                   "addon_update": final.addons, "alternate_update": final.alternates}
    for (target, entity, field), receipt in latest.items():
        row = next(row for row in collections[target] if row.id == entity)
        assert getattr(row, field) == receipt["value"]
    # Every acknowledged edit is either still present, or superseded by a later
    # attributed decision for that same entity and field (validated above).
    for receipt in receipts:
        assert latest[(receipt["target"], receipt["id"], receipt["field"])]["rev"] >= receipt["rev"]
    assert {r["actor"] for r in receipts} == {"Pat Manager", "Sam Estimator", "agent:mcp"}      # the agent's RFI edits; its estimate edits wait
    assert {r["target"] for r in receipts if r["actor"] == "agent:mcp"} == {"rfi"}
