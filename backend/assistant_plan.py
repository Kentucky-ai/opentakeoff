"""The work plan a turn announces when its steps are known before they run (the panel's work card checklist).

Events: ``plan`` {goal, items: [{id, label}]} starts or replaces the plan; ``plan_step`` {id, state} moves one item
(pending → active → done | skipped | failed). Only server code that already knows its steps emits a plan — never the
model's own prose — so the checklist is a record of real work, not a promise. Bounded like every saved turn field."""
from __future__ import annotations

STATES = ("pending", "active", "done", "skipped", "failed")
MAX_ITEMS = 12


def _text(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def clean_plan(plan) -> dict | None:
    if not isinstance(plan, dict):
        return None
    items = []
    raw = plan.get("items")
    for item in (raw if isinstance(raw, list) else [])[:MAX_ITEMS * 4]:
        if len(items) == MAX_ITEMS:
            break
        if not isinstance(item, dict):
            continue
        item_id, label = _text(item.get("id"), 60), _text(item.get("label"), 160)
        if not item_id or not label or any(i["id"] == item_id for i in items):
            continue
        state = item.get("state") if item.get("state") in STATES else "pending"
        items.append({"id": item_id, "label": label, "state": state})
    if not items:
        return None
    return {"goal": _text(plan.get("goal"), 200), "items": items}


def apply_event(plan: dict | None, kind: str, data: dict) -> dict | None:
    """Fold one plan/plan_step event into the saved plan (other kinds pass through unchanged)."""
    if kind == "plan":
        return clean_plan(data)
    if kind == "plan_step" and plan and data.get("state") in STATES:
        return {**plan, "items": [{**i, "state": data["state"]} if i["id"] == str(data.get("id") or "") else i
                                  for i in plan["items"]]}
    return plan
