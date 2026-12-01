"""Which trades a request's takeoff work went to (phase 5, 2026-11-20).

The Conditions panel's trade filter is strict (owner, 2026-10-31): someone on General sees nothing of the Doors & windows
work the Assistant just booked there. So every takeoff tool's reply names the trade(s) its work went to (`booked_to`), and
it is done once, in the shared write path, not per tool:

- `BookingScope`, a pure ASGI middleware, gives each HTTP request a fresh record;
- the two write seams record into it: main._add_condition_for (every condition a tool creates) and
  main._append_agent_shapes (every agent shape written, by its condition);
- main._receipt / main._shapes_receipt (every takeoff tool's reply) read it: `booked_to` and one line in `next`.

The record is a mutable dict in a ContextVar, so writes made in a worker thread (run_in_threadpool copies the context,
not the dict) still land in it. Outside a request (a direct call in a test, a background job) nothing is recorded."""
from __future__ import annotations

from contextvars import ContextVar

_RECORD: ContextVar[dict | None] = ContextVar("takeoff_booking", default=None)


class BookingScope:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        token = _RECORD.set({"project": None, "ids": []})
        try:
            await self.app(scope, receive, send)
        finally:
            _RECORD.reset(token)


def record(project_id: str, condition_ids) -> None:
    """Note conditions this request created or filled in `project_id`."""
    rec = _RECORD.get()
    if rec is None or not project_id:
        return
    if rec["project"] not in (None, project_id):
        return                       # one project per takeoff call; another one's ids would name the wrong trades
    rec["project"] = project_id
    for cid in condition_ids:
        if cid and cid not in rec["ids"]:
            rec["ids"].append(cid)


def recorded() -> tuple[str | None, list[str]]:
    rec = _RECORD.get()
    return (rec["project"], list(rec["ids"])) if rec else (None, [])


def trades(project: dict | None, conditions: list, condition_ids: list[str]) -> list[str]:
    """The work package labels of these conditions, in the order the conditions were recorded. A condition with no
    package (a project from before packages) names nothing."""
    labels = {p.get("id"): p.get("label") or p.get("id") for p in (project or {}).get("work_packages") or []}
    by_id = {c.get("id"): c for c in conditions or []}
    out = [labels.get(by_id[cid].get("work_package_id"), by_id[cid].get("work_package_id"))
           for cid in condition_ids if cid in by_id and by_id[cid].get("work_package_id")]
    return list(dict.fromkeys(out))


def line(names: list[str]) -> str:
    return (f" Booked to the {' and '.join(names)} trade{'s' if len(names) > 1 else ''}: tell the person it is listed under "
            f"{' / '.join(names)} in the Conditions panel.") if names else ""


def from_caller(project_id: str, booked: dict | None) -> list[str]:
    """The trades a procedure run's loopback writes went to: the names their replies gave, then the packages of the
    conditions they added (an add-condition reply names no trade of its own)."""
    if not booked:
        return []
    names = list(booked.get("trades") or [])
    if booked.get("condition_ids"):
        import main
        import store
        with main.project_write_lock(project_id), main._ANN_LOCK:
            conditions = main._read_annotations(project_id).get("conditions") or []
        names += trades(store.get_project(project_id), conditions, booked["condition_ids"])
    return list(dict.fromkeys(names))
